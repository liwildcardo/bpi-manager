from unittest.mock import MagicMock

from bpi_vif_manager.gui.main_window import MainWindow


def _window_with_manager(qapp) -> MainWindow:
    w = MainWindow()
    w._manager = MagicMock()
    w._manager.get_interface_statuses.return_value = {"lan": {"up": True, "ip": "192.168.1.1"}}
    return w


def test_apply_blocked_when_capture_running(qapp):
    w = _window_with_manager(qapp)
    w._capture_workers = {"mon0": MagicMock()}
    w._on_apply_lan_ip("192.168.2.1")
    assert w._lan_ip_worker is None
    w._manager.set_lan_ip.assert_not_called()


def test_apply_blocked_when_simulation_running(qapp):
    w = _window_with_manager(qapp)
    w._sim_running = True
    w._on_apply_lan_ip("192.168.2.1")
    assert w._lan_ip_worker is None


def test_apply_blocked_when_vif_op_in_progress(qapp):
    w = _window_with_manager(qapp)
    w._vif_operation_in_progress = True
    w._on_apply_lan_ip("192.168.2.1")
    assert w._lan_ip_worker is None


def test_apply_rejects_ip_equal_to_current(qapp):
    w = _window_with_manager(qapp)
    w._on_apply_lan_ip("192.168.1.1")  # same as current
    assert w._lan_ip_worker is None
    w._manager.set_lan_ip.assert_not_called()


def test_apply_rejects_invalid_ip(qapp):
    w = _window_with_manager(qapp)
    w._on_apply_lan_ip("not-an-ip")
    assert w._lan_ip_worker is None
    w._manager.set_lan_ip.assert_not_called()


def test_close_cancels_lan_ip_worker_and_skips_cleanup(qapp, monkeypatch):
    w = _window_with_manager(qapp)
    worker = MagicMock()
    w._lan_ip_worker = worker
    w._vif_indices = {"radio0": [0]}
    cleanup_cls = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window._CleanupWorker", cleanup_cls)
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.QEventLoop", MagicMock())
    event = MagicMock()
    w.closeEvent(event)
    worker.cancel.assert_called_once()
    worker.wait.assert_called_once()
    cleanup_cls.assert_not_called()
    event.accept.assert_called_once()


def test_device_ops_blocked_during_lan_change(qapp, monkeypatch):
    from bpi_vif_manager.gui import main_window as mw
    from bpi_vif_manager.gui.i18n import tr

    # Prevent real threads/SSH if the guard is missing (RED must stay offline).
    for name in (
        "ScanWorker",
        "CreateVifWorker",
        "DeleteVifWorker",
        "_CleanupWorker",
        "SimulationWorker",
        "CaptureWorker",
        "CaptureManager",
        "TrafficGenerator",
        "StatusPollWorker",
        "QEventLoop",
    ):
        monkeypatch.setattr(mw, name, MagicMock())

    w = _window_with_manager(qapp)
    w._lan_ip_worker = MagicMock()
    w._vif_indices = {"radio0": [0]}
    logs: list = []
    w._log_panel.log = lambda msg, level="INFO": logs.append((msg, level))

    w._on_scan("radio0")
    w._on_create_vif(0, "radio0", "ssid", "bssid", "psk2", "pw")
    w._on_delete_vif(0)
    w._on_delete_all_vifs()
    w._on_start_capture({"2g": True, "5g": False, "2g_channel": 36, "2g_bw": "HT20"})
    w._on_start_simulation(MagicMock())

    busy = tr("lan_ip_busy")
    assert len(logs) == 6
    assert all(msg == busy for msg, _ in logs)
    assert w._capture_workers == {}


def test_install_blocked_during_lan_change(qapp, tmp_path, monkeypatch):
    from bpi_vif_manager.gui.i18n import tr

    w = _window_with_manager(qapp)
    (tmp_path / "a.apk").write_bytes(b"apk")
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.InstallPackagesWorker", MagicMock())
    logs: list = []
    w._log_panel.log = lambda msg, level="INFO": logs.append((msg, level))
    w._lan_ip_worker = MagicMock()
    w._on_install_packages(str(tmp_path))
    assert w._install_worker is None
    assert logs == [(tr("lan_change_busy_op"), "WARN")]


def test_install_rejects_dir_without_apks(qapp, tmp_path, monkeypatch):
    from bpi_vif_manager.gui.i18n import tr

    w = _window_with_manager(qapp)
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.InstallPackagesWorker", MagicMock())
    logs: list = []
    w._log_panel.log = lambda msg, level="INFO": logs.append((msg, level))
    w._on_install_packages(str(tmp_path))
    assert w._install_worker is None
    assert logs == [(tr("pkg_no_apks", path=str(tmp_path)), "WARN")]


def test_install_starts_worker_and_disables_button(qapp, tmp_path, monkeypatch):
    w = _window_with_manager(qapp)
    (tmp_path / "a.apk").write_bytes(b"apk")
    worker_cls = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.InstallPackagesWorker", worker_cls)
    w._on_install_packages(str(tmp_path))
    worker_cls.assert_called_once_with("192.168.1.1", "root", str(tmp_path), w)
    worker_cls.return_value.start.assert_called_once()
    assert not w._system_panel._pkg_install_btn.isEnabled()


def test_poll_state_uses_association_truth(qapp):
    w = _window_with_manager(qapp)
    # Stale IP present at iface level, but RF association is gone -> disconnect
    w._manager.get_interface_statuses.return_value = {
        "vif0_net": {"up": True, "ip": "192.168.1.50"}
    }
    w._manager.get_associated_states.return_value = {0: False}
    w._manager.get_vif_network_name.return_value = "vif0_net"
    s = MagicMock(index=0, ip_address="", state="", band="")
    w._on_poll_statuses([s])
    assert s.state == "disconnect"
    assert s.ip_address == ""


def test_poll_state_online_and_offline(qapp):
    w = _window_with_manager(qapp)
    w._manager.get_vif_network_name.side_effect = lambda idx: f"vif{idx}_net"
    w._manager.get_associated_states.return_value = {0: True, 1: True}
    w._manager.get_interface_statuses.return_value = {
        "vif0_net": {"up": True, "ip": "192.168.1.50"},
    }
    online = MagicMock(index=0, ip_address="", state="", band="")
    offline = MagicMock(index=1, ip_address="", state="", band="")
    w._on_poll_statuses([online, offline])
    assert online.state == "online"
    assert online.ip_address == "192.168.1.50"
    assert offline.state == "offline"


def test_poll_interval_wiring(qapp):
    w = _window_with_manager(qapp)
    w._on_poll_interval_changed(25)
    assert w._poll_interval_s == 25
    w._poll_worker = MagicMock()
    w._on_poll_interval_changed(30)
    w._poll_worker.set_interval.assert_called_once_with(30)


def test_refresh_clients_syncs_device_state(qapp, monkeypatch):
    from bpi_vif_manager.gui.i18n import tr

    monkeypatch.setattr("bpi_vif_manager.gui.main_window.StatusPollWorker", MagicMock())
    w = _window_with_manager(qapp)
    w._manager.discover_existing_vifs.return_value = {"radio1": [0, 1]}
    logs: list = []
    w._log_panel.log = lambda msg, level="INFO": logs.append(msg)
    w._on_refresh_clients()
    assert w._vif_indices == {"radio1": [0, 1]}
    assert w._scan_panel._next_vif_index == 2
    assert logs == [tr("clients_refreshed", count=2)]


def test_refresh_clients_clears_when_empty(qapp, monkeypatch):
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.StatusPollWorker", MagicMock())
    w = _window_with_manager(qapp)
    w._vif_indices = {"radio1": [0]}
    w._manager.discover_existing_vifs.return_value = {}
    w._on_refresh_clients()
    assert w._vif_indices == {}
    assert w._all_vif_indices() == []


def test_vif_result_wakes_poll_worker(qapp):
    w = _window_with_manager(qapp)
    w._poll_worker = MagicMock()
    w._on_vif_result(0, "online", "192.168.1.50")
    w._poll_worker.wake.assert_called_once()
