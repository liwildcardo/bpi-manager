"""Tests for the virtual wired client QThread workers."""

from unittest.mock import MagicMock

from bpi_vif_manager.gui.workers import (
    CreateWiredClientsWorker,
    DeleteWiredClientsWorker,
    WiredPollWorker,
)


def test_create_worker_creates_and_waits_for_ip(monkeypatch):
    manager = MagicMock()
    manager.discover_existing.return_value = {}
    st_online = MagicMock(index=0, ip_address="192.168.1.9", macaddr="02:aa", state="online")
    manager.get_client_statuses.side_effect = [[], [st_online]]
    monkeypatch.setattr("bpi_vif_manager.gui.workers.time.sleep", lambda s: None)
    worker = CreateWiredClientsWorker(manager, 1, None, parent=None)
    logs, done = [], []
    worker.log.connect(lambda m, level: logs.append((m, level)))
    worker.completed.connect(lambda ok, total: done.append((ok, total)))
    worker.run()
    manager.ensure_wan_suppressed.assert_called_once()
    manager.create_client.assert_called_once()
    assert manager.create_client.call_args.args[0] == 0
    assert manager.create_client.call_args.args[1] is None
    assert manager.create_client.call_args.args[2].startswith("02:")
    assert manager.apply.called
    assert done == [(1, 1)]


def test_create_continues_after_per_client_failure(monkeypatch):
    manager = MagicMock()
    manager.discover_existing.return_value = {}
    manager.create_client.side_effect = [RuntimeError("netifd rejected"), None]
    st = MagicMock(index=1, ip_address="192.168.1.9", macaddr="02:aa", state="online")
    manager.get_client_statuses.return_value = [st]
    monkeypatch.setattr("bpi_vif_manager.gui.workers.time.sleep", lambda s: None)
    worker = CreateWiredClientsWorker(manager, 2, 100, parent=None)
    logs, done = [], []
    worker.log.connect(lambda m, level: logs.append((m, level)))
    worker.completed.connect(lambda ok, total: done.append((ok, total)))
    worker.run()
    assert manager.create_client.call_count == 2
    assert any(level == "ERROR" for _, level in logs)
    assert done == [(1, 2)]


def test_create_dhcp_timeout_logs_offline(monkeypatch):
    manager = MagicMock()
    manager.discover_existing.return_value = {}
    manager.get_client_statuses.return_value = []
    monkeypatch.setattr("bpi_vif_manager.gui.workers.time.sleep", lambda s: None)
    worker = CreateWiredClientsWorker(manager, 1, None, parent=None)
    logs, done = [], []
    worker.log.connect(lambda m, level: logs.append((m, level)))
    worker.completed.connect(lambda ok, total: done.append((ok, total)))
    worker.run()
    assert any("offline" in m.lower() or "no ip" in m.lower() for m, _ in logs)
    assert done == [(0, 1)]


def test_delete_worker_deletes_and_applies():
    manager = MagicMock()
    worker = DeleteWiredClientsWorker(manager, [0, 3], parent=None)
    done = []
    worker.completed.connect(lambda: done.append(True))
    worker.run()
    assert [c.args[0] for c in manager.delete_client.call_args_list] == [0, 3]
    manager.apply.assert_called_once()
    assert done == [True]


def test_wired_poll_defaults_and_wake():
    worker = WiredPollWorker(MagicMock(), None)
    assert worker.interval_s == 10
    worker._wake_event.clear()
    worker.wake()
    assert worker._wake_event.is_set()


def test_wired_poll_survives_transient_status_failure(monkeypatch):
    worker = WiredPollWorker(MagicMock(), None)
    st = MagicMock(index=0, ip_address="192.168.1.9", macaddr="02:aa", state="online")
    calls = []

    def fake_statuses(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("ubus timeout")
        worker.stop()
        return [st]

    worker.manager.get_client_statuses.side_effect = fake_statuses
    monkeypatch.setattr(worker._wake_event, "wait", lambda timeout: True)
    emitted = []
    worker.statuses.connect(lambda statuses: emitted.append(statuses))
    worker.run()
    assert emitted == [[st]]


def test_create_wait_survives_transient_status_failure(monkeypatch):
    manager = MagicMock()
    manager.discover_existing.return_value = {}
    st = MagicMock(index=0, ip_address="192.168.1.9", macaddr="02:aa", state="online")
    manager.get_client_statuses.side_effect = [RuntimeError("ubus timeout"), [st]]
    monkeypatch.setattr("bpi_vif_manager.gui.workers.time.sleep", lambda s: None)
    worker = CreateWiredClientsWorker(manager, 1, None, parent=None)
    done = []
    worker.completed.connect(lambda ok, total: done.append((ok, total)))
    worker.run()
    assert done == [(1, 1)]
