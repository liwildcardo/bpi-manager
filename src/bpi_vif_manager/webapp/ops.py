"""Device operation sequences — plain-thread worker implementations.

Timing/retry rhythms: association wait 30 s (500 ms polls), DHCP 3 retries
x 5 s, wired DHCP wait 30 s (2 s polls), LAN-IP probe loop, capture streaming.

Every function takes a ``log(level, key, **params)`` callback; the session
translates ``key``/``params`` with the active language at emit time.
"""

from __future__ import annotations

import random
import re
import shlex
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

from bpi_vif_manager.capture.capture_manager import CaptureManager
from bpi_vif_manager.lan_ip import LanIpError, probe_login
from bpi_vif_manager.models import ApInfo, RadioInfo, VifConfig
from bpi_vif_manager.ssh_utils import ssh_exec, upload_file
from bpi_vif_manager.webapp.report_model import ClientIdentity
from bpi_vif_manager.wired_manager import WiredManager
from bpi_vif_manager.wireless_manager import WirelessManager

LogFn = Callable[..., None]  # log(level, key, **params)
CancelFn = Callable[[], bool]

# `ERROR: unable to select packages:` blocks list each unsatisfiable name as
#   <name> (no such package):
_APK_MISSING_RE = re.compile(r"^\s*(\S+) \(no such package\):", re.MULTILINE)

# Rhythms from gui/workers.py (CreateVifWorker / ReconnectVifsWorker)
ASSOC_TIMEOUT_S = 30
ASSOC_POLL_S = 0.5
DHCP_RETRIES = 3
DHCP_RETRY_INTERVAL_S = 5
# CreateWiredClientsWorker defaults
WIRED_DHCP_TIMEOUT_S = 30
WIRED_DHCP_POLL_S = 2


class LanIpStageError(Exception):
    """LAN IP change failure with its stage tag."""

    def __init__(self, stage: str, detail: str) -> None:
        super().__init__(detail)
        self.stage = stage  # "write" | "reconnect"
        self.detail = detail


def random_mac() -> str:
    """Random locally-administered unicast MAC: '02:' + 5 random bytes."""
    return "02:" + ":".join(f"{random.randint(0, 255):02x}" for _ in range(5))


def run_scan(manager: WirelessManager, radio_name: str) -> list[ApInfo]:
    return manager.scan(radio_name)


def run_create_vifs(
    manager: WirelessManager,
    configs: list[VifConfig],
    log: LogFn,
    on_result: Callable[[int, str, str], None],
    cancelled: CancelFn = lambda: False,
    on_created: Callable[[ClientIdentity], None] | None = None,
) -> list[int]:
    """Create clients serially and return the indices successfully configured."""
    created: list[int] = []
    total = len(configs)
    for i, cfg in enumerate(configs, 1):
        if cancelled():
            return created
        log(
            "INFO",
            "w_create_step",
            step=i,
            total=total,
            index=cfg.index,
            ssid=cfg.ssid,
            bssid=cfg.bssid,
        )
        try:
            manager.create_vif(cfg)
        except Exception as e:  # noqa: BLE001 - per-VIF failure keeps the batch going
            log("ERROR", "w_create_failed", step=i, total=total, index=cfg.index, error=e)
            continue

        created.append(cfg.index)
        if on_created is not None:
            try:
                on_created(
                    ClientIdentity(
                        cfg.index,
                        cfg.macaddr,
                        radio=cfg.radio_name,
                        ssid=cfg.ssid,
                        bssid=cfg.bssid,
                    )
                )
            except Exception as e:  # noqa: BLE001 - report persistence cannot fail provisioning
                log("WARN", "report_store_failed", error=e)
        log("INFO", "w_created_waiting", step=i, total=total, index=cfg.index)
        _wait_associate_and_dhcp(manager, cfg.index, i, total, log, on_result, cancelled)

    if not cancelled():
        try:
            manager.ensure_policy_routes()
        except Exception as e:  # noqa: BLE001 - provisioning failure must not fail the batch
            log("WARN", "policy_route_failed", error=e)
    return created


def _wait_associate_and_dhcp(
    manager: WirelessManager,
    index: int,
    step: int,
    total: int,
    log: LogFn,
    on_result: Callable[[int, str, str], None],
    cancelled: CancelFn,
) -> None:
    net_name = manager.get_vif_network_name(index)

    # Phase 1: wait for association (500 ms polls, 30 s timeout)
    associated = False
    elapsed_s = 0.0
    while elapsed_s < ASSOC_TIMEOUT_S:
        if cancelled():
            return
        # RF association is the gate: iface `up` only flips at IFS_UP, which
        # for dhcp requires the lease — waiting on it alone burned the whole
        # window and reported 'association timeout' for a link that had
        # associated in seconds (AP showed the client, tool said disconnect).
        # `up` stays as a fallback for devices where assoclist is unavailable.
        associated = manager.get_associated_states([index]).get(index, False)
        if not associated:
            statuses = manager.get_interface_statuses()
            info = statuses.get(net_name, {})
            associated = info.get("up", False)
        if associated:
            log(
                "INFO",
                "w_assoc_done",
                step=step,
                total=total,
                index=index,
                seconds=f"{elapsed_s:.1f}",
            )
            break
        time.sleep(ASSOC_POLL_S)
        elapsed_s += ASSOC_POLL_S

    if not associated:
        log(
            "WARN",
            "w_assoc_timeout",
            step=step,
            total=total,
            index=index,
            timeout=ASSOC_TIMEOUT_S,
        )
        on_result(index, "disconnect", "")
        return

    # Phase 2: DHCP
    log("INFO", "w_dhcp_start", step=step, total=total, index=index)
    for attempt in range(1, DHCP_RETRIES + 1):
        if cancelled():
            return
        statuses = manager.get_interface_statuses()
        info = statuses.get(net_name, {})
        ip = info.get("ip", "")
        if ip:
            log("INFO", "w_dhcp_ok", step=step, total=total, index=index, ip=ip)
            on_result(index, "online", ip)
            return
        log(
            "INFO",
            "w_dhcp_attempt",
            step=step,
            total=total,
            index=index,
            attempt=attempt,
            retries=DHCP_RETRIES,
        )
        manager.renew_dhcp(net_name)
        time.sleep(DHCP_RETRY_INTERVAL_S)

    # Final check
    statuses = manager.get_interface_statuses()
    info = statuses.get(net_name, {})
    ip = info.get("ip", "")
    if ip:
        log("INFO", "w_dhcp_ok_delayed", step=step, total=total, index=index, ip=ip)
        on_result(index, "online", ip)
    else:
        log(
            "WARN",
            "w_dhcp_failed",
            step=step,
            total=total,
            index=index,
            retries=DHCP_RETRIES,
        )
        on_result(index, "offline", "")


def run_delete_vifs(manager: WirelessManager, indices: list[int], log: LogFn) -> bool:
    """Port of DeleteVifsWorker: one batch commit + one wireless restart."""
    try:
        manager.delete_vifs(indices)
        return True
    except Exception as e:  # noqa: BLE001
        log("ERROR", "delete_vifs_error", indices=", ".join(str(i) for i in indices), error=e)
        return False


def run_reconnect_vifs(
    manager: WirelessManager,
    indices: list[int],
    log: LogFn,
    cancelled: CancelFn = lambda: False,
) -> None:
    """Port of ReconnectVifsWorker.run."""

    def is_associated(idx: int) -> bool:
        try:
            return bool(manager.get_associated_states([idx]).get(idx, False))
        except Exception:  # noqa: BLE001
            return False

    def current_ip(net_name: str) -> str:
        try:
            info = manager.get_interface_statuses().get(net_name, {})
        except Exception:  # noqa: BLE001
            return ""
        return info.get("ip", "") if isinstance(info, dict) else ""

    for idx in indices:
        if cancelled():
            return
        net_name = manager.get_vif_network_name(idx)
        associated = is_associated(idx)
        ip = current_ip(net_name)
        if associated and ip:
            log("INFO", "w_rc_skip_online", index=idx, ip=ip)
            continue
        if associated:
            log("INFO", "w_rc_redo_dhcp", index=idx)
        else:
            log("INFO", "w_rc_reassoc", index=idx)
            manager.restart_interface(net_name)
            # Poll for re-association (0.5 s x 30 s)
            elapsed = 0.0
            reassociated = False
            while elapsed < ASSOC_TIMEOUT_S:
                if cancelled():
                    return
                if is_associated(idx):
                    reassociated = True
                    break
                time.sleep(ASSOC_POLL_S)
                elapsed += ASSOC_POLL_S
            if not reassociated:
                log("WARN", "w_rc_timeout", index=idx)
                continue
        # Redo DHCP (3 retries x 5 s)
        for attempt in range(1, DHCP_RETRIES + 1):
            if cancelled():
                return
            ip = current_ip(net_name)
            if ip:
                log("INFO", "w_rc_dhcp_ok", index=idx, ip=ip)
                break
            log("INFO", "w_rc_dhcp_attempt", index=idx, attempt=attempt, retries=DHCP_RETRIES)
            manager.renew_dhcp(net_name)
            time.sleep(DHCP_RETRY_INTERVAL_S)
        else:
            ip = current_ip(net_name)
            if ip:
                log("INFO", "w_rc_dhcp_ok_delayed", index=idx, ip=ip)
            else:
                log("WARN", "w_rc_dhcp_failed", index=idx, retries=DHCP_RETRIES)

    try:
        manager.ensure_policy_routes()
    except Exception as e:  # noqa: BLE001 - provisioning failure must not fail the flow
        log("WARN", "policy_route_failed", error=e)


def run_create_wired(
    manager: WiredManager,
    count: int,
    vlan_id: int | None,
    log: LogFn,
    on_created: Callable[[ClientIdentity], None] | None = None,
) -> tuple[int, int]:
    """Port of CreateWiredClientsWorker.run. Returns (ok, total)."""
    try:
        manager.ensure_wan_suppressed()
        existing = manager.discover_existing()
    except Exception as e:  # noqa: BLE001
        log("ERROR", "wired_setup_failed", error=e)
        return 0, count
    start = max(existing) + 1 if existing else 0
    ok = 0
    for i in range(count):
        index = start + i
        mac = random_mac()
        try:
            manager.create_client(index, vlan_id, mac)
            manager.apply()
        except Exception as e:  # noqa: BLE001
            log(
                "ERROR",
                "wired_step_failed",
                step=i + 1,
                total=count,
                index=index,
                error=e,
            )
            continue
        if on_created is not None:
            try:
                on_created(ClientIdentity(index, mac, vlan_id=vlan_id))
            except Exception as e:  # noqa: BLE001 - report persistence cannot fail provisioning
                log("WARN", "report_store_failed", error=e)
        ip = _wait_wired_ip(manager, index)
        if ip:
            log(
                "INFO",
                "wired_step_ok",
                step=i + 1,
                total=count,
                index=index,
                mac=mac,
                ip=ip,
            )
            ok += 1
        else:
            log(
                "INFO",
                "wired_step_offline",
                step=i + 1,
                total=count,
                index=index,
                mac=mac,
                timeout=f"{WIRED_DHCP_TIMEOUT_S:g}",
            )
    try:
        manager.ensure_policy_routes()
    except Exception as e:  # noqa: BLE001 - provisioning failure must not fail the batch
        log("WARN", "policy_route_failed", error=e)
    return ok, count


def _wait_wired_ip(manager: WiredManager, index: int) -> str:
    """Poll get_client_statuses for this client's IP; "" on timeout."""
    elapsed = 0.0
    while elapsed < WIRED_DHCP_TIMEOUT_S:
        try:
            statuses = manager.get_client_statuses()
        except Exception:  # noqa: BLE001
            statuses = []  # transient read failure: no update this cycle
        for s in statuses:
            if s.index == index and s.ip_address:
                return s.ip_address
        time.sleep(WIRED_DHCP_POLL_S)
        elapsed += WIRED_DHCP_POLL_S
    return ""


def run_delete_wired(manager: WiredManager, indices: list[int], log: LogFn) -> bool:
    """Port of DeleteWiredClientsWorker: delete each, then apply once."""
    deleted_all = True
    for idx in indices:
        try:
            manager.delete_client(idx)
        except Exception as e:  # noqa: BLE001
            deleted_all = False
            log("ERROR", "wired_delete_failed", index=idx, error=e)
    try:
        manager.apply()
    except Exception as e:  # noqa: BLE001
        deleted_all = False
        log("ERROR", "wired_apply_failed", error=e)
    return deleted_all


def run_lan_ip_change(
    manager: WirelessManager,
    host: str,
    username: str,
    password: str,
    new_ip: str,
    log: LogFn,
    cancelled: CancelFn = lambda: False,
) -> tuple[WirelessManager, list[RadioInfo]]:
    """Port of ChangeLanIpWorker.run.

    Returns the rebuilt (manager, radios) for the caller's connect flow.
    Raises LanIpStageError("write"|"reconnect", detail).
    """
    if cancelled():
        raise LanIpStageError("reconnect", "cancelled")
    # 1. Write UCI config (connection still alive)
    log("INFO", "lan_changing", ip=new_ip)
    try:
        manager.set_lan_ip(new_ip)
    except Exception as e:  # noqa: BLE001
        raise LanIpStageError("write", str(e)) from e

    # 2. Apply: reload network + restart dnsmasq (detached; the reload drops
    # the SSH session, so a chained command would die with it).
    log("INFO", "lan_reloading")
    apply_cmd = (
        "nohup sh -c '/etc/init.d/network reload; sleep 2; "
        "/etc/init.d/dnsmasq restart' >/dev/null 2>&1 &"
    )
    try:
        ssh_exec(host, username, apply_cmd, timeout=20)
    except Exception as e:  # noqa: BLE001
        log("WARN", "lan_reload_closed", error=e)

    # 3. Probe the new address until login succeeds (or timeout)
    log("INFO", "lan_waiting_device", ip=new_ip)
    try:
        client = probe_login(new_ip, username, password, should_abort=cancelled)
    except LanIpError as e:
        if cancelled():
            raise LanIpStageError("reconnect", "cancelled") from e
        raise LanIpStageError("reconnect", str(e)) from e

    # 4. Build manager + radios (same as ConnectWorker.success)
    try:
        wm = WirelessManager(client, username)
        radios = wm.get_radios()
    except Exception as e:  # noqa: BLE001
        raise LanIpStageError("reconnect", str(e)) from e
    return wm, radios


def apk_error_summary(stderr: str) -> tuple[list[str], str]:
    """Parse ``apk add`` stderr: missing package names + a readable detail.

    apk prints a wall of ``WARNING: opening from cache ...`` lines (offline
    installs with a cold cache) *before* the real failure, so the actionable
    ``unable to select packages`` block is buried at the end. Return the
    missing dependency names and a warning-free detail for the log/toast.
    """
    missing = _APK_MISSING_RE.findall(stderr)
    lines = [line for line in stderr.splitlines() if line and not line.startswith("WARNING:")]
    for index, line in enumerate(lines):
        if line.startswith("ERROR: unable to select packages"):
            lines = lines[index:]
            break
    return missing, "\n".join(lines).strip() or "apk add failed"


def run_install_packages(host: str, username: str, apk_paths: list[Path], log: LogFn) -> bool:
    """Port of InstallPackagesWorker for uploaded .apk files."""
    if not apk_paths:
        log("ERROR", "pkg_no_apks", path="")
        return False

    # 1. Upload each package to /tmp (plain ssh channel; no sftp-server)
    for apk in apk_paths:
        log("INFO", "uploading_file", name=apk.name)
        try:
            result = upload_file(host, username, str(apk), f"/tmp/{apk.name}")
        except Exception as e:  # noqa: BLE001
            log("ERROR", "upload_failed", error=e)
            return False
        if result.returncode != 0:
            log("ERROR", "upload_failed", error=result.stderr.strip())
            return False

    # 2. Install offline from the uploaded files (same as firmware/setup.sh)
    names = " ".join(shlex.quote(f"/tmp/{apk.name}") for apk in apk_paths)
    log("INFO", "installing_pkgs")
    try:
        result = ssh_exec(
            host,
            username,
            f"apk add --no-network --allow-untrusted {names}",
        )
    except Exception as e:  # noqa: BLE001
        log("ERROR", "install_failed", error=e)
        return False
    if result.returncode != 0:
        missing, detail = apk_error_summary(result.stderr)
        if missing:
            # The usual cause: the uploaded set is an incomplete dependency
            # closure (order never matters — one `apk add` transaction sorts).
            log("ERROR", "pkg_missing_deps", packages=", ".join(missing))
        log("ERROR", "install_failed", error=detail)
        return False
    return True


class CaptureRun(threading.Thread):
    """Port of CaptureWorker: monitor iface -> tcpdump -> local pcap stream."""

    def __init__(
        self,
        capture_mgr: CaptureManager,
        iface: str,
        phy: str,
        channel: int,
        bandwidth: str,
        local_path: str,
        log: LogFn,
        on_stats: Callable[[str, str, int, int], None],
        on_done: Callable[[str], None],
    ) -> None:
        super().__init__(daemon=True)
        self.capture_mgr = capture_mgr
        self.iface = iface
        self.phy = phy
        self.channel = channel
        self.bandwidth = bandwidth
        self.follow_radio = False
        self.local_path = local_path
        self._log = log
        self._on_stats = on_stats
        self._on_done = on_done
        self._cancelled = threading.Event()
        self._proc: subprocess.Popen | None = None

    def cancel(self) -> None:
        self._cancelled.set()
        if self._proc:
            self.capture_mgr.stop_capture(self._proc)

    def run(self) -> None:
        monitor_created = False
        report_stopped = False
        packets = 0
        total_bytes = 0
        try:
            if self._cancelled.is_set():
                return
            if not self.capture_mgr.create_monitor(self.phy, self.iface):
                self._log("ERROR", "cap_create_monitor_failed", iface=self.iface)
                return
            monitor_created = True
            if self._cancelled.is_set():
                return
            try:
                if self.follow_radio:
                    self.channel, self.bandwidth = self.capture_mgr.get_active_channel(self.phy)
                    channel_ok = True
                else:
                    channel_ok = self.capture_mgr.set_channel(
                        self.iface, self.channel, self.bandwidth
                    )
            except Exception as error:  # noqa: BLE001 - convert startup failures to cleanup
                self._log("ERROR", "cap_set_channel_failed", iface=self.iface, error=error)
                return
            if not channel_ok:
                self._log(
                    "ERROR",
                    "cap_set_channel_failed",
                    iface=self.iface,
                    error="channel setup failed",
                )
                return
            if self._cancelled.is_set():
                return
            self._log(
                "INFO",
                "cap_started_msg",
                iface=self.iface,
                channel=self.channel,
                bandwidth=self.bandwidth,
            )
            self._on_stats(self.iface, "capturing", 0, 0)

            self._proc = self.capture_mgr.start_capture(self.iface)
            if self._proc is None or self._proc.stdout is None:
                self._log("ERROR", "cap_tcpdump_failed")
                return
            report_stopped = True
            try:
                with open(self.local_path, "wb") as f:
                    while not self._cancelled.is_set():
                        chunk = self._proc.stdout.read(4096)
                        if not chunk:
                            break
                        f.write(chunk)
                        total_bytes += len(chunk)
                        # Rough packet estimate (avg ~200 bytes per 802.11 frame)
                        packets = max(packets, total_bytes // 200)
                        self._on_stats(self.iface, "capturing", packets, total_bytes)
            except OSError as error:
                self._log("ERROR", "cap_file_error", error=error)
        except Exception as error:  # noqa: BLE001 - a dead run must notify its owner
            self._log("ERROR", "cap_run_failed", iface=self.iface, error=error)
        finally:
            if self._proc is not None:
                try:
                    self.capture_mgr.stop_capture(self._proc)
                except Exception:  # noqa: BLE001 - continue remote interface cleanup
                    pass
            if monitor_created:
                try:
                    self.capture_mgr.delete_monitor(self.iface)
                except Exception:  # noqa: BLE001 - still notify the session owner
                    pass
            if report_stopped:
                try:
                    self._log("INFO", "cap_stopped_msg", iface=self.iface, packets=packets)
                    self._on_stats(self.iface, "stopped", packets, total_bytes)
                except Exception:  # noqa: BLE001 - still notify the session owner
                    pass
            try:
                self._on_done(self.iface)
            except Exception:  # noqa: BLE001 - the run is already being finalized
                pass
