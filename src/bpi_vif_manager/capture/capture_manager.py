"""Wireless packet capture via BPi monitor interfaces."""

from __future__ import annotations

import subprocess

from bpi_vif_manager.ssh_utils import CREATE_NO_WINDOW, ssh_exec


class CaptureManager:
    """Manage wireless packet capture on BPi."""

    def __init__(self, host: str, username: str = "root"):
        self._host = host
        self._username = username

    def _ssh_exec(self, cmd: str, timeout: int = 15) -> subprocess.CompletedProcess:
        return ssh_exec(self._host, self._username, cmd, timeout=timeout)

    def create_monitor(self, phy: str, iface_name: str) -> bool:
        """Create a monitor mode interface on the given phy."""
        try:
            # Clean up any leftover interface with the same name
            self._ssh_exec(f"iw dev {iface_name} del")
            result = self._ssh_exec(f"iw phy {phy} interface add {iface_name} type monitor")
            if result.returncode != 0:
                return False
            result = self._ssh_exec(f"ip link set {iface_name} up")
            return result.returncode == 0
        except Exception:
            return False

    def set_channel(self, iface: str, channel: int, bandwidth: str) -> bool:
        """Set channel and bandwidth on a monitor interface."""
        try:
            result = self._ssh_exec(f"iw dev {iface} set channel {channel} {bandwidth}")
            return result.returncode == 0
        except Exception:
            return False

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
