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
_COL_CHECK = 0
_COL_MAC = 1
_COL_BAND = 2
_COL_IP = 3
_COL_STATUS = 4


class ClientPanel(QWidget):
    """Panel displaying virtual client status: MAC, band, IP, status + delete controls."""

    vif_delete_requested = Signal(list)  # checked vif_index values
    vif_delete_all_requested = Signal()
    vif_reconnect_requested = Signal(list)  # checked vif_index values
    interval_changed = Signal(int)  # status refresh interval in seconds
    refresh_requested = Signal()  # re-discover clients from the device

    def __init__(self, parent=None):
        super().__init__(parent)
        self._checked_indices: set[int] = set()
        layout = QVBoxLayout(self)

        self._group = QGroupBox(tr("virtual_clients"))
        group_layout = QVBoxLayout(self._group)

        self._table = QTableWidget(0, 5)
        self._table.verticalHeader().setVisible(False)
        self._table.setHorizontalHeaderLabels(
            [
                tr("client_select"),
                tr("client_mac"),
                tr("client_band"),
                tr("client_ip"),
                tr("client_status"),
            ]
        )
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.itemChanged.connect(self._on_item_changed)
        self._apply_column_widths()
        group_layout.addWidget(self._table)

        btn_row = QHBoxLayout()
        self._delete_btn = QPushButton(tr("delete_selected"))
        self._delete_btn.clicked.connect(self._on_delete)
        btn_row.addWidget(self._delete_btn)
        self._reconnect_btn = QPushButton(tr("reconnect"))
        self._reconnect_btn.clicked.connect(self._on_reconnect)
        btn_row.addWidget(self._reconnect_btn)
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
        self._table.setColumnWidth(_COL_CHECK, 50)
        self._table.setColumnWidth(_COL_MAC, 150)
        self._table.setColumnWidth(_COL_BAND, 80)
        self._table.setColumnWidth(_COL_STATUS, 90)

    def retranslate_ui(self) -> None:
        self._group.setTitle(tr("virtual_clients"))
        self._table.setHorizontalHeaderLabels(
            [
                tr("client_select"),
                tr("client_mac"),
                tr("client_band"),
                tr("client_ip"),
                tr("client_status"),
            ]
        )
        self._delete_btn.setText(tr("delete_selected"))
        self._reconnect_btn.setText(tr("reconnect"))
        self._delete_all_btn.setText(tr("delete_all"))
        self._refresh_clients_btn.setText(tr("refresh"))
        self._interval_label.setText(tr("refresh_interval"))

    def update_clients(self, statuses: list[VifStatus]) -> None:
        """Update the client table from VIF status list.

        Checkbox state is preserved across refreshes (keyed by VIF index);
        checked indices that leave the list are forgotten.
        """
        self._checked_indices &= {s.index for s in statuses}
        self._table.blockSignals(True)
        self._table.setRowCount(0)
        self._table.setRowCount(len(statuses))
        for i, s in enumerate(statuses):
            check_item = QTableWidgetItem()
            check_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            check_item.setCheckState(
                Qt.CheckState.Checked
                if s.index in self._checked_indices
                else Qt.CheckState.Unchecked
            )
            self._table.setItem(i, _COL_CHECK, check_item)

            mac_item = QTableWidgetItem(s.macaddr)
            mac_item.setData(Qt.ItemDataRole.UserRole, s.index)
            self._table.setItem(i, _COL_MAC, mac_item)

            band_label = _BAND_MAP.get(s.band, s.band)
            self._table.setItem(i, _COL_BAND, QTableWidgetItem(band_label))

            self._table.setItem(i, _COL_IP, QTableWidgetItem(s.ip_address or "—"))

            # Three-state semantics (state is the single source of truth,
            # set by the poll worker from RF association + valid IP):
            # online = associated with IP, offline = associated without IP
            # (covers lost/not-renewed leases), disconnect = not associated.
            if s.state == "online":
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
        self._table.blockSignals(False)

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if item.column() != _COL_CHECK:
            return
        mac_item = self._table.item(item.row(), _COL_MAC)
        if not mac_item:
            return
        vif_index = mac_item.data(Qt.ItemDataRole.UserRole)
        if vif_index is None:
            return
        if item.checkState() == Qt.CheckState.Checked:
            self._checked_indices.add(int(vif_index))
        else:
            self._checked_indices.discard(int(vif_index))

    def _checked_indices_now(self) -> list[int]:
        """Read the live checkbox state from the table, in row order."""
        out: list[int] = []
        for row in range(self._table.rowCount()):
            check_item = self._table.item(row, _COL_CHECK)
            if not check_item or check_item.checkState() != Qt.CheckState.Checked:
                continue
            mac_item = self._table.item(row, _COL_MAC)
            vif_index = mac_item.data(Qt.ItemDataRole.UserRole) if mac_item else None
            if vif_index is not None:
                out.append(int(vif_index))
        return out

    def _on_delete(self) -> None:
        indices = self._checked_indices_now()
        if not indices:
            return
        self.vif_delete_requested.emit(indices)

    def _on_reconnect(self) -> None:
        indices = self._checked_indices_now()
        if not indices:
            return
        self.vif_reconnect_requested.emit(indices)

    def set_actions_enabled(self, enabled: bool) -> None:
        self._delete_btn.setEnabled(enabled)
        self._reconnect_btn.setEnabled(enabled)
