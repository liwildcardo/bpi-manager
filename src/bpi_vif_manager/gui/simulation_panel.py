"""Simulation configuration and status panel."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bpi_vif_manager.gui.i18n import tr
from bpi_vif_manager.simulation.config import SimulationConfig, SimulationStatus


class SimulationPanel(QWidget):
    """Panel for configuring and monitoring traffic simulation."""

    start_requested = Signal(object)  # SimulationConfig
    stop_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)

        # ── General config ──
        self._general_group = QGroupBox(tr("sim_config"))
        gen_layout = QHBoxLayout(self._general_group)
        gen_layout.addWidget(QLabel(tr("sim_duration")))
        self._dur_spin = QSpinBox()
        self._dur_spin.setRange(1, 1440)
        self._dur_spin.setValue(10)
        self._dur_spin.setSuffix(" min")
        self._dur_spin.setMaximumWidth(110)
        gen_layout.addWidget(self._dur_spin)
        gen_layout.addStretch()
        layout.addWidget(self._general_group)

        # ── Web Browsing ──
        self._web_group = QGroupBox(tr("sim_web"))
        web_layout = QHBoxLayout(self._web_group)
        self._web_cb = QCheckBox()
        self._web_cb.setChecked(True)
        web_layout.addWidget(self._web_cb)
        web_layout.addWidget(QLabel(tr("sim_interval")))
        self._web_interval = QSpinBox()
        self._web_interval.setRange(1, 300)
        self._web_interval.setValue(10)
        self._web_interval.setSuffix(" s")
        self._web_interval.setMaximumWidth(90)
        web_layout.addWidget(self._web_interval)
        web_layout.addStretch()
        layout.addWidget(self._web_group)

        # ── File Download ──
        self._dl_group = QGroupBox(tr("sim_download"))
        dl_layout = QHBoxLayout(self._dl_group)
        self._dl_cb = QCheckBox()
        dl_layout.addWidget(self._dl_cb)
        dl_layout.addWidget(QLabel(tr("sim_rate_limit")))
        self._dl_rate = QDoubleSpinBox()
        self._dl_rate.setRange(0.1, 100.0)
        self._dl_rate.setValue(5.0)
        self._dl_rate.setSingleStep(1.0)
        self._dl_rate.setSuffix(" Mbps")
        self._dl_rate.setMaximumWidth(120)
        dl_layout.addWidget(self._dl_rate)
        dl_layout.addWidget(QLabel(tr("sim_interval")))
        self._dl_interval = QSpinBox()
        self._dl_interval.setRange(1, 300)
        self._dl_interval.setValue(5)
        self._dl_interval.setSuffix(" s")
        self._dl_interval.setMaximumWidth(90)
        dl_layout.addWidget(self._dl_interval)
        dl_layout.addStretch()
        layout.addWidget(self._dl_group)

        # ── DNS ──
        self._dns_group = QGroupBox(tr("sim_dns"))
        dns_layout = QHBoxLayout(self._dns_group)
        self._dns_cb = QCheckBox()
        dns_layout.addWidget(self._dns_cb)
        dns_layout.addWidget(QLabel(tr("sim_dns_server")))
        self._dns_combo = QComboBox()
        self._dns_combo.addItem("223.5.5.5 (Alibaba)", "223.5.5.5")
        self._dns_combo.addItem("119.29.29.29 (Tencent)", "119.29.29.29")
        self._dns_combo.setMaximumWidth(200)
        dns_layout.addWidget(self._dns_combo)
        dns_layout.addWidget(QLabel(tr("sim_interval")))
        self._dns_interval = QSpinBox()
        self._dns_interval.setRange(1, 300)
        self._dns_interval.setValue(5)
        self._dns_interval.setSuffix(" s")
        self._dns_interval.setMaximumWidth(90)
        dns_layout.addWidget(self._dns_interval)
        dns_layout.addStretch()
        layout.addWidget(self._dns_group)

        # ── Ping ──
        self._ping_group = QGroupBox(tr("sim_ping"))
        ping_layout = QHBoxLayout(self._ping_group)
        self._ping_cb = QCheckBox()
        ping_layout.addWidget(self._ping_cb)
        ping_layout.addWidget(QLabel(tr("sim_target")))
        self._ping_combo = QComboBox()
        self._ping_combo.addItem("192.168.31.1 (DUT Gateway)", "192.168.31.1")
        self._ping_combo.setMaximumWidth(200)
        ping_layout.addWidget(self._ping_combo)
        ping_layout.addWidget(QLabel(tr("sim_interval")))
        self._ping_interval = QSpinBox()
        self._ping_interval.setRange(1, 300)
        self._ping_interval.setValue(1)
        self._ping_interval.setSuffix(" s")
        self._ping_interval.setMaximumWidth(90)
        ping_layout.addWidget(self._ping_interval)
        ping_layout.addStretch()
        layout.addWidget(self._ping_group)

        # ── Buttons ──
        btn_row = QHBoxLayout()
        self._start_btn = QPushButton(tr("sim_start"))
        self._start_btn.clicked.connect(self._on_start)
        btn_row.addWidget(self._start_btn)
        self._stop_btn = QPushButton(tr("sim_stop"))
        self._stop_btn.setEnabled(False)
        self._stop_btn.clicked.connect(self.stop_requested)
        btn_row.addWidget(self._stop_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        # ── Status table ──
        self._status_group = QGroupBox(tr("sim_status"))
        status_layout = QVBoxLayout(self._status_group)
        self._table = QTableWidget(0, 8)
        self._table.verticalHeader().setVisible(False)
        self._table.setHorizontalHeaderLabels(
            [
                tr("sim_col_vif"),
                tr("sim_col_ip"),
                tr("sim_col_rx"),
                tr("sim_col_tx"),
                tr("sim_col_web"),
                tr("sim_col_download"),
                tr("sim_col_dns"),
                tr("sim_col_ping"),
            ]
        )
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        status_layout.addWidget(self._table)
        layout.addWidget(self._status_group)

    def retranslate_ui(self) -> None:
        self._general_group.setTitle(tr("sim_config"))
        self._web_group.setTitle(tr("sim_web"))
        self._dl_group.setTitle(tr("sim_download"))
        self._dns_group.setTitle(tr("sim_dns"))
        self._ping_group.setTitle(tr("sim_ping"))
        self._start_btn.setText(tr("sim_start"))
        self._stop_btn.setText(tr("sim_stop"))
        self._status_group.setTitle(tr("sim_status"))
        self._table.setHorizontalHeaderLabels(
            [
                tr("sim_col_vif"),
                tr("sim_col_ip"),
                tr("sim_col_rx"),
                tr("sim_col_tx"),
                tr("sim_col_web"),
                tr("sim_col_download"),
                tr("sim_col_dns"),
                tr("sim_col_ping"),
            ]
        )

    def get_config(self) -> SimulationConfig:
        return SimulationConfig(
            duration_minutes=self._dur_spin.value(),
            enable_web=self._web_cb.isChecked(),
            web_interval_sec=self._web_interval.value(),
            enable_download=self._dl_cb.isChecked(),
            download_rate_mbps=self._dl_rate.value(),
            download_interval_sec=self._dl_interval.value(),
            enable_dns=self._dns_cb.isChecked(),
            dns_server=self._dns_combo.currentData() or "223.5.5.5",
            dns_interval_sec=self._dns_interval.value(),
            enable_ping=self._ping_cb.isChecked(),
            ping_target=self._ping_combo.currentData() or "192.168.31.1",
            ping_interval_sec=self._ping_interval.value(),
        )

    def set_running(self, running: bool) -> None:
        self._start_btn.setEnabled(not running)
        self._stop_btn.setEnabled(running)
        for group in [
            self._general_group,
            self._web_group,
            self._dl_group,
            self._dns_group,
            self._ping_group,
        ]:
            group.setEnabled(not running)

    def _on_start(self) -> None:
        config = self.get_config()
        self.start_requested.emit(config)

    def update_statuses(self, statuses: list[SimulationStatus]) -> None:
        self._table.setRowCount(0)
        self._table.setRowCount(len(statuses))
        for i, s in enumerate(statuses):
            self._table.setItem(i, 0, QTableWidgetItem(str(s.vif_index)))
            self._table.setItem(i, 1, QTableWidgetItem(s.ip or "—"))
            self._table.setItem(i, 2, QTableWidgetItem(self._format_rate(s.rx_rate)))
            self._table.setItem(i, 3, QTableWidgetItem(self._format_rate(s.tx_rate)))
            self._table.setItem(i, 4, QTableWidgetItem(s.web_result.display))
            self._table.setItem(i, 5, QTableWidgetItem(s.download_result.display))
            self._table.setItem(i, 6, QTableWidgetItem(s.dns_result.display))
            self._table.setItem(i, 7, QTableWidgetItem(s.ping_result.display))

    @staticmethod
    def _format_rate(rate_bytes: float) -> str:
        if rate_bytes <= 0:
            return "—"
        if rate_bytes >= 1_000_000:
            return f"{rate_bytes / 1_000_000:.1f} MB/s"
        if rate_bytes >= 1_000:
            return f"{rate_bytes / 1_000:.1f} KB/s"
        return f"{rate_bytes:.0f} B/s"
