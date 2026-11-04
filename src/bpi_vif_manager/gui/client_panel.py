"""Client status panel showing virtual client details with delete controls."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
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
from bpi_vif_manager.models import VifStatus

_GREEN = QColor("green")
_ORANGE = QColor("orange")
_RED = QColor("red")

_BAND_MAP = {"2g": "2.4GHz", "5g": "5GHz", "6g": "6GHz"}

# Column indices
_COL_MAC = 0
_COL_BAND = 1
_COL_IP = 2
_COL_STATUS = 3


class ClientPanel(QWidget):
    """Panel displaying virtual client status: MAC, band, IP, status + delete controls."""

    vif_delete_requested = Signal(int)  # vif_index
    vif_delete_all_requested = Signal()
    interval_changed = Signal(int)  # status refresh interval in seconds
    refresh_requested = Signal()  # re-discover clients from the device

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)

        self._group = QGroupBox(tr("virtual_clients"))
        group_layout = QVBoxLayout(self._group)

        self._table = QTableWidget(0, 4)
        self._table.verticalHeader().setVisible(False)
        self._table.setHorizontalHeaderLabels(
            [
                tr("client_mac"),
                tr("client_band"),
                tr("client_ip"),
                tr("client_status"),
            ]
        )
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._apply_column_widths()
        group_layout.addWidget(self._table)

        btn_row = QHBoxLayout()
        self._delete_btn = QPushButton(tr("delete_selected"))
        self._delete_btn.clicked.connect(self._on_delete)
        btn_row.addWidget(self._delete_btn)
        self._delete_all_btn = QPushButton(tr("delete_all"))
        self._delete_all_btn.clicked.connect(self.vif_delete_all_requested)
        btn_row.addWidget(self._delete_all_btn)
        self._refresh_clients_btn = QPushButton(tr("refresh"))
        self._refresh_clients_btn.clicked.connect(self.refresh_requested)
        btn_row.addWidget(self._refresh_clients_btn)
        btn_row.addStretch()
        self._interval_label = QLabel(tr("refresh_interval"))
        btn_row.addWidget(self._interval_label)
        self._interval_spin = QSpinBox()
        self._interval_spin.setRange(2, 300)
        self._interval_spin.setValue(10)
        self._interval_spin.setSuffix(" s")
        self._interval_spin.valueChanged.connect(self.interval_changed)
        btn_row.addWidget(self._interval_spin)
        group_layout.addLayout(btn_row)

        layout.addWidget(self._group)

    def _apply_column_widths(self) -> None:
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(_COL_IP, QHeaderView.ResizeMode.Stretch)
        self._table.setColumnWidth(_COL_MAC, 150)
        self._table.setColumnWidth(_COL_BAND, 80)
        self._table.setColumnWidth(_COL_STATUS, 90)

    def retranslate_ui(self) -> None:
        self._group.setTitle(tr("virtual_clients"))
        self._table.setHorizontalHeaderLabels(
            [
                tr("client_mac"),
                tr("client_band"),
                tr("client_ip"),
                tr("client_status"),
            ]
        )
        self._delete_btn.setText(tr("delete_selected"))
        self._delete_all_btn.setText(tr("delete_all"))
        self._refresh_clients_btn.setText(tr("refresh"))
        self._interval_label.setText(tr("refresh_interval"))

    def update_clients(self, statuses: list[VifStatus]) -> None:
        """Update the client table from VIF status list."""
        self._table.setRowCount(0)
        self._table.setRowCount(len(statuses))
        for i, s in enumerate(statuses):
            mac_item = QTableWidgetItem(s.macaddr)
            mac_item.setData(Qt.ItemDataRole.UserRole, s.index)
            self._table.setItem(i, _COL_MAC, mac_item)

            band_label = _BAND_MAP.get(s.band, s.band)
            self._table.setItem(i, _COL_BAND, QTableWidgetItem(band_label))

            self._table.setItem(i, _COL_IP, QTableWidgetItem(s.ip_address or "—"))

            if s.ip_address:
                label = tr("status_online")
                color = _GREEN
            elif s.state == "offline":
                label = tr("status_offline")
                color = _ORANGE
            else:
                label = tr("status_disconnect")
                color = _RED
            status_item = QTableWidgetItem(label)
            status_item.setForeground(color)
            self._table.setItem(i, _COL_STATUS, status_item)

    def _on_delete(self) -> None:
        row = self._table.currentRow()
        if row < 0:
            return
        # VIF index is not shown in the table; store it as UserRole on the MAC cell
        mac_item = self._table.item(row, _COL_MAC)
        if mac_item:
            vif_index = mac_item.data(Qt.ItemDataRole.UserRole)
            if vif_index is not None:
                self.vif_delete_requested.emit(int(vif_index))

    def set_delete_enabled(self, enabled: bool) -> None:
        self._delete_btn.setEnabled(enabled)
