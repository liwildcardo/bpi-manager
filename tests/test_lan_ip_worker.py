import subprocess
from unittest.mock import MagicMock

from bpi_vif_manager.gui.workers import ChangeLanIpWorker
from bpi_vif_manager.lan_ip import LanIpError


def _make_worker(manager):
    return ChangeLanIpWorker(
        manager, "192.168.1.1", "root", "pw", "192.168.2.1", parent=None
    )


def test_write_failure_reports_write_stage(monkeypatch):
    manager = MagicMock()
    manager.set_lan_ip.side_effect = RuntimeError("ubus rejected")
    worker = _make_worker(manager)
    errors, successes, ssh_calls = [], [], []
    worker.error.connect(lambda stage, detail: errors.append((stage, detail)))
    worker.success.connect(lambda *_: successes.append(True))
    monkeypatch.setattr(
        "bpi_vif_manager.gui.workers.ssh_exec",
        lambda *a, **k: ssh_calls.append(a),
    )
    worker.run()
    assert errors and errors[0][0] == "write"
    assert "ubus rejected" in errors[0][1]
    assert successes == []
    assert ssh_calls == []


def test_ssh_timeout_still_reconnects(monkeypatch):
    manager = MagicMock()
    worker = _make_worker(manager)
    monkeypatch.setattr(
        "bpi_vif_manager.gui.workers.ssh_exec",
        MagicMock(side_effect=subprocess.TimeoutExpired(cmd="ssh", timeout=20)),
    )
    new_client = MagicMock()
    probe = MagicMock(return_value=new_client)
    monkeypatch.setattr("bpi_vif_manager.gui.workers.probe_login", probe)
    monkeypatch.setattr(
        "bpi_vif_manager.wireless_manager.WirelessManager.get_radios",
        lambda self: [],
    )
    successes, errors = [], []
    worker.success.connect(lambda *_: successes.append(True))
    worker.error.connect(lambda stage, detail: errors.append(stage))
    worker.run()
    assert manager.set_lan_ip.call_args.args == ("192.168.2.1",)
    probe.assert_called_once_with("192.168.2.1", "root", "pw")
    assert len(successes) == 1 and errors == []


def test_reconnect_failure_reports_reconnect_stage(monkeypatch):
    manager = MagicMock()
    worker = _make_worker(manager)
    monkeypatch.setattr(
        "bpi_vif_manager.gui.workers.ssh_exec",
        MagicMock(return_value=None),
    )
    monkeypatch.setattr(
        "bpi_vif_manager.gui.workers.probe_login",
        MagicMock(side_effect=LanIpError("Device at 192.168.2.1 not reachable within 90s")),
    )
    errors, successes = [], []
    worker.error.connect(lambda stage, detail: errors.append(stage))
    worker.success.connect(lambda *_: successes.append(True))
    worker.run()
    assert errors == ["reconnect"]
    assert successes == []
