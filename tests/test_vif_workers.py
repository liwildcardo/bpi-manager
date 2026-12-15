"""Tests for VIF batch workers (delete / reconnect / create)."""

from unittest.mock import MagicMock

from bpi_vif_manager.gui.workers import CreateVifWorker, DeleteVifsWorker, ReconnectVifsWorker
from bpi_vif_manager.models import VifConfig


def test_delete_vifs_worker_deletes_batch_and_completes():
    manager = MagicMock()
    worker = DeleteVifsWorker(manager, [0, 2], None)
    done: list[bool] = []
    worker.completed.connect(lambda: done.append(True))
    worker.run()
    manager.delete_vifs.assert_called_once_with([0, 2])
    assert done == [True]


def test_delete_vifs_worker_logs_error_and_still_completes():
    manager = MagicMock()
    manager.delete_vifs.side_effect = RuntimeError("boom")
    worker = DeleteVifsWorker(manager, [0], None)
    logs: list[tuple[str, str]] = []
    worker.log.connect(lambda msg, level: logs.append((msg, level)))
    done: list[bool] = []
    worker.completed.connect(lambda: done.append(True))
    worker.run()
    assert logs and logs[0][1] == "ERROR"
    assert done == [True]


def test_reconnect_skips_online_client(monkeypatch):
    manager = MagicMock()
    manager.get_vif_network_name.side_effect = lambda i: f"vif{i}_net"
    manager.get_associated_states.return_value = {0: True}
    manager.get_interface_statuses.return_value = {"vif0_net": {"up": True, "ip": "192.168.1.50"}}
    worker = ReconnectVifsWorker(manager, [0], None)
    logs: list[tuple[str, str]] = []
    worker.log.connect(lambda msg, level: logs.append((msg, level)))
    done: list[bool] = []
    worker.completed.connect(lambda: done.append(True))
    worker.run()
    manager.restart_interface.assert_not_called()
    manager.renew_dhcp.assert_not_called()
    assert logs  # skip is logged
    assert done == [True]


def test_reconnect_redoes_dhcp_when_associated_without_ip(monkeypatch):
    monkeypatch.setattr("bpi_vif_manager.gui.workers.time.sleep", lambda s: None)
    manager = MagicMock()
    manager.get_vif_network_name.side_effect = lambda i: f"vif{i}_net"
    manager.get_associated_states.return_value = {0: True}
    manager.get_interface_statuses.return_value = {"vif0_net": {"up": True, "ip": ""}}
    worker = ReconnectVifsWorker(manager, [0], None)
    worker.run()
    manager.restart_interface.assert_not_called()  # association kept
    assert manager.renew_dhcp.call_count >= 1


def test_reconnect_reassociates_then_dhcp_when_not_associated(monkeypatch):
    monkeypatch.setattr("bpi_vif_manager.gui.workers.time.sleep", lambda s: None)
    manager = MagicMock()
    manager.get_vif_network_name.side_effect = lambda i: f"vif{i}_net"
    # decision: not associated; re-association wait: link comes up on 2nd poll
    manager.get_associated_states.side_effect = [{0: False}, {0: False}, {0: True}]
    # DHCP phase: first check has no IP, then the renew lands one
    manager.get_interface_statuses.side_effect = [
        {},
        {"vif0_net": {"up": True, "ip": ""}},
        {"vif0_net": {"up": True, "ip": "192.168.1.77"}},
    ]
    worker = ReconnectVifsWorker(manager, [0], None)
    worker.run()
    manager.restart_interface.assert_called_once_with("vif0_net")
    assert manager.renew_dhcp.call_count >= 1


def test_reconnect_gives_up_when_reassociation_times_out(monkeypatch):
    monkeypatch.setattr("bpi_vif_manager.gui.workers.time.sleep", lambda s: None)
    manager = MagicMock()
    manager.get_vif_network_name.side_effect = lambda i: f"vif{i}_net"
    manager.get_associated_states.return_value = {0: False}
    manager.get_interface_statuses.return_value = {}
    worker = ReconnectVifsWorker(manager, [0], None)
    logs: list[tuple[str, str]] = []
    worker.log.connect(lambda msg, level: logs.append((msg, level)))
    worker.run()
    manager.restart_interface.assert_called_once_with("vif0_net")
    manager.renew_dhcp.assert_not_called()  # no DHCP without association
    assert any(level == "WARN" for _, level in logs)


def test_create_phase1_gates_on_rf_association_not_lease():
    """CreateVifWorker phase 1 must not wait on iface `up` (DHCP lease).

    netifd only reports `up` after IFS_UP, which for dhcp requires the lease;
    an RF-associated STA with a slow DHCP lease used to burn the whole 30s
    window and be reported as 'association timeout' + disconnect.
    """
    manager = MagicMock()
    manager.get_vif_network_name.side_effect = lambda i: f"vif{i}_net"
    manager.get_associated_states.return_value = {0: True}  # RF link up
    # no lease yet: iface never up, no IP
    manager.get_interface_statuses.return_value = {"vif0_net": {"up": False, "ip": ""}}
    cfg = VifConfig(
        index=0,
        radio_name="radio0",
        ssid="home",
        bssid="aa:bb:cc:dd:ee:ff",
        encryption="psk2",
        key="secret",
        macaddr="02:00:00:00:00:01",
    )
    worker = CreateVifWorker(manager, [cfg], None)
    worker.msleep = lambda _ms: None  # never sleep in tests
    logs: list[tuple[str, str]] = []
    worker.log.connect(lambda msg, level: logs.append((msg, level)))
    results: list[tuple[int, str, str]] = []
    worker.vif_result.connect(lambda idx, state, ip: results.append((idx, state, ip)))

    worker.run()

    assert not any("association timeout" in msg for msg, _ in logs)
    assert manager.renew_dhcp.call_count == 3  # DHCP phase ran, not skipped
    assert results == [(0, "offline", "")]  # associated, no lease — not disconnect
