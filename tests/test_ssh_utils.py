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
