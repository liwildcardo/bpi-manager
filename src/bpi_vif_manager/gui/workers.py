"""QThread workers for async ubus operations."""

from __future__ import annotations

import random
import shlex
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QThread, Signal

from bpi_vif_manager.lan_ip import LanIpError, probe_login
from bpi_vif_manager.models import ApInfo, RadioInfo, VifConfig, VifStatus  # noqa: F401
from bpi_vif_manager.simulation._ssh import ssh_exec, upload_file
from bpi_vif_manager.ubus_client import UbusClient
from bpi_vif_manager.wireless_manager import WirelessManager

if TYPE_CHECKING:
    from bpi_vif_manager.capture.capture_manager import CaptureManager
    from bpi_vif_manager.simulation.config import SimulationConfig
    from bpi_vif_manager.simulation.traffic_gen import TrafficGenerator
    from bpi_vif_manager.wired_manager import WiredManager


class ConnectWorker(QThread):
    """Authenticate with BPi and fetch radio info."""

    success = Signal(object, list)  # WirelessManager, list[RadioInfo]
    error = Signal(str)

    def __init__(self, host: str, username: str, password: str, parent=None):
        super().__init__(parent)
        self.host = host
        self.username = username
        self.password = password

    def run(self):
        try:
            client = UbusClient(host=self.host)
            if not client.login(self.username, self.password):
                self.error.emit("Authentication failed. Check password.")
                return
            wm = WirelessManager(client)
            radios = wm.get_radios()
            self.success.emit(wm, radios)
        except Exception as e:
            self.error.emit(f"Connection failed: {e}")


class ScanWorker(QThread):
    """Scan for APs on a given radio."""

    completed = Signal(list)  # list[ApInfo]
    error = Signal(str)

    def __init__(self, manager: WirelessManager, radio_name: str, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.radio_name = radio_name

    def run(self):
        try:
            aps = self.manager.scan(self.radio_name)
            self.completed.emit(aps)
        except Exception as e:
            self.error.emit(f"Scan failed: {e}")


class CreateVifWorker(QThread):
    """Create VIFs one by one with association monitoring and DHCP.

    For each VIF:
    1. Create UCI config + restart wireless
    2. Wait for wireless association (up to 30s)
    3. If associated, retry DHCP
    4. Log each step, then proceed to next VIF
    """

    log = Signal(str, str)  # message, level ("INFO"/"WARN"/"ERROR")
    vif_result = Signal(int, str, str)  # index, state, ip
    completed = Signal()

    ASSOC_TIMEOUT_S = 30
    ASSOC_CHECK_INTERVAL_MS = 500  # check every 500ms for faster response
    DHCP_RETRIES = 3
    DHCP_RETRY_INTERVAL_S = 5

    def __init__(self, manager: WirelessManager, configs: list[VifConfig], parent=None):
        super().__init__(parent)
        self.manager = manager
        self.configs = configs
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        total = len(self.configs)
        for i, cfg in enumerate(self.configs, 1):
            if self._cancelled:
                break
            self.log.emit(
                f"[{i}/{total}] Creating VIF-{cfg.index} -> {cfg.ssid} ({cfg.bssid})...",
                "INFO",
            )
            try:
                self.manager.create_vif(cfg)
            except Exception as e:
                self.log.emit(
                    f"[{i}/{total}] VIF-{cfg.index} creation failed: {e}",
                    "ERROR",
                )
                self.vif_result.emit(cfg.index, "disconnect", "")
                continue

            self.log.emit(
                f"[{i}/{total}] VIF-{cfg.index} created, waiting for association...",
                "INFO",
            )
            self._wait_associate_and_dhcp(cfg.index, i, total)
        self.completed.emit()

    def _wait_associate_and_dhcp(self, index: int, step: int, total: int) -> None:
        net_name = self.manager.get_vif_network_name(index)

        # Phase 1: Wait for association (check every 500ms, timeout 30s)
        associated = False
        elapsed_ms = 0
        timeout_ms = self.ASSOC_TIMEOUT_S * 1000
        while elapsed_ms < timeout_ms:
            if self._cancelled:
                return
            statuses = self.manager.get_interface_statuses()
            info = statuses.get(net_name, {})
            if info.get("up", False):
                associated = True
                self.log.emit(
                    f"[{step}/{total}] VIF-{index} associated (after {elapsed_ms / 1000:.1f}s)",
                    "INFO",
                )
                break
            self.msleep(self.ASSOC_CHECK_INTERVAL_MS)
            elapsed_ms += self.ASSOC_CHECK_INTERVAL_MS

        if not associated:
            self.log.emit(
                f"[{step}/{total}] VIF-{index} association timeout ({self.ASSOC_TIMEOUT_S}s)",
                "WARN",
            )
            self.vif_result.emit(index, "disconnect", "")
            return

        # Phase 2: DHCP
        self.log.emit(
            f"[{step}/{total}] VIF-{index} starting DHCP...",
            "INFO",
        )
        for attempt in range(1, self.DHCP_RETRIES + 1):
            if self._cancelled:
                return
            statuses = self.manager.get_interface_statuses()
            info = statuses.get(net_name, {})
            ip = info.get("ip", "")
            if ip:
                self.log.emit(
                    f"[{step}/{total}] VIF-{index} DHCP success: {ip}",
                    "INFO",
                )
                self.vif_result.emit(index, "online", ip)
                return
            self.log.emit(
                f"[{step}/{total}] VIF-{index} DHCP attempt {attempt}/{self.DHCP_RETRIES}...",
                "INFO",
            )
            self.manager.renew_dhcp(net_name)
            self.msleep(self.DHCP_RETRY_INTERVAL_S * 1000)

        # Final check
        statuses = self.manager.get_interface_statuses()
        info = statuses.get(net_name, {})
        ip = info.get("ip", "")
        if ip:
            self.log.emit(
                f"[{step}/{total}] VIF-{index} DHCP success (delayed): {ip}",
                "INFO",
            )
            self.vif_result.emit(index, "online", ip)
        else:
            self.log.emit(
                f"[{step}/{total}] VIF-{index} DHCP failed after {self.DHCP_RETRIES} attempts",
                "WARN",
            )
            self.vif_result.emit(index, "offline", "")


class DeleteVifWorker(QThread):
    """Delete a VIF by index."""

    completed = Signal()
    error = Signal(str)

    def __init__(self, manager: WirelessManager, index: int, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.index = index

    def run(self):
        try:
            self.manager.delete_vif(self.index)
            self.completed.emit()
        except Exception as e:
            self.error.emit(f"Delete VIF failed: {e}")


class StatusPollWorker(QThread):
    """Poll VIF statuses periodically."""

    statuses = Signal(list)  # list[VifStatus]
    error = Signal(str)

    def __init__(self, manager: WirelessManager, vif_indices: list[int], parent=None):
        super().__init__(parent)
        self.manager = manager
        self.vif_indices = vif_indices
        self._running = True
        self.interval_s: float = 10
        self._wake_event = threading.Event()

    def set_interval(self, seconds: float) -> None:
        """Set the polling interval; applies from the next loop iteration."""
        self.interval_s = max(1.0, float(seconds))

    def wake(self) -> None:
        """Trigger an immediate poll instead of waiting out the interval."""
        self._wake_event.set()

    def run(self):
        while self._running:
            self._wake_event.clear()
            statuses = []
            for idx in self.vif_indices:
                try:
                    s = self.manager.get_vif_status(idx)
                    if s:
                        statuses.append(s)
                except Exception:
                    pass
            self.statuses.emit(statuses)
            self._wake_event.wait(self.interval_s)

    def stop(self):
        self._running = False


class SimulationWorker(QThread):
    """Run traffic simulation on BPi VIFs via SSH command loops."""

    log = Signal(str, str)  # message, level
    status_update = Signal(list)  # list[SimulationStatus]
    completed = Signal()
    report_ready = Signal(dict)  # report data dict for markdown generation

    def __init__(
        self,
        traffic_gen: TrafficGenerator,
        config: SimulationConfig,
        vif_list: list[dict],
        parent=None,
    ):
        super().__init__(parent)
        self.traffic_gen = traffic_gen
        self.config = config
        self.vif_list = vif_list  # [{"index", "iface", "ip", "gateway"}]
        self._running = True

    def cancel(self) -> None:
        self._running = False

    def run(self) -> None:
        import time
        from datetime import datetime
        from itertools import cycle

        from bpi_vif_manager.simulation.config import SimulationStatus
        from bpi_vif_manager.simulation.metrics import (
            collect_channel_survey,
            collect_curl_timing,
            collect_ping_stats,
            collect_wifi_station,
        )
        from bpi_vif_manager.simulation.traffic_gen import (
            DNS_DOMAINS,
            DOWNLOAD_URLS,
            PING_TARGETS,
            WEB_URLS,
        )

        host = self.traffic_gen._host
        username = self.traffic_gen._username
        started_at = datetime.now()

        # Collect pre-simulation WiFi/PHY snapshots
        wifi_before: dict = {}
        survey_before: dict = {}
        for vif in self.vif_list:
            idx = vif["index"]
            wifi_before[idx] = collect_wifi_station(host, username, vif["iface"])
            survey_before[idx] = collect_channel_survey(host, username, vif["iface"])

        # Setup policy routing for all VIFs
        for vif in self.vif_list:
            table_id = 200 + vif["index"]
            self.traffic_gen.setup_policy_routing(vif["ip"], vif["gateway"], vif["iface"], table_id)

        # Build status objects
        statuses: list[SimulationStatus] = []
        for vif in self.vif_list:
            s = SimulationStatus(
                vif_index=vif["index"],
                iface=vif["iface"],
                ip=vif["ip"],
            )
            active = []
            if self.config.enable_web:
                active.append("Web")
            if self.config.enable_download:
                active.append("DL")
            if self.config.enable_dns:
                active.append("DNS")
            if self.config.enable_ping:
                active.append("Ping")
            s.active_types = active
            statuses.append(s)

        web_cycle = cycle(WEB_URLS)
        dl_cycle = cycle(DOWNLOAD_URLS)
        dns_cycle = cycle(DNS_DOMAINS)
        ping_cycle = cycle(PING_TARGETS)

        start_time = time.time()
        duration_sec = self.config.duration_minutes * 60
        last_web: dict[int, float] = {}
        last_dl: dict[int, float] = {}
        last_dns: dict[int, float] = {}
        last_ping: dict[int, float] = {}
        prev_rx: dict[int, int] = {}
        prev_tx: dict[int, int] = {}
        prev_time: dict[int, float] = {}

        while self._running and (time.time() - start_time) < duration_sec:
            now = time.time()
            for s in statuses:
                idx = s.vif_index

                # Web browsing (with curl timing)
                if self.config.enable_web:
                    last = last_web.get(idx, 0)
                    if now - last >= self.config.web_interval_sec:
                        url = next(web_cycle)
                        timing = collect_curl_timing(host, username, s.iface, url)
                        ok = timing.http_code == 200
                        s.web_result.attempts += 1
                        if ok:
                            s.web_result.successes += 1
                        else:
                            s.web_result.failures += 1
                        s.web_timings.append(timing)
                        last_web[idx] = now

                # File download (with curl timing)
                if self.config.enable_download:
                    last = last_dl.get(idx, 0)
                    if now - last >= self.config.download_interval_sec:
                        url = next(dl_cycle)
                        timing = collect_curl_timing(host, username, s.iface, url)
                        ok = timing.http_code in (200, 206)
                        s.download_result.attempts += 1
                        if ok:
                            s.download_result.successes += 1
                        else:
                            s.download_result.failures += 1
                        s.download_timings.append(timing)
                        last_dl[idx] = now

                # DNS
                if self.config.enable_dns:
                    last = last_dns.get(idx, 0)
                    if now - last >= self.config.dns_interval_sec:
                        domain = next(dns_cycle)
                        ok = self.traffic_gen.exec_dns(domain, self.config.dns_server)
                        s.dns_result.attempts += 1
                        if ok:
                            s.dns_result.successes += 1
                        else:
                            s.dns_result.failures += 1
                        last_dns[idx] = now

                # Ping (with batch stats for jitter/loss)
                if self.config.enable_ping:
                    last = last_ping.get(idx, 0)
                    if now - last >= self.config.ping_interval_sec:
                        target = next(ping_cycle)
                        stats = collect_ping_stats(host, username, s.ip, target, count=5)
                        s.ping_stats = stats
                        s.ping_result.attempts += stats.packets_sent
                        s.ping_result.successes += stats.packets_recv
                        s.ping_result.failures += stats.packets_sent - stats.packets_recv
                        last_ping[idx] = now

                # Traffic stats
                traffic = self.traffic_gen.get_traffic_stats(s.iface)
                s.rx_bytes = traffic.get("rx_bytes", 0)
                s.tx_bytes = traffic.get("tx_bytes", 0)
                if idx in prev_rx:
                    dt = now - prev_time.get(idx, now)
                    if dt > 0:
                        s.rx_rate = (s.rx_bytes - prev_rx[idx]) / dt
                        s.tx_rate = (s.tx_bytes - prev_tx[idx]) / dt
                prev_rx[idx] = s.rx_bytes
                prev_tx[idx] = s.tx_bytes
                prev_time[idx] = now

                # Emit update after each VIF for real-time progress
                self.status_update.emit(statuses)

            self.msleep(1000)

        # Collect post-simulation WiFi/PHY snapshots
        wifi_after: dict = {}
        survey_after: dict = {}
        for vif in self.vif_list:
            idx = vif["index"]
            wifi_after[idx] = collect_wifi_station(host, username, vif["iface"])
            survey_after[idx] = collect_channel_survey(host, username, vif["iface"])

        finished_at = datetime.now()

        # Cleanup
        self.traffic_gen.stop_all_traffic()
        for vif in self.vif_list:
            table_id = 200 + vif["index"]
            self.traffic_gen.cleanup_policy_routing(vif["ip"], table_id)

        # Emit report data
        self.report_ready.emit(
            {
                "config": self.config,
                "statuses": statuses,
                "wifi_before": wifi_before,
                "wifi_after": wifi_after,
                "survey_before": survey_before,
                "survey_after": survey_after,
                "started_at": started_at,
                "finished_at": finished_at,
            }
        )

        self.completed.emit()


class CaptureWorker(QThread):
    """Run packet capture, streaming pcap data to a local file."""

    log = Signal(str, str)  # message, level
    stats_update = Signal(str, str, int, int)  # iface, state, packets, bytes
    capture_started = Signal(str)  # iface name (emitted when tcpdump starts)
    completed = Signal(str)  # iface name (emitted when capture stops)

    def __init__(
        self,
        capture_mgr: CaptureManager,
        iface: str,
        phy: str,
        channel: int,
        bandwidth: str,
        local_path: str,
        parent=None,
    ):
        super().__init__(parent)
        self.capture_mgr = capture_mgr
        self.iface = iface
        self.phy = phy
        self.channel = channel
        self.bandwidth = bandwidth
        self.local_path = local_path
        self._cancelled = False
        self._proc = None

    def cancel(self) -> None:
        self._cancelled = True
        if self._proc:
            self.capture_mgr.stop_capture(self._proc)

    def run(self) -> None:
        # 1. Create monitor interface
        if not self.capture_mgr.create_monitor(self.phy, self.iface):
            self.log.emit(f"Failed to create monitor {self.iface}", "ERROR")
            self.completed.emit(self.iface)
            return

        # 2. Set channel (may briefly restart AP on this radio)
        self.capture_mgr.set_channel(self.iface, self.channel, self.bandwidth)
        self.log.emit(f"Capture started: {self.iface} ch{self.channel} {self.bandwidth}", "INFO")
        self.stats_update.emit(self.iface, "capturing", 0, 0)

        # 3. Start capture
        self._proc = self.capture_mgr.start_capture(self.iface)
        if self._proc is None or self._proc.stdout is None:
            self.log.emit("Failed to start tcpdump", "ERROR")
            self.capture_mgr.delete_monitor(self.iface)
            self.completed.emit(self.iface)
            return

        self.capture_started.emit(self.iface)

        # 4. Stream to local file
        packets = 0
        total_bytes = 0
        try:
            with open(self.local_path, "wb") as f:
                while not self._cancelled:
                    chunk = self._proc.stdout.read(4096)
                    if not chunk:
                        break
                    f.write(chunk)
                    total_bytes += len(chunk)
                    # Rough packet estimate (avg ~200 bytes per 802.11 frame)
                    packets = max(packets, total_bytes // 200)
                    self.stats_update.emit(self.iface, "capturing", packets, total_bytes)
        except OSError as e:
            self.log.emit(f"File write error: {e}", "ERROR")

        # 5. Cleanup
        self.capture_mgr.stop_capture(self._proc)
        self.capture_mgr.delete_monitor(self.iface)
        self.log.emit(f"Capture stopped: {self.iface}. {packets} packets.", "INFO")
        self.stats_update.emit(self.iface, "stopped", packets, total_bytes)
        self.completed.emit(self.iface)


class ChangeLanIpWorker(QThread):
    """Write a new LAN IP to UCI, reload the network, reconnect at the new address."""

    log = Signal(str, str)  # message, level ("INFO"/"WARN"/"ERROR")
    success = Signal(object, list)  # WirelessManager, list[RadioInfo] (same as ConnectWorker)
    error = Signal(str, str)  # stage: "write" | "reconnect", detail: reason

    def __init__(
        self,
        manager: WirelessManager,
        host: str,
        username: str,
        password: str,
        new_ip: str,
        parent=None,
    ):
        super().__init__(parent)
        self.manager = manager
        self.host = host
        self.username = username
        self.password = password
        self.new_ip = new_ip
        self._cancelled = False

    def cancel(self) -> None:
        """Ask the worker to stop at the next opportunity (probe loop)."""
        self._cancelled = True

    def run(self) -> None:
        if self._cancelled:
            return
        # 1. Write UCI config (connection still alive; failures are "write" stage)
        self.log.emit(f"Changing LAN IP to {self.new_ip} (writing UCI)...", "INFO")
        try:
            self.manager.set_lan_ip(self.new_ip)
        except Exception as e:
            self.error.emit("write", str(e))
            return

        # 2. Apply: reload the network, then restart dnsmasq so its DHCP
        # bindings follow the new LAN address (without this, the PC gets an
        # APIPA address and cannot reach the device). Detached with nohup:
        # `network reload` drops this SSH session (SIGHUP would kill a chained
        # command), and ssh must return immediately so probing can start.
        self.log.emit("Reloading network...", "INFO")
        apply_cmd = (
            "nohup sh -c '/etc/init.d/network reload; sleep 2; "
            "/etc/init.d/dnsmasq restart' >/dev/null 2>&1 &"
        )
        try:
            ssh_exec(self.host, self.username, apply_cmd, timeout=20)
        except Exception as e:
            self.log.emit(
                f"Network reload connection closed ({e}); proceeding to reconnect...",
                "WARN",
            )

        # 3. Probe the new address until login succeeds (or timeout)
        self.log.emit(f"Waiting for device at {self.new_ip}...", "INFO")
        try:
            client = probe_login(
                self.new_ip,
                self.username,
                self.password,
                should_abort=lambda: self._cancelled,
            )
        except LanIpError as e:
            if self._cancelled:
                return
            self.error.emit("reconnect", str(e))
            return

        # 4. Build manager + radios for the caller (same as ConnectWorker.success)
        try:
            wm = WirelessManager(client, self.username)
            radios = wm.get_radios()
        except Exception as e:
            self.error.emit("reconnect", str(e))
            return

        self.success.emit(wm, radios)


class InstallPackagesWorker(QThread):
    """Upload local .apk files to /tmp and install them on the BPi."""

    log = Signal(str, str)  # message, level ("INFO"/"WARN"/"ERROR")
    completed = Signal(bool)  # success

    def __init__(self, host: str, username: str, apk_dir: str, parent=None):
        super().__init__(parent)
        self.host = host
        self.username = username
        self.apk_dir = apk_dir

    def run(self) -> None:
        apks = sorted(Path(self.apk_dir).glob("*.apk"))
        if not apks:
            self.log.emit(f"No .apk files found in {self.apk_dir}", "ERROR")
            self.completed.emit(False)
            return

        # 1. Upload each package to /tmp (plain ssh channel; no sftp-server)
        for apk in apks:
            self.log.emit(f"Uploading {apk.name}...", "INFO")
            try:
                result = upload_file(self.host, self.username, str(apk), f"/tmp/{apk.name}")
            except Exception as e:
                self.log.emit(f"Upload failed: {e}", "ERROR")
                self.completed.emit(False)
                return
            if result.returncode != 0:
                self.log.emit(f"Upload failed: {result.stderr.strip()}", "ERROR")
                self.completed.emit(False)
                return

        # 2. Install offline from the uploaded files (same as firmware/setup.sh)
        names = " ".join(shlex.quote(f"/tmp/{apk.name}") for apk in apks)
        self.log.emit("Installing packages on BPi...", "INFO")
        try:
            result = ssh_exec(
                self.host,
                self.username,
                f"apk add --no-network --allow-untrusted {names}",
            )
        except Exception as e:
            self.log.emit(f"Install failed: {e}", "ERROR")
            self.completed.emit(False)
            return
        if result.returncode != 0:
            self.log.emit(f"Install failed: {result.stderr.strip()}", "ERROR")
            self.completed.emit(False)
            return

        self.log.emit("Packages installed.", "INFO")
        self.completed.emit(True)


class CreateWiredClientsWorker(QThread):
    """Create virtual wired clients one by one, waiting for each DHCP lease."""

    log = Signal(str, str)  # message, level ("INFO"/"WARN"/"ERROR")
    completed = Signal(int, int)  # ok, total

    def __init__(
        self,
        manager: WiredManager,
        count: int,
        vlan_id: int | None,
        parent=None,
        dhcp_timeout_s: float = 30,
        dhcp_poll_s: float = 2,
    ):
        super().__init__(parent)
        self.manager = manager
        self.count = count
        self.vlan_id = vlan_id
        self.dhcp_timeout_s = dhcp_timeout_s
        self.dhcp_poll_s = dhcp_poll_s

    def run(self) -> None:
        try:
            self.manager.ensure_wan_suppressed()
            existing = self.manager.discover_existing()
        except Exception as e:
            self.log.emit(f"Wired client setup failed: {e}", "ERROR")
            self.completed.emit(0, self.count)
            return
        start = max(existing) + 1 if existing else 0
        ok = 0
        for i in range(self.count):
            index = start + i
            # Random locally-administered unicast MAC: "02:" + 5 random bytes.
            mac = "02:" + ":".join(f"{random.randint(0, 255):02x}" for _ in range(5))
            try:
                self.manager.create_client(index, self.vlan_id, mac)
                self.manager.apply()
            except Exception as e:
                self.log.emit(f"[{i + 1}/{self.count}] VIF-{index} creation failed: {e}", "ERROR")
                continue
            ip = self._wait_for_ip(index)
            if ip:
                self.log.emit(f"[{i + 1}/{self.count}] VIF-{index} online: {mac} -> {ip}", "INFO")
                ok += 1
            else:
                self.log.emit(
                    f"[{i + 1}/{self.count}] VIF-{index} offline: {mac} "
                    f"(no IP after {self.dhcp_timeout_s:g}s)",
                    "INFO",
                )
        self.completed.emit(ok, self.count)

    def _wait_for_ip(self, index: int) -> str:
        """Poll get_client_statuses for this client's IP; "" on timeout."""
        elapsed = 0.0
        while elapsed < self.dhcp_timeout_s:
            try:
                statuses = self.manager.get_client_statuses()
            except Exception:
                statuses = []  # transient read failure: no update this cycle
            for s in statuses:
                if s.index == index and s.ip_address:
                    return s.ip_address
            time.sleep(self.dhcp_poll_s)
            elapsed += self.dhcp_poll_s
        return ""


class DeleteWiredClientsWorker(QThread):
    """Delete virtual wired clients by index, then apply once."""

    log = Signal(str, str)  # message, level ("INFO"/"WARN"/"ERROR")
    completed = Signal()

    def __init__(self, manager: WiredManager, indices: list[int], parent=None):
        super().__init__(parent)
        self.manager = manager
        self.indices = indices

    def run(self) -> None:
        for idx in self.indices:
            try:
                self.manager.delete_client(idx)
            except Exception as e:
                self.log.emit(f"Delete wired client {idx} failed: {e}", "ERROR")
        try:
            self.manager.apply()
        except Exception as e:
            self.log.emit(f"Apply after deletes failed: {e}", "ERROR")
        self.completed.emit()


class WiredPollWorker(QThread):
    """Poll virtual wired client statuses periodically."""

    statuses = Signal(list)  # list[WiredClientStatus]

    def __init__(self, manager: WiredManager, parent=None):
        super().__init__(parent)
        self.manager = manager
        self._running = True
        self.interval_s: float = 10
        self._wake_event = threading.Event()

    def set_interval(self, seconds: float) -> None:
        """Set the polling interval; applies from the next loop iteration."""
        self.interval_s = max(1.0, float(seconds))

    def wake(self) -> None:
        """Trigger an immediate poll instead of waiting out the interval."""
        self._wake_event.set()

    def run(self) -> None:
        while self._running:
            self._wake_event.clear()
            try:
                statuses = self.manager.get_client_statuses()
            except Exception:
                statuses = None  # transient read failure: no update this cycle
            if statuses is not None:
                self.statuses.emit(statuses)
            self._wake_event.wait(self.interval_s)

    def stop(self) -> None:
        self._running = False
