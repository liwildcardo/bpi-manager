"""Tests for SSH helpers (console-window-free subprocess creation)."""

import subprocess

from bpi_vif_manager import ssh_utils


def _expected_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def test_ssh_exec_spawns_ssh_without_console_window(monkeypatch):
    """Windowed GUIs must not flash a console: ssh is spawned hidden on Windows."""
    captured: dict = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(ssh_utils.subprocess, "run", fake_run)
    ssh_utils.ssh_exec("192.168.1.1", "root", "echo hi")
    assert captured["kwargs"].get("creationflags") == _expected_flags()
    assert captured["cmd"][0] == "ssh"


def test_ssh_exec_streams_script_as_lf_bytes_and_checks_alive(monkeypatch):
    def fake_run(cmd, **kwargs):
        assert cmd[-2:] == ["root@192.168.1.1", "sh -s"]
        assert "ServerAliveInterval=2" in cmd and "ServerAliveCountMax=2" in cmd
        assert kwargs["input"] == b"echo ready\necho done\n"
        assert kwargs["creationflags"] == _expected_flags()
        return subprocess.CompletedProcess(cmd, 0, b"ready\ndone\n", b"")

    monkeypatch.setattr(ssh_utils.subprocess, "run", fake_run)
    result = ssh_utils.ssh_exec("192.168.1.1", "root", "sh -s", script="echo ready\necho done\n")
    assert result.stdout == "ready\ndone\n"


def test_upload_file_spawns_ssh_without_console_window(monkeypatch, tmp_path):
    captured: dict = {}
    local = tmp_path / "fw.apk"
    local.write_bytes(b"apk")

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(ssh_utils.subprocess, "run", fake_run)
    ssh_utils.upload_file("192.168.1.1", "root", str(local), "/tmp/fw.apk")
    assert captured["kwargs"].get("creationflags") == _expected_flags()
    assert captured["cmd"][0] == "ssh"
