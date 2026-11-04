import subprocess
from pathlib import Path
from unittest.mock import MagicMock

from bpi_vif_manager.gui.workers import InstallPackagesWorker


def _make_apks(tmp_path, *names):
    for name in names:
        (Path(tmp_path) / name).write_bytes(b"apk")
    return tmp_path


def _ok(*args, **kwargs):
    return subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")


def _fail(*args, **kwargs):
    return subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="boom")


def test_install_uploads_each_apk_and_installs(tmp_path, monkeypatch):
    apk_dir = _make_apks(tmp_path, "libpcap1-1.10.6-r1.apk", "tcpdump-mini-4.99.6-r1.apk")
    scp_calls, ssh_calls = [], []
    monkeypatch.setattr(
        "bpi_vif_manager.gui.workers.upload_file",
        lambda *a, **k: scp_calls.append(a) or _ok(),
    )
    monkeypatch.setattr(
        "bpi_vif_manager.gui.workers.ssh_exec",
        lambda *a, **k: ssh_calls.append(a) or _ok(),
    )
    worker = InstallPackagesWorker("192.168.1.1", "root", str(apk_dir), parent=None)
    logs, results = [], []
    worker.log.connect(lambda msg, level: logs.append(msg))
    worker.completed.connect(results.append)
    worker.run()

    assert len(scp_calls) == 2
    assert scp_calls[0][1] == "root"
    assert scp_calls[0][3] == "/tmp/libpcap1-1.10.6-r1.apk"
    assert ssh_calls and ssh_calls[0][1] == "root"
    cmd = ssh_calls[0][2]
    assert cmd.startswith("apk add --no-network --allow-untrusted ")
    assert "/tmp/libpcap1-1.10.6-r1.apk" in cmd
    assert "/tmp/tcpdump-mini-4.99.6-r1.apk" in cmd
    assert results == [True]


def test_upload_failure_stops_and_reports_error(tmp_path, monkeypatch):
    apk_dir = _make_apks(tmp_path, "a.apk", "b.apk")
    ssh_calls = []
    monkeypatch.setattr("bpi_vif_manager.gui.workers.upload_file", lambda *a, **k: _fail())
    monkeypatch.setattr(
        "bpi_vif_manager.gui.workers.ssh_exec",
        lambda *a, **k: ssh_calls.append(a) or _ok(),
    )
    worker = InstallPackagesWorker("192.168.1.1", "root", str(apk_dir), parent=None)
    logs, results = [], []
    worker.log.connect(lambda msg, level: logs.append((msg, level)))
    worker.completed.connect(results.append)
    worker.run()

    assert results == [False]
    assert ssh_calls == []
    assert any(level == "ERROR" for _, level in logs)


def test_empty_dir_reports_error(tmp_path, monkeypatch):
    scp = MagicMock()
    monkeypatch.setattr("bpi_vif_manager.gui.workers.upload_file", scp)
    worker = InstallPackagesWorker("192.168.1.1", "root", str(tmp_path), parent=None)
    logs, results = [], []
    worker.log.connect(lambda msg, level: logs.append((msg, level)))
    worker.completed.connect(results.append)
    worker.run()

    assert results == [False]
    scp.assert_not_called()
    assert any(level == "ERROR" for _, level in logs)


def test_install_command_failure_reports_error(tmp_path, monkeypatch):
    apk_dir = _make_apks(tmp_path, "a.apk")
    monkeypatch.setattr("bpi_vif_manager.gui.workers.upload_file", lambda *a, **k: _ok())
    monkeypatch.setattr("bpi_vif_manager.gui.workers.ssh_exec", lambda *a, **k: _fail())
    worker = InstallPackagesWorker("192.168.1.1", "root", str(apk_dir), parent=None)
    logs, results = [], []
    worker.log.connect(lambda msg, level: logs.append((msg, level)))
    worker.completed.connect(results.append)
    worker.run()

    assert results == [False]
    assert any(level == "ERROR" and "boom" in msg for msg, level in logs)
