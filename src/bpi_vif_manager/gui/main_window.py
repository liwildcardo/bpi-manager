"""Main application window assembling all panels with tabs."""

from __future__ import annotations

import random
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEventLoop, Qt, QThread
from PySide6.QtWidgets import (
    QMainWindow,
    QMessageBox,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from bpi_vif_manager.capture.capture_manager import CaptureManager
from bpi_vif_manager.gui.capture_panel import CapturePanel
from bpi_vif_manager.gui.client_panel import ClientPanel
from bpi_vif_manager.gui.connection_bar import ConnectionBar
from bpi_vif_manager.gui.i18n import LanguageSelector, tr
from bpi_vif_manager.gui.log_panel import LogPanel
from bpi_vif_manager.gui.scan_panel import ScanPanel
from bpi_vif_manager.gui.simulation_panel import SimulationPanel
from bpi_vif_manager.gui.system_panel import SystemPanel
from bpi_vif_manager.gui.wired_panel import WiredPanel
from bpi_vif_manager.gui.workers import (
    CaptureWorker,
    ChangeLanIpWorker,
    ConnectWorker,
    CreateVifWorker,
    CreateWiredClientsWorker,
    DeleteVifWorker,
    DeleteWiredClientsWorker,
    InstallPackagesWorker,
    ScanWorker,
    SimulationWorker,
    StatusPollWorker,
    WiredPollWorker,
)
from bpi_vif_manager.lan_ip import validate_lan_ip
from bpi_vif_manager.models import VifConfig
from bpi_vif_manager.simulation.config import SimulationConfig
from bpi_vif_manager.simulation.traffic_gen import TrafficGenerator
from bpi_vif_manager.wired_manager import WiredManager
from bpi_vif_manager.wireless_manager import WirelessManager


class MainWindow(QMainWindow):
    """Top-level window with tabbed interface."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("BPi VIF Manager")
        self.setMinimumSize(1000, 650)

        self._manager: WirelessManager | None = None
        self._vif_indices: dict[str, list[int]] = {}  # radio_name -> [indices]
        self._poll_worker: StatusPollWorker | None = None
        self._vif_operation_in_progress: bool = False
        self._wired_op_in_progress: bool = False
        self._max_stas: int = 19  # updated on connect from iw list
        self._radios: list = []  # RadioInfo list, stored for band lookup
        self._sim_running: bool = False
        self._lan_ip_worker: ChangeLanIpWorker | None = None
        self._pending_lan_ip: str = ""
        self._install_worker: InstallPackagesWorker | None = None
        self._poll_interval_s: int = 10
        self._wired_manager: WiredManager | None = None
        self._wired_poll_worker: WiredPollWorker | None = None
        self._wired_interval_s: int = 10
        self._wired_create_worker: CreateWiredClientsWorker | None = None
        self._wired_delete_worker: DeleteWiredClientsWorker | None = None

        # Panels
        self._conn_bar = ConnectionBar()
        self._lang_selector = LanguageSelector()
        self._system_panel = SystemPanel()
        self._scan_panel = ScanPanel()
        self._client_panel = ClientPanel()
        self._wired_panel = WiredPanel()
        self._sim_panel = SimulationPanel()
        self._capture_panel = CapturePanel()
        self._log_panel = LogPanel()
        self._capture_workers: dict[str, CaptureWorker] = {}

        # Layout
        central = QWidget()
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)

        # Top: connection bar (with language selector)
        self._conn_bar.layout().addWidget(self._lang_selector)
        main_layout.addWidget(self._conn_bar)

        # Middle: tab widget
        self._tabs = QTabWidget()

        # Tab 1: Scan & Create (left: client list, right: scan)
        tab1 = QWidget()
        tab1_layout = QVBoxLayout(tab1)
        tab1_layout.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._client_panel)
        splitter.addWidget(self._scan_panel)
        splitter.setSizes([350, 600])
        tab1_layout.addWidget(splitter)

        self._tabs.addTab(self._system_panel, tr("tab_system"))
        self._tabs.addTab(tab1, tr("tab_scan_create"))
        self._tabs.addTab(self._wired_panel, tr("tab_wired"))
        self._tabs.addTab(self._sim_panel, tr("tab_simulation"))
        self._tabs.addTab(self._capture_panel, tr("tab_capture"))

        # Store tab widgets for retranslation
        self._tab_system = self._system_panel
        self._tab_scan = tab1
        self._tab_wired = self._wired_panel
        self._tab_sim = self._sim_panel
        self._tab_capture = self._capture_panel
        main_layout.addWidget(self._tabs, stretch=1)

        # Bottom: log panel
        main_layout.addWidget(self._log_panel)

        self.setCentralWidget(central)

        # Connections
        self._conn_bar.connect_clicked.connect(self._on_connect)
        self._conn_bar.disconnect_clicked.connect(self._on_disconnect)
        self._scan_panel.scan_requested.connect(self._on_scan)
        self._scan_panel.vif_create_requested.connect(self._on_create_vif)
        self._client_panel.vif_delete_requested.connect(self._on_delete_vif)
        self._client_panel.vif_delete_all_requested.connect(self._on_delete_all_vifs)
        self._system_panel.refresh_requested.connect(self._refresh_system_info)
        self._system_panel.fan_mode_changed.connect(self._on_fan_mode_changed)
        self._system_panel.lan_ip_apply_requested.connect(self._on_apply_lan_ip)
        self._system_panel.install_requested.connect(self._on_install_packages)
        self._client_panel.interval_changed.connect(self._on_poll_interval_changed)
        self._client_panel.refresh_requested.connect(self._on_refresh_clients)
        self._wired_panel.create_requested.connect(self._on_create_wired)
        self._wired_panel.delete_requested.connect(self._on_delete_wired)
        self._wired_panel.delete_all_requested.connect(self._on_delete_all_wired)
        self._wired_panel.refresh_requested.connect(self._on_refresh_wired)
        self._wired_panel.interval_changed.connect(self._on_wired_interval_changed)
        self._lang_selector.language_changed.connect(self._on_language_changed)
        self._sim_panel.start_requested.connect(self._on_start_simulation)
        self._sim_panel.stop_requested.connect(self._on_stop_simulation)
        self._capture_panel.start_capture_requested.connect(self._on_start_capture)
        self._capture_panel.stop_capture_requested.connect(self._on_stop_capture)

        self._log_panel.log(tr("app_started"))

    # ------------------------------------------------------------------
    # Simulation
    # ------------------------------------------------------------------

    def _on_start_simulation(self, config: SimulationConfig) -> None:
        if self._lan_ip_change_in_progress():
            return
        if not self._manager:
            return
        vif_list: list[dict] = []
        try:
            iface_statuses = self._manager.get_interface_statuses()
        except Exception:
            iface_statuses = {}

        traffic_gen = TrafficGenerator(self._conn_bar.get_host(), self._conn_bar.get_username())

        for radio, indices in self._vif_indices.items():
            for idx in indices:
                try:
                    phy_idx = int(radio.replace("radio", ""))
                    iface = f"phy{phy_idx}-sta{idx}"
                except ValueError:
                    iface = f"sta{idx}"
                net_name = self._manager.get_vif_network_name(idx)
                info = iface_statuses.get(net_name, {})
                ip = info.get("ip", "")
                if not ip:
                    continue
                gateway = traffic_gen.get_gateway(iface)
                if not gateway:
                    parts = ip.split(".")
                    gateway = f"{parts[0]}.{parts[1]}.{parts[2]}.1"
                vif_list.append({"index": idx, "iface": iface, "ip": ip, "gateway": gateway})

        if not vif_list:
            self._log_panel.log(tr("sim_no_vifs"), "WARN")
            return

        self._log_panel.log(tr("sim_starting", count=len(vif_list)))
        self._sim_running = True
        self._sim_panel.set_running(True)

        self._sim_worker = SimulationWorker(traffic_gen, config, vif_list, self)
        self._sim_worker.log.connect(self._log_panel.log)
        self._sim_worker.status_update.connect(self._sim_panel.update_statuses)
        self._sim_worker.report_ready.connect(self._on_report_ready)
        self._sim_worker.completed.connect(self._on_simulation_completed)
        self._sim_worker.start()

    def _on_stop_simulation(self) -> None:
        if hasattr(self, "_sim_worker") and self._sim_worker:
            self._sim_worker.cancel()
            self._log_panel.log(tr("sim_stopping"))

    def _on_report_ready(self, data: dict) -> None:
        from bpi_vif_manager.simulation.report import generate_report

        try:
            md = generate_report(
                config=data["config"],
                statuses=data["statuses"],
                wifi_before=data["wifi_before"],
                wifi_after=data["wifi_after"],
                survey_before=data["survey_before"],
                survey_after=data["survey_after"],
                started_at=data["started_at"],
                finished_at=data["finished_at"],
            )
            ts = data["finished_at"].strftime("%y_%m_%d_%H_%M_%S")
            path = f"/tmp/sim_report_{ts}.md"
            with open(path, "w") as f:
                f.write(md)
            self._log_panel.log(tr("sim_report_saved", path=path))
        except Exception as e:
            self._log_panel.log(f"Report generation failed: {e}", "ERROR")

    def _on_simulation_completed(self) -> None:
        self._sim_running = False
        self._sim_panel.set_running(False)
        self._log_panel.log(tr("sim_completed"))

    # ------------------------------------------------------------------
    # Capture
    # ------------------------------------------------------------------

    def _on_start_capture(self, config: dict) -> None:
        if self._lan_ip_change_in_progress():
            return
        if self._capture_workers:
            self._log_panel.log("Capture already in progress.", "WARN")
            return
        host = self._conn_bar.get_host()
        username = self._conn_bar.get_username()
        capture_mgr = CaptureManager(host, username)
        save_dir = config.get("save_dir", "/tmp")
        ts = datetime.now().strftime("%y_%m_%d_%H_%M_%S")

        if config.get("2g"):
            iface = "mon0"
            path = f"{save_dir}/capture_2g_{ts}.pcap"
            worker = CaptureWorker(
                capture_mgr,
                iface,
                "phy0",
                config["2g_channel"],
                config["2g_bw"],
                path,
                self,
            )
            worker.log.connect(self._log_panel.log)
            worker.stats_update.connect(self._capture_panel.update_stats)
            worker.capture_started.connect(self._on_capture_started)
            worker.completed.connect(self._on_capture_completed)
            self._capture_workers[iface] = worker
            worker.start()

        if config.get("5g"):
            iface = "mon1"
            path = f"{save_dir}/capture_5g_{ts}.pcap"
            worker = CaptureWorker(
                capture_mgr,
                iface,
                "phy1",
                config["5g_channel"],
                config["5g_bw"],
                path,
                self,
            )
            worker.log.connect(self._log_panel.log)
            worker.stats_update.connect(self._capture_panel.update_stats)
            worker.capture_started.connect(self._on_capture_started)
            worker.completed.connect(self._on_capture_completed)
            self._capture_workers[iface] = worker
            worker.start()

    def _on_capture_started(self, iface: str) -> None:
        self._capture_panel.set_capturing(True)

    def _on_stop_capture(self, iface: str) -> None:
        if iface in self._capture_workers:
            self._capture_workers[iface].cancel()

    def _on_capture_completed(self, iface: str) -> None:
        self._capture_workers.pop(iface, None)
        if not self._capture_workers:
            self._capture_panel.set_capturing(False)

    # ------------------------------------------------------------------
    # LAN IP change
    # ------------------------------------------------------------------

    def _on_apply_lan_ip(self, new_ip: str) -> None:
        if not self._manager:
            return
        if (
            self._capture_workers
            or self._sim_running
            or self._vif_operation_in_progress
            or self._wired_op_in_progress
        ):
            self._log_panel.log(tr("lan_ip_busy"), "WARN")
            return
        try:
            statuses = self._manager.get_interface_statuses()
            current = statuses.get("lan", {}).get("ip", "")
            validated = validate_lan_ip(new_ip, current)
        except ValueError as e:
            self._log_panel.log(str(e), "WARN")
            return

        self._pending_lan_ip = validated
        self._stop_polling()
        # The wired poll worker is bound to the soon-to-be-dead address too:
        # stop it so _on_connected's _start_wired_polling can create a fresh
        # one against the new manager instead of being skipped forever.
        self._stop_wired_polling()
        self._system_panel.set_lan_ip_enabled(False)
        self._conn_bar.setEnabled(False)
        self._lan_ip_worker = ChangeLanIpWorker(
            self._manager,
            self._conn_bar.get_host(),
            self._conn_bar.get_username(),
            self._conn_bar.get_password(),
            validated,
            self,
        )
        self._lan_ip_worker.log.connect(self._log_panel.log)
        self._lan_ip_worker.success.connect(self._on_lan_ip_success)
        self._lan_ip_worker.error.connect(self._on_lan_ip_error)
        self._lan_ip_worker.start()

    def _on_lan_ip_success(self, manager, radios) -> None:
        self._lan_ip_worker = None
        self._conn_bar.set_host(self._pending_lan_ip)
        self._log_panel.log(tr("lan_ip_success", ip=self._pending_lan_ip))
        self._system_panel.set_lan_ip_enabled(True)
        # Reuse the normal connect flow: re-enables the bar, restarts polling,
        # refreshes system info (including the new LAN IP display).
        self._on_connected(manager, radios)

    def _on_lan_ip_error(self, stage: str, detail: str) -> None:
        self._lan_ip_worker = None
        self._system_panel.set_lan_ip_enabled(True)
        self._conn_bar.setEnabled(True)
        # Per design: always return to the disconnected state; the user
        # reconnects manually (address may have changed on a reconnect failure).
        self._on_disconnect()
        if stage == "write":
            self._log_panel.log(tr("lan_ip_write_error", error=detail), "ERROR")
        else:
            self._log_panel.log(
                tr("lan_ip_reconnect_error", ip=self._pending_lan_ip, error=detail),
                "ERROR",
            )

    # ------------------------------------------------------------------
    # Package install
    # ------------------------------------------------------------------

    def _on_install_packages(self, dir_path: str) -> None:
        if not self._manager:
            return
        if self._lan_ip_worker:
            self._log_panel.log(tr("lan_change_busy_op"), "WARN")
            return
        path = Path(dir_path)
        apks = sorted(path.glob("*.apk")) if path.is_dir() else []
        if not apks:
            self._log_panel.log(tr("pkg_no_apks", path=dir_path), "WARN")
            return
        self._system_panel.set_install_enabled(False)
        self._install_worker = InstallPackagesWorker(
            self._conn_bar.get_host(),
            self._conn_bar.get_username(),
            dir_path,
            self,
        )
        self._install_worker.log.connect(self._log_panel.log)
        self._install_worker.completed.connect(self._on_install_completed)
        self._install_worker.start()

    def _on_install_completed(self, ok: bool) -> None:
        self._install_worker = None
        self._system_panel.set_install_enabled(True)
        if ok:
            self._log_panel.log(tr("pkg_install_ok"))
        else:
            self._log_panel.log(tr("pkg_install_failed"), "ERROR")

    def _on_language_changed(self, lang: str) -> None:
        """Retranslate all UI strings when language changes."""
        self._conn_bar.retranslate_ui()
        self._system_panel.retranslate_ui()
        self._scan_panel.retranslate_ui()
        self._client_panel.retranslate_ui()
        self._wired_panel.retranslate_ui()
        self._sim_panel.retranslate_ui()
        self._capture_panel.retranslate_ui()
        self._tabs.setTabText(self._tabs.indexOf(self._tab_system), tr("tab_system"))
        self._tabs.setTabText(self._tabs.indexOf(self._tab_scan), tr("tab_scan_create"))
        self._tabs.setTabText(self._tabs.indexOf(self._tab_wired), tr("tab_wired"))
        self._tabs.setTabText(self._tabs.indexOf(self._tab_sim), tr("tab_simulation"))
        self._tabs.setTabText(self._tabs.indexOf(self._tab_capture), tr("tab_capture"))

    def _all_vif_indices(self) -> list[int]:
        """Flat list of all VIF indices across all radios."""
        return [idx for indices in self._vif_indices.values() for idx in indices]

    def _lan_ip_change_in_progress(self) -> bool:
        """True (logging a busy warning) while a LAN IP change is running.

        Device operations against the old, soon-to-be-unreachable manager are
        refused for the whole change window.
        """
        if self._lan_ip_worker:
            self._log_panel.log(tr("lan_ip_busy"), "WARN")
            return True
        return False

    def _vif_count_for_radio(self, radio_name: str) -> int:
        """Count VIFs on a specific radio."""
        return len(self._vif_indices.get(radio_name, []))

    def closeEvent(self, event) -> None:  # noqa: N802
        """Clean up all VIFs on BPi before closing."""
        # A LAN IP change may be in flight: cancel it first (the probe loop
        # aborts within one attempt) and skip exit cleanup when the address it
        # is changing to makes the old manager unreachable.
        lan_change_in_flight = self._lan_ip_worker is not None
        if lan_change_in_flight:
            self._lan_ip_worker.cancel()
            self._lan_ip_worker.wait(10000)
        self._stop_polling()
        self._stop_wired_polling()
        if hasattr(self, "_sim_worker") and self._sim_worker:
            self._sim_worker.cancel()
        for worker in self._capture_workers.values():
            worker.cancel()
        self._capture_workers.clear()
        # Exit cleanup covers both kinds of residuals: wireless VIFs and wired
        # clients (same semantics: clean on normal exit). It also fires on a
        # bare wan-suppression marker (zero clients but wan still disabled by
        # us), so a normal exit can never leave the BPi with wan disabled.
        # The next-connect discovery + marker self-heal stays the crash
        # backstop only. A failing wired probe must never abort closeEvent:
        # failure counts as no residuals and no marker.
        try:
            wired_residuals = bool(self._wired_manager and self._wired_manager.discover_existing())
            marker_present = bool(self._wired_manager and self._wired_manager.has_wan_marker())
        except Exception:
            wired_residuals = False
            marker_present = False
        needs_cleanup = (
            bool(self._manager and self._vif_indices) or wired_residuals or marker_present
        )
        if needs_cleanup and not lan_change_in_flight:
            self._log_panel.log(tr("cleanup_vifs"))
            loop = QEventLoop()
            worker = _CleanupWorker(self._manager, self._wired_manager, self)
            worker.finished.connect(loop.quit)
            worker.start()
            loop.exec()
        elif needs_cleanup:
            self._log_panel.log(tr("cleanup_skipped_lan_change"), "WARN")
        event.accept()

    def _on_connect(self, host: str, username: str, password: str) -> None:
        self._log_panel.log(tr("connecting_to", host=host))
        self._conn_bar.setEnabled(False)
        self._worker = ConnectWorker(host, username, password, self)
        self._worker.success.connect(self._on_connected)
        self._worker.error.connect(self._on_connect_error)
        self._worker.start()

    def _on_connected(self, manager, radios) -> None:
        self._manager = manager
        self._radios = radios
        self._log_panel.log(tr("connected_found_radios", count=len(radios)))
        self._conn_bar.set_connected(True, f"({len(radios)} radios)")
        self._scan_panel.set_radios(radios)
        self._capture_panel.set_radios(radios)
        self._max_stas = manager.get_max_stas()
        self._scan_panel.set_max_stas(self._max_stas)
        self._system_panel.set_fan_visible(manager.has_fan_hardware())
        self._system_panel.set_lan_ip_enabled(True)
        self._system_panel.set_install_enabled(True)
        self._conn_bar.setEnabled(True)

        # Discover residual VIFs from previous sessions
        existing = manager.discover_existing_vifs()
        if existing:
            self._vif_indices = existing
            total = sum(len(v) for v in existing.values())
            self._log_panel.log(tr("discovered_existing_vifs", count=total))
            max_idx = max(idx for indices in existing.values() for idx in indices)
            self._scan_panel._next_vif_index = max_idx + 1

        # Virtual wired clients: discover residuals and self-heal the wan
        # suppression only when no residual wcl_* clients remain (spec 5.2:
        # "无残留 wcl_* 而标记存在 → 还原"; while clients live the suppression
        # must stay). A failing probe must not abort the connect flow: the
        # wired panel degrades to empty/unpolled until the next refresh.
        self._wired_manager = WiredManager(manager.client)
        existing_wired: dict = {}
        wired_statuses: list = []
        try:
            existing_wired = self._wired_manager.discover_existing()
            if not existing_wired:
                self._wired_manager.restore_wan_if_ours()
            else:
                wired_statuses = self._wired_manager.get_client_statuses()
        except Exception:
            self._log_panel.log(tr("wired_probe_failed"), "WARN")
            existing_wired, wired_statuses = {}, []
        self._wired_panel.set_enabled(True)
        if existing_wired:
            self._start_wired_polling()
            self._wired_panel.update_clients(wired_statuses)
        else:
            self._wired_panel.update_clients([])

        self._start_polling()
        self._refresh_system_info()

    def _on_connect_error(self, msg: str) -> None:
        self._log_panel.log(msg, "ERROR")
        self._conn_bar.set_connected(False)
        self._conn_bar.clear_password()
        self._conn_bar.setEnabled(True)

    def _on_disconnect(self) -> None:
        self._stop_polling()
        self._stop_wired_polling()
        self._manager = None
        self._wired_manager = None
        self._radios = []
        self._vif_indices.clear()
        self._scan_panel.reset_vif_index()
        self._client_panel.update_clients([])
        self._wired_panel.update_clients([])
        self._wired_panel.set_enabled(False)
        self._system_panel.set_lan_ip_enabled(False)
        self._system_panel.set_install_enabled(False)
        self._conn_bar.set_connected(False)
        self._log_panel.log(tr("disconnected_log"))

    def _refresh_system_info(self) -> None:
        if not self._manager:
            return
        try:
            data = self._manager.get_system_info()
            board = data.get("board", {})
            info = data.get("info", {})
            self._system_panel.update_board(board)
            self._system_panel.update_stats(info)
        except Exception:
            pass
        try:
            temps = self._manager.get_temperatures()
            self._system_panel.update_temperatures(temps)
        except Exception:
            pass
        try:
            fan = self._manager.get_fan_status()
            self._system_panel.update_fan_status(fan)
        except Exception:
            pass
        try:
            iface_statuses = self._manager.get_interface_statuses()
            lan_ip = iface_statuses.get("lan", {}).get("ip", "")
            if lan_ip:
                self._system_panel.update_lan_ip(lan_ip)
        except Exception:
            pass

    def _on_fan_mode_changed(self, mode: str) -> None:
        if not self._manager:
            return
        try:
            self._manager.set_fan_mode(mode)
            self._log_panel.log(tr("fan_mode_set", mode=mode))
        except Exception:
            self._log_panel.log(tr("fan_mode_failed"), "ERROR")

    def _on_scan(self, radio_name: str) -> None:
        if self._lan_ip_change_in_progress():
            return
        if not self._manager:
            return
        if self._vif_count_for_radio(radio_name) >= self._max_stas:
            QMessageBox.warning(
                self,
                tr("scan_unavailable"),
                tr("scan_blocked_max_vifs", max=self._max_stas),
            )
            return
        self._log_panel.log(tr("scanning_on", radio=radio_name))
        self._scan_panel.set_scan_enabled(False)
        self._scan_worker = ScanWorker(self._manager, radio_name, self)
        self._scan_worker.completed.connect(self._on_scan_done)
        self._scan_worker.error.connect(self._on_scan_error)
        self._scan_worker.start()

    def _on_scan_done(self, aps) -> None:
        self._log_panel.log(tr("scan_complete", count=len(aps)))
        self._scan_panel.set_scan_results(aps)
        self._scan_panel.set_scan_enabled(True)

    def _on_scan_error(self, msg: str) -> None:
        self._log_panel.log(msg, "ERROR")
        self._scan_panel.set_scan_enabled(True)

    def _on_create_vif(
        self,
        index: int,
        radio_name: str,
        ssid: str,
        bssid: str,
        encryption: str,
        key: str,
        count: int = 1,
    ) -> None:
        if self._lan_ip_change_in_progress():
            return
        if not self._manager:
            return
        if self._vif_operation_in_progress:
            self._log_panel.log(tr("vif_op_in_progress"), "WARN")
            return

        # Validate hardware limit (per radio)
        existing = self._vif_count_for_radio(radio_name)
        if existing + count > self._max_stas:
            self._log_panel.log(
                tr("max_vifs_reached", requested=count, max=self._max_stas, existing=existing),
                "WARN",
            )
            return

        self._vif_operation_in_progress = True
        self._scan_panel.set_scan_enabled(False)
        self._client_panel.set_delete_enabled(False)

        # Build configs for batch creation
        configs: list[VifConfig] = []
        new_indices: list[int] = []
        for _ in range(count):
            idx = self._scan_panel.alloc_vif_index()
            octets = [random.randint(0, 255) for _ in range(5)]
            o = octets
            macaddr = f"02:{o[0]:02x}:{o[1]:02x}:{o[2]:02x}:{o[3]:02x}:{o[4]:02x}"
            configs.append(
                VifConfig(
                    index=idx,
                    radio_name=radio_name,
                    ssid=ssid,
                    bssid=bssid,
                    encryption=encryption,
                    key=key,
                    macaddr=macaddr,
                )
            )
            new_indices.append(idx)
            self._vif_indices.setdefault(radio_name, []).append(idx)

        self._log_panel.log(tr("batch_start", count=count, ssid=ssid, bssid=bssid))
        self._restart_polling()

        self._create_worker = CreateVifWorker(self._manager, configs, self)
        self._create_worker.log.connect(self._log_panel.log)
        self._create_worker.vif_result.connect(self._on_vif_result)
        self._create_worker.completed.connect(self._on_batch_completed)
        self._create_worker.start()

    def _on_vif_result(self, index: int, state: str, ip: str) -> None:
        if state == "online":
            self._log_panel.log(tr("vif_online", index=index, ip=ip))
        elif state == "offline":
            self._log_panel.log(tr("vif_offline", index=index), "WARN")
        else:
            self._log_panel.log(tr("vif_disconnect", index=index), "WARN")
        # Show the new state immediately instead of waiting for the next tick
        if self._poll_worker:
            self._poll_worker.wake()

    def _on_batch_completed(self) -> None:
        self._log_panel.log(tr("batch_completed"))
        self._clear_vif_operation_lock()
        self._restart_polling()

    def _on_delete_all_vifs(self) -> None:
        if self._lan_ip_change_in_progress():
            return
        if not self._manager or not self._all_vif_indices():
            return
        if self._vif_operation_in_progress:
            self._log_panel.log(tr("vif_op_in_progress"), "WARN")
            return
        self._vif_operation_in_progress = True
        self._scan_panel.set_scan_enabled(False)
        self._client_panel.set_delete_enabled(False)
        self._log_panel.log(tr("deleting_all_vifs"))
        self._cleanup_worker = _CleanupWorker(self._manager, None, self)
        self._cleanup_worker.finished.connect(self._on_all_deleted)
        self._cleanup_worker.start()

    def _on_all_deleted(self) -> None:
        self._vif_indices.clear()
        self._scan_panel.reset_vif_index()
        self._log_panel.log(tr("all_vifs_deleted"))
        self._client_panel.update_clients([])
        self._clear_vif_operation_lock()
        self._restart_polling()

    def _on_delete_vif(self, index: int) -> None:
        if self._lan_ip_change_in_progress():
            return
        if not self._manager:
            return
        if self._vif_operation_in_progress:
            self._log_panel.log(tr("vif_op_in_progress"), "WARN")
            return

        self._vif_operation_in_progress = True
        self._scan_panel.set_scan_enabled(False)
        self._client_panel.set_delete_enabled(False)

        self._log_panel.log(tr("deleting_vif", index=index))
        self._delete_worker = DeleteVifWorker(self._manager, index, self)
        self._delete_worker.completed.connect(lambda: self._on_vif_deleted(index))
        self._delete_worker.error.connect(lambda msg: self._on_vif_operation_error(msg))
        self._delete_worker.start()

    def _remove_vif_index(self, index: int) -> None:
        """Remove a VIF index from whichever radio it belongs to."""
        for radio_indices in self._vif_indices.values():
            if index in radio_indices:
                radio_indices.remove(index)
                break

    def _on_vif_deleted(self, index: int) -> None:
        self._log_panel.log(tr("vif_deleted", index=index))
        self._remove_vif_index(index)
        self._clear_vif_operation_lock()
        self._restart_polling()

    def _on_vif_create_error(self, index: int, msg: str) -> None:
        self._log_panel.log(msg, "ERROR")
        self._remove_vif_index(index)
        self._clear_vif_operation_lock()
        self._restart_polling()

    def _on_vif_operation_error(self, msg: str) -> None:
        self._log_panel.log(msg, "ERROR")
        self._clear_vif_operation_lock()

    def _clear_vif_operation_lock(self) -> None:
        self._vif_operation_in_progress = False
        self._scan_panel.set_scan_enabled(True)
        self._client_panel.set_delete_enabled(True)

    def _start_polling(self) -> None:
        all_indices = self._all_vif_indices()
        if self._manager and all_indices:
            self._poll_worker = StatusPollWorker(self._manager, all_indices, self)
            self._poll_worker.set_interval(self._poll_interval_s)
            self._poll_worker.statuses.connect(self._on_poll_statuses)
            self._poll_worker.start()

    def _on_poll_statuses(self, statuses) -> None:
        """Enrich statuses with RF association truth and interface IP info.

        Association comes from iwinfo assoclist (the wireless layer), not the
        network interface: a STA kicked off the AP keeps its old iface/IP up
        for a while, which used to show a stale "online".
        """
        if not self._manager:
            return
        try:
            iface_statuses = self._manager.get_interface_statuses()
        except Exception:
            iface_statuses = {}
        try:
            associated = self._manager.get_associated_states([s.index for s in statuses])
        except Exception:
            associated = {}

        # Build radio_name -> band lookup
        band_map = {r.name: r.band for r in self._radios}

        for s in statuses:
            net_name = self._manager.get_vif_network_name(s.index)
            info = iface_statuses.get(net_name, {})
            ip = info.get("ip", "")
            if not associated.get(s.index, False):
                s.state = "disconnect"
                s.ip_address = ""
            elif ip:
                s.ip_address = ip
                s.state = "online"
            else:
                s.state = "offline"
            s.band = band_map.get(s.radio_name, "")

        self._client_panel.update_clients(statuses)

    def _on_poll_interval_changed(self, seconds: int) -> None:
        self._poll_interval_s = seconds
        if self._poll_worker:
            self._poll_worker.set_interval(seconds)

    def _on_refresh_clients(self) -> None:
        """Re-discover clients from the device and sync the list."""
        if not self._manager:
            return
        if self._vif_operation_in_progress:
            self._log_panel.log(tr("vif_op_in_progress"), "WARN")
            return
        if self._lan_ip_worker:
            self._log_panel.log(tr("lan_change_busy_op"), "WARN")
            return
        existing = self._manager.discover_existing_vifs()
        self._vif_indices = existing
        if existing:
            max_idx = max(idx for indices in existing.values() for idx in indices)
            self._scan_panel._next_vif_index = max_idx + 1
        else:
            self._scan_panel.reset_vif_index()
        self._restart_polling()
        total = sum(len(v) for v in existing.values())
        self._log_panel.log(tr("clients_refreshed", count=total))

    # ------------------------------------------------------------------
    # Virtual wired clients
    # ------------------------------------------------------------------

    def _on_create_wired(self, count: int, vlan_text: str) -> None:
        if not self._manager:
            return
        if self._lan_ip_worker:
            self._log_panel.log(tr("lan_change_busy_op"), "WARN")
            return
        vlan_id: int | None = None
        text = vlan_text.strip()
        if text:
            try:
                parsed = int(text)
            except ValueError:
                parsed = -1
            if not 1 <= parsed <= 4094:
                self._log_panel.log(tr("wired_vlan_invalid"), "WARN")
                return
            vlan_id = parsed
        self._wired_panel.set_enabled(False)
        self._wired_op_in_progress = True
        self._wired_create_worker = CreateWiredClientsWorker(
            self._wired_manager, count, vlan_id, self
        )
        self._wired_create_worker.log.connect(self._log_panel.log)
        self._wired_create_worker.completed.connect(self._on_wired_created)
        self._wired_create_worker.start()

    def _on_wired_created(self, ok: int, total: int) -> None:
        self._wired_op_in_progress = False
        self._wired_panel.set_enabled(True)
        self._log_panel.log(tr("wired_created_done", ok=ok, total=total))
        # Spec 5.2 recovery condition, mirrored from _on_wired_deleted: when
        # nothing became discoverable (all creates failed / reload failed),
        # the wan suppression must not outlive the batch — restore when no
        # residual wcl_* clients remain. Probe failure skips the check this
        # cycle (the next-connect marker self-heal is the backstop).
        try:
            if self._wired_manager is not None and not self._wired_manager.discover_existing():
                self._wired_manager.restore_wan_if_ours()
        except Exception:
            self._log_panel.log(tr("wired_probe_failed"), "WARN")
        self._on_refresh_wired()
        self._start_wired_polling()

    def _on_delete_wired(self, index: int) -> None:
        if not self._manager or not self._wired_manager:
            return
        if self._lan_ip_worker:
            self._log_panel.log(tr("lan_change_busy_op"), "WARN")
            return
        self._delete_wired_indices([index])

    def _on_delete_all_wired(self) -> None:
        if not self._manager or not self._wired_manager:
            return
        if self._lan_ip_worker:
            self._log_panel.log(tr("lan_change_busy_op"), "WARN")
            return
        try:
            indices = sorted(self._wired_manager.discover_existing())
        except Exception:
            self._log_panel.log(tr("wired_probe_failed"), "WARN")
            return
        if not indices:
            return
        self._delete_wired_indices(indices)

    def _delete_wired_indices(self, indices: list[int]) -> None:
        """Run the delete worker for explicit indices with panel locked."""
        self._wired_panel.set_enabled(False)
        self._wired_op_in_progress = True
        self._wired_delete_worker = DeleteWiredClientsWorker(self._wired_manager, indices, self)
        self._wired_delete_worker.log.connect(self._log_panel.log)
        self._wired_delete_worker.completed.connect(self._on_wired_deleted)
        self._wired_delete_worker.start()

    def _on_wired_deleted(self) -> None:
        self._wired_op_in_progress = False
        self._wired_panel.set_enabled(True)
        # Spec 5.2 recovery condition: restore wan only when no residual
        # wcl_* clients remain and the marker exists. Probe failure skips
        # the restore check this cycle (next-connect self-heal is backstop).
        try:
            if self._wired_manager is not None and not self._wired_manager.discover_existing():
                self._wired_manager.restore_wan_if_ours()
        except Exception:
            self._log_panel.log(tr("wired_probe_failed"), "WARN")
        self._on_refresh_wired()

    def _on_refresh_wired(self) -> None:
        if not self._wired_manager:
            return
        # Device probes raise UbusError on transport hiccups: degrade to no
        # update this cycle instead of letting the traceback abort the slot.
        try:
            existing = self._wired_manager.discover_existing()
            statuses = self._wired_manager.get_client_statuses()
        except Exception:
            self._log_panel.log(tr("wired_probe_failed"), "WARN")
            return
        self._wired_panel.update_clients(statuses)
        self._log_panel.log(tr("wired_refreshed", count=len(existing)))

    def _on_wired_statuses(self, statuses: list) -> None:
        self._wired_panel.update_clients(statuses)

    def _on_wired_interval_changed(self, seconds: int) -> None:
        self._wired_interval_s = seconds
        if self._wired_poll_worker:
            self._wired_poll_worker.set_interval(seconds)

    def _stop_polling(self) -> None:
        if self._poll_worker:
            self._poll_worker.stop()
            self._poll_worker.wait(2000)
            self._poll_worker = None

    def _start_wired_polling(self) -> None:
        if self._wired_manager and not self._wired_poll_worker:
            self._wired_poll_worker = WiredPollWorker(self._wired_manager, self)
            self._wired_poll_worker.set_interval(self._wired_interval_s)
            self._wired_poll_worker.statuses.connect(self._on_wired_statuses)
            self._wired_poll_worker.start()

    def _stop_wired_polling(self) -> None:
        if self._wired_poll_worker:
            self._wired_poll_worker.stop()
            self._wired_poll_worker.wake()  # unblock the interval wait so the thread exits
            self._wired_poll_worker.wait(2000)
            self._wired_poll_worker = None

    def _restart_polling(self) -> None:
        self._stop_polling()
        self._start_polling()


class _CleanupWorker(QThread):
    """Cleanup all VIFs on BPi during application exit."""

    def __init__(
        self,
        manager: WirelessManager,
        wired_manager: WiredManager | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.manager = manager
        self.wired_manager = wired_manager

    def run(self) -> None:
        try:
            self.manager.cleanup_all_vifs()
        except Exception:
            pass
        if self.wired_manager is not None:
            try:
                self.wired_manager.cleanup_all()
            except Exception:
                pass
