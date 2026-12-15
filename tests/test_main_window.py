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
        "DeleteVifsWorker",
        "ReconnectVifsWorker",
        "_CleanupWorker",
        "CaptureWorker",
        "CaptureManager",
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
    w._on_delete_vifs([0])
    w._on_reconnect_vifs([0])
    w._on_delete_all_vifs()
    w._on_start_capture({"2g": True, "5g": False, "2g_channel": 36, "2g_bw": "HT20"})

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


def test_delete_vifs_starts_batch_worker_with_indices(qapp, monkeypatch):
    from bpi_vif_manager.gui import main_window as mw

    worker_cls = MagicMock()
    monkeypatch.setattr(mw, "DeleteVifsWorker", worker_cls)
    w = _window_with_manager(qapp)
    w._on_delete_vifs([0, 2])
    worker_cls.assert_called_once_with(w._manager, [0, 2], w)
    worker_cls.return_value.start.assert_called_once()
    assert w._vif_operation_in_progress is True


def test_delete_vifs_noop_without_indices(qapp, monkeypatch):
    from bpi_vif_manager.gui import main_window as mw

    worker_cls = MagicMock()
    monkeypatch.setattr(mw, "DeleteVifsWorker", worker_cls)
    w = _window_with_manager(qapp)
    w._on_delete_vifs([])
    worker_cls.assert_not_called()
    assert w._vif_operation_in_progress is False


def test_vifs_deleted_removes_indices_and_unlocks(qapp, monkeypatch):
    w = _window_with_manager(qapp)
    monkeypatch.setattr(w, "_restart_polling", lambda: None)
    w._vif_indices = {"radio0": [0, 2], "radio1": [5]}
    w._vif_operation_in_progress = True
    w._on_vifs_deleted([0, 2])
    assert w._vif_indices == {"radio0": [], "radio1": [5]}
    assert w._vif_operation_in_progress is False


def test_reconnect_vifs_starts_worker_with_indices(qapp, monkeypatch):
    from bpi_vif_manager.gui import main_window as mw

    worker_cls = MagicMock()
    monkeypatch.setattr(mw, "ReconnectVifsWorker", worker_cls)
    w = _window_with_manager(qapp)
    w._on_reconnect_vifs([1])
    worker_cls.assert_called_once_with(w._manager, [1], w)
    worker_cls.return_value.start.assert_called_once()
    assert w._vif_operation_in_progress is True


# ---------------------------------------------------------------------------
# Virtual wired clients (Task 6)
# ---------------------------------------------------------------------------


def test_create_wired_rejects_invalid_vlan(qapp, monkeypatch):
    from bpi_vif_manager.gui.i18n import tr

    monkeypatch.setattr("bpi_vif_manager.gui.main_window.CreateWiredClientsWorker", MagicMock())
    w = _window_with_manager(qapp)
    logs = []
    w._log_panel.log = lambda m, level="INFO": logs.append((m, level))
    w._on_create_wired(3, "70000")
    assert logs == [(tr("wired_vlan_invalid"), "WARN")]
    w._on_create_wired(3, "abc")
    assert logs[-1] == (tr("wired_vlan_invalid"), "WARN")


def test_create_wired_blocked_during_lan_change(qapp, monkeypatch):
    from bpi_vif_manager.gui.i18n import tr

    cls = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.CreateWiredClientsWorker", cls)
    w = _window_with_manager(qapp)
    logs = []
    w._log_panel.log = lambda m, level="INFO": logs.append((m, level))
    w._lan_ip_worker = MagicMock()
    w._on_create_wired(3, "")
    assert logs == [(tr("lan_change_busy_op"), "WARN")]
    cls.assert_not_called()


def test_create_wired_starts_worker_with_vlan(qapp, monkeypatch):
    cls = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.CreateWiredClientsWorker", cls)
    w = _window_with_manager(qapp)
    w._on_create_wired(4, " 100 ")
    cls.assert_called_once()
    assert cls.call_args.args[1] == 4
    assert cls.call_args.args[2] == 100
    assert not w._wired_panel._create_btn.isEnabled()


def test_connect_discovers_and_self_heals_wired(qapp, monkeypatch):
    wm_cls = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.WiredManager", wm_cls)
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.WiredPollWorker", MagicMock())
    w = _window_with_manager(qapp)
    w._manager.discover_existing_vifs.return_value = {}  # 无线侧无残留，聚焦有线发现
    # 修订（控制器决定）：自愈仅在无残留 wcl_* 时执行 → 残留集合为空
    wm_cls.return_value.discover_existing.return_value = {}
    w._on_connected(w._manager, [])
    wm_cls.return_value.restore_wan_if_ours.assert_called_once()
    wm_cls.return_value.discover_existing.assert_called_once()


def test_connect_sets_fan_mode_to_auto(qapp, monkeypatch):
    """Connecting must put the fan into auto mode, not leave/write it off."""
    wm_cls = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.WiredManager", wm_cls)
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.WiredPollWorker", MagicMock())
    w = _window_with_manager(qapp)
    w._manager.discover_existing_vifs.return_value = {}
    wm_cls.return_value.discover_existing.return_value = {}
    w._on_connected(w._manager, [])
    w._manager.set_fan_mode.assert_called_once_with("auto")
    assert w._system_panel._fan_auto.isChecked()


def test_connect_keeps_wan_suppressed_with_residual_wired(qapp, monkeypatch):
    wm_cls = MagicMock()
    poll_cls = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.WiredManager", wm_cls)
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.WiredPollWorker", poll_cls)
    w = _window_with_manager(qapp)
    w._manager.discover_existing_vifs.return_value = {}
    wm_cls.return_value.discover_existing.return_value = {0: {"macaddr": "02:aa", "vlan_id": None}}
    w._on_connected(w._manager, [])
    wm_cls.return_value.restore_wan_if_ours.assert_not_called()
    poll_cls.assert_called_once()
    assert w._wired_poll_worker is poll_cls.return_value


def test_close_cleanup_includes_wired(qapp, monkeypatch):
    cleanup = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window._CleanupWorker", cleanup)
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.QEventLoop", MagicMock())
    w = _window_with_manager(qapp)
    w._vif_indices = {"radio1": [0]}
    w.closeEvent(MagicMock())
    assert cleanup.call_args.args[1] is w._wired_manager


def test_close_cleans_wired_only_session(qapp, monkeypatch):
    cleanup = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window._CleanupWorker", cleanup)
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.QEventLoop", MagicMock())
    w = _window_with_manager(qapp)
    w._vif_indices = {}  # no wireless VIFs
    w._wired_manager = MagicMock()
    w._wired_manager.discover_existing.return_value = {0: {"macaddr": "02:aa", "vlan_id": None}}
    w.closeEvent(MagicMock())
    cleanup.assert_called_once()
    assert cleanup.call_args.args[0] is w._manager
    assert cleanup.call_args.args[1] is w._wired_manager


def test_close_skips_cleanup_when_nothing_residual(qapp, monkeypatch):
    cleanup = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window._CleanupWorker", cleanup)
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.QEventLoop", MagicMock())
    w = _window_with_manager(qapp)
    w._vif_indices = {}
    w._wired_manager = MagicMock()
    w._wired_manager.discover_existing.return_value = {}
    w._wired_manager.has_wan_marker.return_value = False  # explicit: no marker
    w.closeEvent(MagicMock())
    cleanup.assert_not_called()


def test_close_probe_failure_still_cleans_wireless(qapp, monkeypatch):
    cleanup = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window._CleanupWorker", cleanup)
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.QEventLoop", MagicMock())
    w = _window_with_manager(qapp)
    w._vif_indices = {"radio1": [0]}
    w._wired_manager = MagicMock()
    w._wired_manager.discover_existing.side_effect = RuntimeError("device gone")
    event = MagicMock()
    w.closeEvent(event)
    cleanup.assert_called_once()
    event.accept.assert_called_once()


def test_close_probe_failure_on_skip_path_still_accepts(qapp, monkeypatch):
    cleanup = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window._CleanupWorker", cleanup)
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.QEventLoop", MagicMock())
    w = _window_with_manager(qapp)
    w._vif_indices = {"radio1": [0]}
    w._wired_manager = MagicMock()
    w._wired_manager.discover_existing.side_effect = RuntimeError("device gone")
    w._lan_ip_worker = MagicMock()  # LAN change in flight
    event = MagicMock()
    w.closeEvent(event)
    cleanup.assert_not_called()
    event.accept.assert_called_once()


def test_cleanup_worker_cleans_wired_when_provided(qapp):
    from bpi_vif_manager.gui.main_window import _CleanupWorker

    manager = MagicMock()
    wired = MagicMock()
    _CleanupWorker(manager, wired).run()
    manager.cleanup_all_vifs.assert_called_once()
    wired.cleanup_all.assert_called_once()


def test_delete_wired_starts_worker_with_index(qapp, monkeypatch):
    cls = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.DeleteWiredClientsWorker", cls)
    w = _window_with_manager(qapp)
    w._wired_manager = MagicMock()
    w._on_delete_wired(5)
    cls.assert_called_once()
    assert cls.call_args.args[1] == [5]


def test_delete_all_wired_uses_discovered_indices(qapp, monkeypatch):
    cls = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.DeleteWiredClientsWorker", cls)
    w = _window_with_manager(qapp)
    w._wired_manager = MagicMock()
    w._wired_manager.discover_existing.return_value = {2: {}, 0: {}, 1: {}}
    w._on_delete_all_wired()
    cls.assert_called_once()
    assert cls.call_args.args[1] == [0, 1, 2]


def test_wired_created_reenables_and_reports(qapp, monkeypatch):
    from bpi_vif_manager.gui.i18n import tr

    monkeypatch.setattr("bpi_vif_manager.gui.main_window.WiredPollWorker", MagicMock())
    w = _window_with_manager(qapp)
    w._wired_manager = MagicMock()
    logs = []
    w._log_panel.log = lambda m, level="INFO": logs.append(m)
    w._wired_panel.set_enabled(False)
    w._on_wired_created(2, 3)
    assert logs[0] == tr("wired_created_done", ok=2, total=3)
    assert w._wired_panel._create_btn.isEnabled()


def test_wired_deleted_restores_wan_when_last(qapp):
    w = _window_with_manager(qapp)
    wired = MagicMock()
    w._wired_manager = wired
    wired.discover_existing.return_value = {}
    w._on_wired_deleted()
    wired.restore_wan_if_ours.assert_called_once()


def test_wired_deleted_keeps_wan_suppressed_with_residuals(qapp):
    w = _window_with_manager(qapp)
    wired = MagicMock()
    w._wired_manager = wired
    wired.discover_existing.return_value = {0: {"macaddr": "02:aa", "vlan_id": None}}
    w._on_wired_deleted()
    wired.restore_wan_if_ours.assert_not_called()


def test_refresh_wired_updates_table_and_logs(qapp):
    from bpi_vif_manager.gui.i18n import tr
    from bpi_vif_manager.models import WiredClientStatus

    w = _window_with_manager(qapp)
    wired = MagicMock()
    w._wired_manager = wired
    wired.discover_existing.return_value = {0: {}, 1: {}}
    wired.get_client_statuses.return_value = [
        WiredClientStatus(0, "02:aa", None, "192.168.1.8", "online"),
        WiredClientStatus(1, "02:bb", 100, "", "disconnect"),
    ]
    logs = []
    w._log_panel.log = lambda m, level="INFO": logs.append(m)
    w._on_refresh_wired()
    wired.discover_existing.assert_called_once()
    assert w._wired_panel._table.rowCount() == 2
    assert logs == [tr("wired_refreshed", count=2)]


def test_refresh_wired_silent_without_manager(qapp):
    w = _window_with_manager(qapp)
    w._wired_manager = None
    w._on_refresh_wired()


def test_wired_interval_change_updates_live_worker(qapp):
    w = _window_with_manager(qapp)
    w._on_wired_interval_changed(25)
    assert w._wired_interval_s == 25
    w._wired_poll_worker = MagicMock()
    w._on_wired_interval_changed(30)
    w._wired_poll_worker.set_interval.assert_called_once_with(30)


def test_disconnect_stops_wired_poll_and_disables_panel(qapp):
    w = _window_with_manager(qapp)
    w._wired_manager = MagicMock()
    poll = MagicMock()
    w._wired_poll_worker = poll
    w._on_disconnect()
    poll.stop.assert_called_once()
    assert w._wired_manager is None
    assert not w._wired_panel._create_btn.isEnabled()


# ---------------------------------------------------------------------------
# Final fix wave: LAN-change interplay, wan rollback, probe guards
# ---------------------------------------------------------------------------


def test_lan_change_blocked_during_wired_op(qapp, monkeypatch):
    from bpi_vif_manager.gui.i18n import tr

    cls = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.ChangeLanIpWorker", cls)
    w = _window_with_manager(qapp)
    w._wired_op_in_progress = True
    logs: list = []
    w._log_panel.log = lambda msg, level="INFO": logs.append((msg, level))
    w._on_apply_lan_ip("192.168.2.1")
    assert logs == [(tr("lan_ip_busy"), "WARN")]
    assert w._lan_ip_worker is None
    cls.assert_not_called()


def test_lan_change_stops_wired_polling(qapp, monkeypatch):
    cls = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.ChangeLanIpWorker", cls)
    w = _window_with_manager(qapp)
    stopped: list = []
    monkeypatch.setattr(w, "_stop_wired_polling", lambda: stopped.append(True))
    w._on_apply_lan_ip("192.168.2.1")
    assert stopped == [True]
    assert w._lan_ip_worker is cls.return_value


def test_wired_op_lock_set_on_create_and_cleared_on_created(qapp, monkeypatch):
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.CreateWiredClientsWorker", MagicMock())
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.WiredPollWorker", MagicMock())
    w = _window_with_manager(qapp)
    w._wired_op_in_progress = False
    w._on_create_wired(2, "")
    assert w._wired_op_in_progress is True
    w._wired_manager = MagicMock()
    w._on_wired_created(2, 2)
    assert w._wired_op_in_progress is False


def test_wired_op_lock_set_on_delete_and_cleared_on_deleted(qapp, monkeypatch):
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.DeleteWiredClientsWorker", MagicMock())
    w = _window_with_manager(qapp)
    w._wired_op_in_progress = False
    w._wired_manager = MagicMock()
    w._on_delete_wired(3)
    assert w._wired_op_in_progress is True
    w._on_wired_deleted()
    assert w._wired_op_in_progress is False


def test_create_zero_clients_restores_wan(qapp, monkeypatch):
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.WiredPollWorker", MagicMock())
    w = _window_with_manager(qapp)
    wired = MagicMock()
    w._wired_manager = wired
    wired.discover_existing.return_value = {}
    w._on_wired_created(0, 2)
    wired.restore_wan_if_ours.assert_called_once()


def test_close_marker_only_triggers_cleanup(qapp, monkeypatch):
    cleanup = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window._CleanupWorker", cleanup)
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.QEventLoop", MagicMock())
    w = _window_with_manager(qapp)
    w._vif_indices = {}  # no wireless VIFs
    w._wired_manager = MagicMock()
    w._wired_manager.discover_existing.return_value = {}  # no wired residuals
    w._wired_manager.has_wan_marker.return_value = True  # marker left behind
    w.closeEvent(MagicMock())
    cleanup.assert_called_once()


def test_refresh_probe_failure_logs_and_returns(qapp):
    from bpi_vif_manager.gui.i18n import tr

    w = _window_with_manager(qapp)
    wired = MagicMock()
    w._wired_manager = wired
    wired.discover_existing.side_effect = RuntimeError("device gone")
    logs: list = []
    w._log_panel.log = lambda msg, level="INFO": logs.append((msg, level))
    w._on_refresh_wired()  # must not raise
    wired.get_client_statuses.assert_not_called()  # degrade: no update
    assert w._wired_panel._table.rowCount() == 0
    assert logs == [(tr("wired_probe_failed"), "WARN")]


def test_connect_wired_probe_failure_degrades(qapp, monkeypatch):
    wm_cls = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.WiredManager", wm_cls)
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.WiredPollWorker", MagicMock())
    w = _window_with_manager(qapp)
    w._manager.discover_existing_vifs.return_value = {}
    wm_cls.return_value.discover_existing.side_effect = RuntimeError("device gone")
    w._on_connected(w._manager, [])  # must not raise
    assert w._wired_panel._table.rowCount() == 0  # degrade: empty panel
    assert w._wired_poll_worker is None  # degrade: unpolled


def test_wired_deleted_probe_failure_skips_restore(qapp):
    from bpi_vif_manager.gui.i18n import tr

    w = _window_with_manager(qapp)
    wired = MagicMock()
    w._wired_manager = wired
    wired.discover_existing.side_effect = RuntimeError("device gone")
    logs: list = []
    w._log_panel.log = lambda msg, level="INFO": logs.append((msg, level))
    w._on_wired_deleted()  # must not raise
    wired.restore_wan_if_ours.assert_not_called()  # skip check this cycle
    assert logs[0] == (tr("wired_probe_failed"), "WARN")


def test_wired_created_probe_failure_skips_restore(qapp, monkeypatch):
    from bpi_vif_manager.gui.i18n import tr

    monkeypatch.setattr("bpi_vif_manager.gui.main_window.WiredPollWorker", MagicMock())
    w = _window_with_manager(qapp)
    wired = MagicMock()
    w._wired_manager = wired
    wired.discover_existing.side_effect = RuntimeError("device gone")
    logs: list = []
    w._log_panel.log = lambda msg, level="INFO": logs.append((msg, level))
    w._on_wired_created(0, 2)  # must not raise
    wired.restore_wan_if_ours.assert_not_called()  # skip check this cycle
    assert (tr("wired_probe_failed"), "WARN") in logs


def test_delete_all_wired_probe_failure_logs_and_returns(qapp, monkeypatch):
    from bpi_vif_manager.gui.i18n import tr

    cls = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.main_window.DeleteWiredClientsWorker", cls)
    w = _window_with_manager(qapp)
    w._wired_manager = MagicMock()
    w._wired_manager.discover_existing.side_effect = RuntimeError("device gone")
    logs: list = []
    w._log_panel.log = lambda msg, level="INFO": logs.append((msg, level))
    w._on_delete_all_wired()  # must not raise
    cls.assert_not_called()  # degrade: log and return
    assert logs == [(tr("wired_probe_failed"), "WARN")]
