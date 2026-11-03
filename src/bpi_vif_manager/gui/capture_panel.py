"""Capture configuration and status panel for 2.4G / 5G packet capture."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bpi_vif_manager.gui.i18n import tr
from bpi_vif_manager.models import RadioInfo

_CHANNELS_2G = list(range(1, 14))
_CHANNELS_5G = [36, 40, 44, 48, 149, 153, 157, 161, 165]
_BANDWIDTHS = ["HT20", "HT40+", "80MHz", "160MHz"]


class CapturePanel(QWidget):
    """Panel for configuring and monitoring 2.4G / 5G packet captures."""

    start_capture_requested = Signal(dict)
    stop_capture_requested = Signal(str)  # iface name

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)

        # ── Capture Config ──
        self._config_group = QGroupBox(tr("cap_config"))
        cfg_layout = QVBoxLayout(self._config_group)

        # 2.4G row
        self._2g_cb = QCheckBox(tr("cap_2g"))
        self._2g_cb.setChecked(True)
        self._2g_ch_label = QLabel(tr("cap_channel"))
        self._2g_ch_combo = QComboBox()
        for ch in _CHANNELS_2G:
            self._2g_ch_combo.addItem(str(ch), ch)
        self._2g_bw_label = QLabel(tr("cap_bandwidth"))
        self._2g_bw_combo = QComboBox()
        for bw in _BANDWIDTHS:
            self._2g_bw_combo.addItem(bw, bw)
        row_2g = QHBoxLayout()
        row_2g.addWidget(self._2g_cb)
        row_2g.addWidget(self._2g_ch_label)
        row_2g.addWidget(self._2g_ch_combo)
        row_2g.addWidget(self._2g_bw_label)
        row_2g.addWidget(self._2g_bw_combo)
        row_2g.addStretch()
        cfg_layout.addLayout(row_2g)

        # 5G row
        self._5g_cb = QCheckBox(tr("cap_5g"))
        self._5g_cb.setChecked(True)
        self._5g_ch_label = QLabel(tr("cap_channel"))
        self._5g_ch_combo = QComboBox()
        for ch in _CHANNELS_5G:
            self._5g_ch_combo.addItem(str(ch), ch)
        self._5g_bw_label = QLabel(tr("cap_bandwidth"))
        self._5g_bw_combo = QComboBox()
        for bw in _BANDWIDTHS:
            self._5g_bw_combo.addItem(bw, bw)
        self._5g_bw_combo.setCurrentText("80MHz")
        row_5g = QHBoxLayout()
        row_5g.addWidget(self._5g_cb)
        row_5g.addWidget(self._5g_ch_label)
        row_5g.addWidget(self._5g_ch_combo)
        row_5g.addWidget(self._5g_bw_label)
        row_5g.addWidget(self._5g_bw_combo)
        row_5g.addStretch()
        cfg_layout.addLayout(row_5g)

        # Save path row
        self._save_label = QLabel(tr("cap_save_path"))
        self._save_input = QLineEdit("/tmp")
        self._browse_btn = QPushButton(tr("cap_browse"))
        self._browse_btn.clicked.connect(self._on_browse)
        row_path = QHBoxLayout()
        row_path.addWidget(self._save_label)
        row_path.addWidget(self._save_input, stretch=1)
        row_path.addWidget(self._browse_btn)
        cfg_layout.addLayout(row_path)

        layout.addWidget(self._config_group)

        # Buttons row (outside config group)
        self._start_btn = QPushButton(tr("cap_start"))
        self._start_btn.clicked.connect(self._on_start)
        self._stop_btn = QPushButton(tr("cap_stop"))
        self._stop_btn.setEnabled(False)
        self._stop_btn.clicked.connect(self._on_stop_all)
        row_btns = QHBoxLayout()
        row_btns.addWidget(self._start_btn)
        row_btns.addWidget(self._stop_btn)
        row_btns.addStretch()
        layout.addLayout(row_btns)

        # ── Capture Status ──
        self._status_group = QGroupBox(tr("cap_status"))
        status_layout = QVBoxLayout(self._status_group)
        self._table = QTableWidget(0, 5)
        self._table.verticalHeader().setVisible(False)
        self._table.setHorizontalHeaderLabels(
            [
                tr("cap_col_iface"),
                tr("cap_col_state"),
                tr("cap_col_channel"),
                tr("cap_col_packets"),
                tr("cap_col_size"),
            ]
        )
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.cellDoubleClicked.connect(self._on_row_double_clicked)
        status_layout.addWidget(self._table)
        layout.addWidget(self._status_group)

    # ── Public API ──

    def set_radios(self, radios: list[RadioInfo]) -> None:
        """Pre-select channel combos from current AP config."""
        for r in radios:
            if r.band == "2g":
                idx = self._2g_ch_combo.findData(r.channel)
                if idx >= 0:
                    self._2g_ch_combo.setCurrentIndex(idx)
            elif r.band == "5g":
                idx = self._5g_ch_combo.findData(r.channel)
                if idx >= 0:
                    self._5g_ch_combo.setCurrentIndex(idx)

    def get_config(self) -> dict:
        """Return the current capture configuration."""
        return {
            "2g": self._2g_cb.isChecked(),
            "5g": self._5g_cb.isChecked(),
            "2g_channel": self._2g_ch_combo.currentData(),
            "2g_bw": self._2g_bw_combo.currentData(),
            "5g_channel": self._5g_ch_combo.currentData(),
            "5g_bw": self._5g_bw_combo.currentData(),
            "save_dir": self._save_input.text().strip() or "/tmp",
        }

    def update_stats(self, iface: str, state: str, packets: int, size_bytes: int) -> None:
        """Update or insert a row in the status table."""
        row = -1
        for r in range(self._table.rowCount()):
            item = self._table.item(r, 0)
            if item and item.text() == iface:
                row = r
                break
        if row == -1:
            row = self._table.rowCount()
            self._table.insertRow(row)

        cap_key = f"cap_{state}"
        known_states = ("cap_capturing", "cap_stopped", "cap_idle")

        self._table.setItem(row, 0, QTableWidgetItem(iface))
        state_text = tr(cap_key) if cap_key in known_states else state
        self._table.setItem(row, 1, QTableWidgetItem(state_text))
        ch = self._2g_ch_combo.currentData() if "mon0" in iface else self._5g_ch_combo.currentData()
        self._table.setItem(row, 2, QTableWidgetItem(str(ch)))
        self._table.setItem(row, 3, QTableWidgetItem(str(packets)))
        self._table.setItem(row, 4, QTableWidgetItem(self._format_size(size_bytes)))

    def set_capturing(self, capturing: bool) -> None:
        """Toggle UI state between idle and capturing."""
        self._start_btn.setEnabled(not capturing)
        self._stop_btn.setEnabled(capturing)
        self._config_group.setEnabled(not capturing)

    def retranslate_ui(self) -> None:
        self._config_group.setTitle(tr("cap_config"))
        self._2g_cb.setText(tr("cap_2g"))
        self._2g_ch_label.setText(tr("cap_channel"))
        self._2g_bw_label.setText(tr("cap_bandwidth"))
        self._5g_cb.setText(tr("cap_5g"))
        self._5g_ch_label.setText(tr("cap_channel"))
        self._5g_bw_label.setText(tr("cap_bandwidth"))
        self._save_label.setText(tr("cap_save_path"))
        self._browse_btn.setText(tr("cap_browse"))
        self._start_btn.setText(tr("cap_start"))
        self._stop_btn.setText(tr("cap_stop"))
        self._status_group.setTitle(tr("cap_status"))
        self._table.setHorizontalHeaderLabels(
            [
                tr("cap_col_iface"),
                tr("cap_col_state"),
                tr("cap_col_channel"),
                tr("cap_col_packets"),
                tr("cap_col_size"),
            ]
        )

    def _on_start(self) -> None:
        self.start_capture_requested.emit(self.get_config())

    def _on_stop_all(self) -> None:
        for r in range(self._table.rowCount()):
            item = self._table.item(r, 0)
            if item:
                self.stop_capture_requested.emit(item.text())

    def _on_row_double_clicked(self, row: int, _col: int) -> None:
        item = self._table.item(row, 0)
        if item:
            self.stop_capture_requested.emit(item.text())

    def _on_browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, tr("cap_save_path"))
        if path:
            self._save_input.setText(path)

    @staticmethod
    def _format_size(size_bytes: int) -> str:
        if size_bytes <= 0:
            return "0 B"
        if size_bytes >= 1_000_000:
            return f"{size_bytes / 1_000_000:.1f} MB"
        if size_bytes >= 1_000:
            return f"{size_bytes / 1_000:.1f} KB"
        return f"{size_bytes} B"
