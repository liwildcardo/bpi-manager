"""Virtual wired clients panel: count/VLAN creation and status table."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bpi_vif_manager.gui.i18n import tr
from bpi_vif_manager.models import WiredClientStatus

_GREEN = QColor("green")
_ORANGE = QColor("orange")
_RED = QColor("red")

# Column indices
_COL_MAC = 0
_COL_VLAN = 1
_COL_IP = 2
_COL_STATUS = 3


class WiredPanel(QWidget):
    """Panel for creating virtual wired clients and showing their status."""

    create_requested = Signal(int, str)  # count, raw VLAN text (validated by MainWindow)
    delete_requested = Signal(int)  # wired client index
    delete_all_requested = Signal()
    refresh_requested = Signal()
    interval_changed = Signal(int)  # status refresh interval in seconds

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)

        self._group = QGroupBox(tr("wired_group"))
        group_layout = QVBoxLayout(self._group)

        # Create area
        create_row = QHBoxLayout()
        self._count_label = QLabel(tr("wired_count"))
        create_row.addWidget(self._count_label)
        self._count_spin = QSpinBox()
        self._count_spin.setRange(1, 999)
        self._count_spin.setValue(1)
        create_row.addWidget(self._count_spin)
        self._vlan_label = QLabel(tr("wired_vlan"))
        create_row.addWidget(self._vlan_label)
        self._vlan_input = QLineEdit()
        self._vlan_input.setPlaceholderText(tr("wired_vlan_placeholder"))
        self._vlan_input.setMaximumWidth(200)
        create_row.addWidget(self._vlan_input)
        self._create_btn = QPushButton(tr("wired_create_btn"))
        self._create_btn.clicked.connect(self._on_create)
        create_row.addWidget(self._create_btn)
        create_row.addStretch()
        group_layout.addLayout(create_row)

        # Status table
        self._table = QTableWidget(0, 4)
        self._table.verticalHeader().setVisible(False)
        self._table.setHorizontalHeaderLabels(
            [
                tr("client_mac"),
                tr("wired_vlan_col"),
                tr("client_ip"),
                tr("client_status"),
            ]
        )
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._apply_column_widths()
        group_layout.addWidget(self._table)

        # Button row + refresh interval
        btn_row = QHBoxLayout()
        self._delete_btn = QPushButton(tr("delete_selected"))
        self._delete_btn.clicked.connect(self._on_delete)
        btn_row.addWidget(self._delete_btn)
        self._delete_all_btn = QPushButton(tr("delete_all"))
        self._delete_all_btn.clicked.connect(self.delete_all_requested)
        btn_row.addWidget(self._delete_all_btn)
        self._refresh_btn = QPushButton(tr("refresh"))
        self._refresh_btn.clicked.connect(self.refresh_requested)
        btn_row.addWidget(self._refresh_btn)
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
        layout.addStretch()

        scroll.setWidget(content)
        outer.addWidget(scroll)

        self.set_enabled(False)

    def _apply_column_widths(self) -> None:
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(_COL_IP, QHeaderView.ResizeMode.Stretch)
        self._table.setColumnWidth(_COL_MAC, 150)
        self._table.setColumnWidth(_COL_VLAN, 80)
        self._table.setColumnWidth(_COL_STATUS, 90)

    def retranslate_ui(self) -> None:
        self._group.setTitle(tr("wired_group"))
        self._count_label.setText(tr("wired_count"))
        self._vlan_label.setText(tr("wired_vlan"))
        self._vlan_input.setPlaceholderText(tr("wired_vlan_placeholder"))
        self._create_btn.setText(tr("wired_create_btn"))
        self._table.setHorizontalHeaderLabels(
            [
                tr("client_mac"),
                tr("wired_vlan_col"),
                tr("client_ip"),
                tr("client_status"),
            ]
        )
        self._delete_btn.setText(tr("delete_selected"))
        self._delete_all_btn.setText(tr("delete_all"))
        self._refresh_btn.setText(tr("refresh"))
        self._interval_label.setText(tr("refresh_interval"))

    def update_clients(self, statuses: list[WiredClientStatus]) -> None:
        """Update the wired client table from status list."""
        self._table.setRowCount(0)
        self._table.setRowCount(len(statuses))
        for i, s in enumerate(statuses):
            mac_item = QTableWidgetItem(s.macaddr)
            mac_item.setData(Qt.ItemDataRole.UserRole, s.index)
            self._table.setItem(i, _COL_MAC, mac_item)

            vlan_text = str(s.vlan_id) if s.vlan_id is not None else "—"
            self._table.setItem(i, _COL_VLAN, QTableWidgetItem(vlan_text))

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

    def _on_create(self) -> None:
        self.create_requested.emit(self._count_spin.value(), self._vlan_input.text())

    def _on_delete(self) -> None:
        row = self._table.currentRow()
        if row < 0:
            return
        # Wired index is not shown in the table; store it as UserRole on the MAC cell
        mac_item = self._table.item(row, _COL_MAC)
        if mac_item:
            wired_index = mac_item.data(Qt.ItemDataRole.UserRole)
            if wired_index is not None:
                self.delete_requested.emit(int(wired_index))

    def set_enabled(self, enabled: bool) -> None:
        """Enable or disable create/delete buttons with the connection state."""
        self._create_btn.setEnabled(enabled)
        self._delete_btn.setEnabled(enabled)
        self._delete_all_btn.setEnabled(enabled)
