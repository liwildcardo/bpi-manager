"""Wireless packet capture via BPi monitor interfaces."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass

from bpi_vif_manager.ssh_utils import CREATE_NO_WINDOW, ssh_exec


@dataclass
class _Interface:
    phy: str
    name: str
    kind: str = ""
    channel: int = 0
    bandwidth: str = ""


def _interfaces(output: str) -> list[_Interface]:
    result: list[_Interface] = []
    phy = ""
    current = None
    for line in map(str.strip, output.splitlines()):
        if match := re.fullmatch(r"phy#(\d+)", line):
            phy, current = f"phy{match[1]}", None
        elif phy and line.startswith("Interface "):
            current = _Interface(phy, line.removeprefix("Interface "))
            result.append(current)
        elif current is not None:
            if line.startswith("type "):
                current.kind = line.removeprefix("type ")
            elif match := re.match(
                r"channel (\d+) \((\d+) MHz\), width: (\d+) MHz, center1: (\d+) MHz", line
            ):
                channel, frequency, width, center = map(int, match.groups())
                current.channel = channel
                if width == 40:
                    current.bandwidth = "HT40+" if center > frequency else "HT40-"
                else:
                    current.bandwidth = {20: "HT20"}.get(width, f"{width}MHz")
    return result


_WIDTHS = {"HT20": 20, "HT40+": 40, "HT40-": 40, "80MHz": 80, "160MHz": 160, "320MHz": 320}


class CaptureManager:
    """Manage wireless packet capture on BPi."""

    def __init__(self, host: str, username: str = "root"):
        self._host = host
        self._username = username

    def _ssh_exec(self, cmd: str, timeout: int = 15) -> subprocess.CompletedProcess:
        return ssh_exec(self._host, self._username, cmd, timeout=timeout)

    def create_monitor(self, phy: str, iface_name: str) -> bool:
        """Create a monitor mode interface on the given phy."""
        created = False
        try:
            # Clean up any leftover interface with the same name
            self._ssh_exec(f"iw dev {iface_name} del")
            result = self._ssh_exec(f"iw phy {phy} interface add {iface_name} type monitor")
            if result.returncode != 0:
                return False
            created = True
            result = self._ssh_exec(f"ip link set {iface_name} up")
            if result.returncode == 0:
                return True
        except Exception:
            pass
        if created:
            self.delete_monitor(iface_name)
        return False

    def _read_interfaces(self) -> list[_Interface]:
        result = self._ssh_exec("iw dev")
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "could not read wireless interfaces")
        return _interfaces(result.stdout)

    @staticmethod
    def _active_channel(interfaces: list[_Interface], phy: str) -> tuple[int, str] | None:
        active = [
            item for item in interfaces
            if item.phy == phy and item.kind not in ("monitor", "") and item.channel
        ]
        if not active:
            return None
        channels = {item.channel for item in active}
        if len(channels) != 1:
            raise RuntimeError(f"{phy} has multiple active channels")
        width = max(_WIDTHS.get(item.bandwidth, 0) for item in active)
        modes = {item.bandwidth for item in active if _WIDTHS.get(item.bandwidth, 0) == width}
        if len(modes) != 1:
            raise RuntimeError(f"{phy} has conflicting active channel widths")
        return active[0].channel, modes.pop()

    def get_active_channel(self, phy: str) -> tuple[int, str]:
        active = self._active_channel(self._read_interfaces(), phy)
        if active is None:
            raise RuntimeError(f"{phy} has no active channel; specify one manually")
        return active

    def set_channel(self, iface: str, channel: int, bandwidth: str) -> bool:
        """Reuse the active channel or tune an idle radio."""
        bandwidth = {"HT80": "80MHz", "HT160": "160MHz"}.get(bandwidth, bandwidth)
        if bandwidth not in _WIDTHS:
            raise ValueError(f"unsupported capture bandwidth: {bandwidth}")
        interfaces = self._read_interfaces()
        monitor = next((item for item in interfaces if item.name == iface), None)
        if monitor is None or monitor.kind != "monitor":
            raise RuntimeError(f"monitor interface {iface} not found")
        active = self._active_channel(interfaces, monitor.phy)
        if active == (channel, bandwidth):
            return True
        if active is not None:
            raise RuntimeError(
                f"{monitor.phy} is using channel {active[0]} {active[1]}; "
                "choose its active channel or enable follow mode"
            )
        result = self._ssh_exec(f"iw dev {iface} set channel {channel} {bandwidth}")
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "channel setup failed")
        return True

    def start_capture(self, iface: str) -> subprocess.Popen | None:
        """Start tcpdump on BPi, returning the SSH process with piped stdout."""
        try:
            proc = subprocess.Popen(
                [
                    "ssh",
                    "-o",
                    "StrictHostKeyChecking=no",
                    "-o",
                    "ConnectTimeout=5",
                    f"{self._username}@{self._host}",
                    f"tcpdump -i {iface} -w -",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=CREATE_NO_WINDOW,
            )
            return proc
        except Exception:
            return None

    def stop_capture(self, proc: subprocess.Popen | None) -> None:
        """Stop an active capture process."""
        if proc is None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def delete_monitor(self, iface: str) -> None:
        """Delete a monitor interface."""
        try:
            self._ssh_exec(f"iw dev {iface} del")
        except Exception:
            pass
