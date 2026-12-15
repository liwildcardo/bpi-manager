"""Tests for CaptureManager (console-window-free tcpdump spawn)."""

import subprocess
from unittest.mock import MagicMock

from bpi_vif_manager.capture.capture_manager import CaptureManager


def test_start_capture_spawns_ssh_without_console_window(monkeypatch):
    """The capture subprocess must stay hidden in a windowed GUI build."""
    captured: dict = {}

    def fake_popen(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return MagicMock()

    monkeypatch.setattr("bpi_vif_manager.capture.capture_manager.subprocess.Popen", fake_popen)
    mgr = CaptureManager("192.168.1.1")
    proc = mgr.start_capture("mon0")
    assert proc is not None
    assert captured["kwargs"].get("creationflags") == getattr(subprocess, "CREATE_NO_WINDOW", 0)
    assert captured["cmd"][0] == "ssh"
