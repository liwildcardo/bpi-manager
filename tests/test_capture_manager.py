"""Tests for CaptureManager (console-window-free tcpdump spawn)."""

import subprocess
from unittest.mock import MagicMock

import pytest

from bpi_vif_manager.capture.capture_manager import CaptureManager


@pytest.mark.parametrize("channel", [36, 44])
def test_capture_reuses_each_radios_operating_channel(monkeypatch, channel):
    frequency = 5000 + 5 * channel
    radio_output = (
        "phy#1\n\tInterface phy1-sta0\n\t\ttype managed\n"
        f"\t\tchannel {channel} ({frequency} MHz), width: 20 MHz, center1: {frequency} MHz\n"
        "\tInterface phy1-ap0\n\t\ttype AP\n"
        f"\t\tchannel {channel} ({frequency} MHz), width: 80 MHz, center1: 5210 MHz\n"
        "\tInterface mon1\n\t\ttype monitor\n"
    )
    mgr = CaptureManager("192.0.2.1")
    commands = []

    def run(command):
        commands.append(command)
        assert command == "iw dev"
        return subprocess.CompletedProcess(command, 0, radio_output, "")

    monkeypatch.setattr(mgr, "_ssh_exec", run)
    assert mgr.get_active_channel("phy1") == (channel, "80MHz")
    assert mgr.set_channel("mon1", channel, "80MHz")
    with pytest.raises(RuntimeError, match=f"phy1 is using channel {channel}"):
        mgr.set_channel("mon1", 48, "80MHz")
    assert commands == ["iw dev"] * 3


def test_manual_channel_tunes_an_idle_radio(monkeypatch):
    mgr = CaptureManager("192.0.2.1")
    commands = []

    def run(command):
        commands.append(command)
        status = "phy#1\n\tInterface mon1\n\t\ttype monitor\n" if command == "iw dev" else ""
        return subprocess.CompletedProcess(command, 0, status, "")

    monkeypatch.setattr(mgr, "_ssh_exec", run)
    assert mgr.set_channel("mon1", 36, "HT80")
    assert commands == ["iw dev", "iw dev mon1 set channel 36 80MHz"]


def test_monitor_is_removed_if_link_up_fails(monkeypatch):
    mgr = CaptureManager("192.0.2.1")
    commands = []

    def run(command):
        commands.append(command)
        return subprocess.CompletedProcess(command, int(command.startswith("ip link")), "", "")

    monkeypatch.setattr(mgr, "_ssh_exec", run)
    assert not mgr.create_monitor("phy1", "mon1")
    assert commands[-2:] == ["ip link set mon1 up", "iw dev mon1 del"]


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
