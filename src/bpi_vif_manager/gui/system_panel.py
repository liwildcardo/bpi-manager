"""System info panel: CPU, memory, temperature, fan control."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from bpi_vif_manager.gui.i18n import tr


class SystemPanel(QWidget):
    """Panel displaying BPi system info with fan control."""

    refresh_requested = Signal()
    fan_mode_changed = Signal(str)  # "auto", "on", "off"

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)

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

        # Refresh button
        self._refresh_btn = QPushButton(tr("refresh"))
        self._refresh_btn.clicked.connect(self.refresh_requested)
        layout.addWidget(self._refresh_btn)

        layout.addStretch()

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

        # CPU load
        load = info.get("load", [0, 0, 0])
        self._load_label.setText(
            f"{tr('cpu_load')}: {load[0] / 100:.2f} / {load[1] / 100:.2f} / {load[2] / 100:.2f}"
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
        enable = status.get("enable", 1)
        self._fan_auto.setChecked(enable == 1)
        if enable == 2:
            pwm = status.get("pwm", 0)
            if pwm > 0:
                self._fan_on.setChecked(True)
            else:
                self._fan_off.setChecked(True)
