"""System info panel: CPU, memory, temperature, fan control."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from bpi_vif_manager.gui.i18n import tr


def _default_apk_dir() -> str:
    """Pre-fill the bundled firmware/ folder when run from the repo checkout."""
    candidate = Path(__file__).resolve().parents[3] / "firmware"
    return str(candidate) if candidate.is_dir() else ""


class SystemPanel(QWidget):
    """Panel displaying BPi system info with fan control."""

    refresh_requested = Signal()
    fan_mode_changed = Signal(str)  # "auto", "on", "off"
    lan_ip_apply_requested = Signal(str)  # raw new-IP input text (validated by MainWindow)
    install_requested = Signal(str)  # apk directory path

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)

        # Board info
        self._board_group = QGroupBox(tr("board_info"))
        board_layout = QVBoxLayout(self._board_group)
        self._model_label = QLabel()
        self._os_label = QLabel()
        self._kernel_label = QLabel()
        board_layout.addWidget(self._model_label)
        board_layout.addWidget(self._os_label)
        board_layout.addWidget(self._kernel_label)
        layout.addWidget(self._board_group)

        # System stats
        self._stats_group = QGroupBox(tr("system_stats"))
        stats_layout = QVBoxLayout(self._stats_group)
        self._uptime_label = QLabel()
        self._load_label = QLabel()
        self._memory_label = QLabel()
        self._storage_label = QLabel()
        stats_layout.addWidget(self._uptime_label)
        stats_layout.addWidget(self._load_label)
        stats_layout.addWidget(self._memory_label)
        stats_layout.addWidget(self._storage_label)
        layout.addWidget(self._stats_group)

        # Temperature
        self._temp_group = QGroupBox(tr("temperature"))
        temp_layout = QVBoxLayout(self._temp_group)
        self._cpu_temp_label = QLabel()
        self._wifi2g_temp_label = QLabel()
        self._wifi5g_temp_label = QLabel()
        temp_layout.addWidget(self._cpu_temp_label)
        temp_layout.addWidget(self._wifi2g_temp_label)
        temp_layout.addWidget(self._wifi5g_temp_label)
        layout.addWidget(self._temp_group)

        # Fan control
        self._fan_group = QGroupBox(tr("fan_control"))
        fan_layout = QHBoxLayout(self._fan_group)
        self._fan_auto = QRadioButton(tr("fan_auto"))
        self._fan_on = QRadioButton(tr("fan_on"))
        self._fan_off = QRadioButton(tr("fan_off"))
        self._fan_auto.setChecked(True)
        fan_layout.addWidget(self._fan_auto)
        fan_layout.addWidget(self._fan_on)
        fan_layout.addWidget(self._fan_off)
        self._fan_auto.toggled.connect(lambda checked: self._emit_fan_mode("auto", checked))
        self._fan_on.toggled.connect(lambda checked: self._emit_fan_mode("on", checked))
        self._fan_off.toggled.connect(lambda checked: self._emit_fan_mode("off", checked))
        layout.addWidget(self._fan_group)

        # LAN network (change BPi's own LAN IP)
        self._lan_group = QGroupBox(tr("lan_network"))
        lan_layout = QVBoxLayout(self._lan_group)
        self._lan_current_label = QLabel()
        lan_layout.addWidget(self._lan_current_label)
        lan_row = QHBoxLayout()
        self._lan_new_label = QLabel(tr("new_lan_ip"))
        lan_row.addWidget(self._lan_new_label)
        self._lan_input = QLineEdit()
        self._lan_input.setMaximumWidth(200)
        lan_row.addWidget(self._lan_input)
        self._lan_apply_btn = QPushButton(tr("apply"))
        self._lan_apply_btn.clicked.connect(self._on_lan_apply)
        lan_row.addWidget(self._lan_apply_btn)
        lan_layout.addLayout(lan_row)
        self._lan_warning_label = QLabel(tr("lan_ip_warning"))
        self._lan_warning_label.setWordWrap(True)
        lan_layout.addWidget(self._lan_warning_label)
        layout.addWidget(self._lan_group)

        # Package install (offline .apk install onto the BPi)
        self._pkg_group = QGroupBox(tr("pkg_install"))
        pkg_layout = QVBoxLayout(self._pkg_group)
        pkg_row = QHBoxLayout()
        self._pkg_path_label = QLabel(tr("pkg_path"))
        pkg_row.addWidget(self._pkg_path_label)
        self._pkg_path_input = QLineEdit()
        self._pkg_path_input.setText(_default_apk_dir())
        pkg_row.addWidget(self._pkg_path_input)
        self._pkg_browse_btn = QPushButton(tr("pkg_browse"))
        self._pkg_browse_btn.clicked.connect(self._on_pkg_browse)
        pkg_row.addWidget(self._pkg_browse_btn)
        self._pkg_install_btn = QPushButton(tr("pkg_install_btn"))
        self._pkg_install_btn.clicked.connect(self._on_pkg_install)
        pkg_row.addWidget(self._pkg_install_btn)
        pkg_layout.addLayout(pkg_row)
        layout.addWidget(self._pkg_group)

        # Refresh button
        self._refresh_btn = QPushButton(tr("refresh"))
        self._refresh_btn.clicked.connect(self.refresh_requested)
        layout.addWidget(self._refresh_btn)

        layout.addStretch()

        scroll.setWidget(content)
        outer.addWidget(scroll)

        # Init with placeholder
        self._model_label.setText(f"{tr('model')}: —")
        self._os_label.setText(f"{tr('os')}: —")
        self._kernel_label.setText(f"{tr('kernel')}: —")
        self._uptime_label.setText(f"{tr('uptime')}: —")
        self._load_label.setText(f"{tr('cpu_load')}: —")
        self._memory_label.setText(f"{tr('memory')}: —")
        self._storage_label.setText(f"{tr('storage')}: —")
        self._cpu_temp_label.setText("CPU: —")
        self._wifi2g_temp_label.setText("WiFi 2.4G: —")
        self._wifi5g_temp_label.setText("WiFi 5G: —")
        self._lan_current_label.setText(f"{tr('current_lan_ip')} —")
        self.set_lan_ip_enabled(False)
        self.set_install_enabled(False)

    def _on_lan_apply(self) -> None:
        self.lan_ip_apply_requested.emit(self._lan_input.text())

    def _on_pkg_browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, tr("pkg_browse_title"))
        if path:
            self._pkg_path_input.setText(path)

    def _on_pkg_install(self) -> None:
        self.install_requested.emit(self._pkg_path_input.text().strip())

    def set_install_enabled(self, enabled: bool) -> None:
        """Enable or disable the package install button (browse stays usable)."""
        self._pkg_install_btn.setEnabled(enabled)

    def update_lan_ip(self, ip: str) -> None:
        """Show the current LAN IP address."""
        self._lan_current_label.setText(f"{tr('current_lan_ip')} {ip}")

    def set_lan_ip_enabled(self, enabled: bool) -> None:
        """Enable or disable the LAN IP input and apply button (group stays visible)."""
        self._lan_input.setEnabled(enabled)
        self._lan_apply_btn.setEnabled(enabled)

    def set_fan_visible(self, visible: bool) -> None:
        """Show or hide the fan control group box."""
        self._fan_group.setVisible(visible)

    def _emit_fan_mode(self, mode: str, checked: bool) -> None:
        if checked:
            self.fan_mode_changed.emit(mode)

    def retranslate_ui(self) -> None:
        self._board_group.setTitle(tr("board_info"))
        self._stats_group.setTitle(tr("system_stats"))
        self._temp_group.setTitle(tr("temperature"))
        self._fan_group.setTitle(tr("fan_control"))
        self._refresh_btn.setText(tr("refresh"))
        self._fan_auto.setText(tr("fan_auto"))
        self._fan_on.setText(tr("fan_on"))
        self._fan_off.setText(tr("fan_off"))
        self._lan_group.setTitle(tr("lan_network"))
        self._lan_new_label.setText(tr("new_lan_ip"))
        self._lan_apply_btn.setText(tr("apply"))
        self._lan_warning_label.setText(tr("lan_ip_warning"))
        self._pkg_group.setTitle(tr("pkg_install"))
        self._pkg_path_label.setText(tr("pkg_path"))
        self._pkg_browse_btn.setText(tr("pkg_browse"))
        self._pkg_install_btn.setText(tr("pkg_install_btn"))

    def update_board(self, board: dict) -> None:
        self._model_label.setText(f"{tr('model')}: {board.get('model', '—')}")
        rel = board.get("release", {})
        self._os_label.setText(
            f"{tr('os')}: {rel.get('distribution', '')} {rel.get('version', '')}"
        )
        self._kernel_label.setText(f"{tr('kernel')}: {board.get('kernel', '—')}")

    def update_stats(self, info: dict) -> None:
        # Uptime
        uptime_s = info.get("uptime", 0)
        h, m = divmod(uptime_s // 60, 60)
        d, h = divmod(h, 24)
        self._uptime_label.setText(f"{tr('uptime')}: {d}d {h}h {m}m")

        # CPU load (raw load averages; ubus Q16 is normalized at collection)
        load = info.get("load", [0, 0, 0])
        self._load_label.setText(
            f"{tr('cpu_load')}: {load[0]:.2f} / {load[1]:.2f} / {load[2]:.2f}"
        )

        # Memory
        mem = info.get("memory", {})
        total_mb = mem.get("total", 0) / 1024 / 1024
        avail_mb = mem.get("available", 0) / 1024 / 1024
        used_pct = (1 - avail_mb / total_mb) * 100 if total_mb > 0 else 0
        self._memory_label.setText(
            f"{tr('memory')}: {avail_mb:.0f}/{total_mb:.0f} MB ({used_pct:.0f}% used)"
        )

        # Storage
        root = info.get("root", {})
        total_kb = root.get("total", 0)
        free_kb = root.get("free", 0)
        self._storage_label.setText(
            f"{tr('storage')}: {free_kb / 1024:.0f}/{total_kb / 1024:.0f} MB free"
        )

    def update_temperatures(self, temps: dict[str, float]) -> None:
        cpu = temps.get("cpu", 0)
        w2g = temps.get("wifi_2g", 0)
        w5g = temps.get("wifi_5g", 0)
        self._cpu_temp_label.setText(f"CPU: {cpu:.0f}°C" + (" ⚠️" if cpu > 80 else ""))
        self._wifi2g_temp_label.setText(f"WiFi 2.4G: {w2g:.0f}°C")
        self._wifi5g_temp_label.setText(f"WiFi 5G: {w5g:.0f}°C")

    def update_fan_status(self, status: dict) -> None:
        """Sync the fan radios from the device state (read-only, no write-back)."""
        enable = status.get("enable", 1)
        if enable == 1:
            self.set_fan_mode_selected("auto")
        elif enable == 2:
            # PWM polarity on BPi-R3 Mini is inverted: pwm=0 → full speed ("on"),
            # pwm=255 → stopped ("off").
            self.set_fan_mode_selected("on" if status.get("pwm", 0) == 0 else "off")

    def set_fan_mode_selected(self, mode: str) -> None:
        """Reflect a fan mode in the radios without emitting fan_mode_changed."""
        buttons = {"auto": self._fan_auto, "on": self._fan_on, "off": self._fan_off}
        btn = buttons.get(mode)
        if btn is None:
            return
        for b in buttons.values():
            b.blockSignals(True)
        try:
            btn.setChecked(True)
        finally:
            for b in buttons.values():
                b.blockSignals(False)
