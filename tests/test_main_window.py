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
