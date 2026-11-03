"""Scan & associate panel: radio select, scan results, VIF creation."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bpi_vif_manager.gui.i18n import tr
from bpi_vif_manager.models import ApInfo, RadioInfo


class ScanPanel(QWidget):
    """Right panel: scan APs and initiate VIF association."""

    scan_requested = Signal(str)  # radio_name
    vif_create_requested = Signal(int, str, str, str, str, str, int)
    # index, radio_name, ssid, bssid, encryption, key, count

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)

        # Radio selector
        radio_row = QHBoxLayout()
        self._radio_label = QLabel(tr("radio"))
        radio_row.addWidget(self._radio_label)
        self._radio_combo = QComboBox()
        radio_row.addWidget(self._radio_combo)
        self._scan_btn = QPushButton(tr("scan"))
        self._scan_btn.clicked.connect(self._on_scan)
        radio_row.addWidget(self._scan_btn)
        layout.addLayout(radio_row)

        # Scan results table
        self._table = QTableWidget(0, 5)
        self._table.verticalHeader().setVisible(False)
        self._table.setHorizontalHeaderLabels(
            [
                tr("table_header_ssid"),
                tr("table_header_bssid"),
                tr("table_header_ch"),
                tr("table_header_signal"),
                tr("table_header_encryption"),
            ]
        )
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.setSortingEnabled(True)
        self._table.currentCellChanged.connect(self._on_selection_changed)
        layout.addWidget(self._table, stretch=1)

        # Association config
        self._assoc_group = QGroupBox(tr("associate"))
        assoc_layout = QHBoxLayout(self._assoc_group)
        self._enc_label = QLabel(tr("encryption_label"))
        assoc_layout.addWidget(self._enc_label)
        self._enc_combo = QComboBox()
        _enc_options = [
            ("Open", "none"),
            ("WEP", "wep"),
            ("WPA-PSK", "psk"),
            ("WPA2-PSK", "psk2"),
            ("WPA/WPA2-PSK", "psk-mixed"),
            ("WPA3-SAE", "sae"),
            ("WPA2/WPA3-SAE", "sae-mixed"),
        ]
        for label, uci_val in _enc_options:
            self._enc_combo.addItem(label, uci_val)
        assoc_layout.addWidget(self._enc_combo)
        self._pwd_label = QLabel(tr("password_label"))
        assoc_layout.addWidget(self._pwd_label)
        self._key_input = QLineEdit()
        self._key_input.setEchoMode(QLineEdit.EchoMode.Password)
        assoc_layout.addWidget(self._key_input)
        self._count_label = QLabel(tr("count_label"))
        assoc_layout.addWidget(self._count_label)
        self._count_spin = QSpinBox()
        self._count_spin.setMinimum(1)
        self._count_spin.setMaximum(19)
        self._count_spin.setValue(1)
        assoc_layout.addWidget(self._count_spin)
        self._assoc_btn = QPushButton(tr("create_vif_btn"))
        self._assoc_btn.clicked.connect(self._on_associate)
        assoc_layout.addWidget(self._assoc_btn)
        layout.addWidget(self._assoc_group)

        self._radios: list[RadioInfo] = []
        self._aps: list[ApInfo] = []
        self._next_vif_index = 0

    def retranslate_ui(self) -> None:
        self._radio_label.setText(tr("radio"))
        self._scan_btn.setText(tr("scan"))
        self._table.setHorizontalHeaderLabels(
            [
                tr("table_header_ssid"),
                tr("table_header_bssid"),
                tr("table_header_ch"),
                tr("table_header_signal"),
                tr("table_header_encryption"),
            ]
        )
        self._assoc_group.setTitle(tr("associate"))
        self._enc_label.setText(tr("encryption_label"))
        self._pwd_label.setText(tr("password_label"))
        self._assoc_btn.setText(tr("create_vif_btn"))

    def set_max_stas(self, max_val: int) -> None:
        """Update the maximum value for the VIF count spinner."""
        self._count_spin.setMaximum(max_val)

    def set_radios(self, radios: list[RadioInfo]) -> None:
        self._radios = radios
        self._radio_combo.clear()
        for r in radios:
            self._radio_combo.addItem(r.display_name, r.name)

    def set_scan_results(self, aps: list[ApInfo]) -> None:
        self._aps = aps
        self._table.setSortingEnabled(False)
        self._table.setRowCount(len(aps))
        for i, ap in enumerate(aps):
            ssid_item = QTableWidgetItem(ap.ssid)
            ssid_item.setData(Qt.ItemDataRole.UserRole, ap)
            self._table.setItem(i, 0, ssid_item)
            self._table.setItem(i, 1, QTableWidgetItem(ap.bssid))
            ch_item = QTableWidgetItem()
            ch_item.setData(Qt.ItemDataRole.DisplayRole, ap.channel)
            self._table.setItem(i, 2, ch_item)
            sig_item = QTableWidgetItem()
            sig_item.setData(Qt.ItemDataRole.DisplayRole, ap.signal)
            self._table.setItem(i, 3, sig_item)
            self._table.setItem(i, 4, QTableWidgetItem(ap.encryption))
        self._table.setSortingEnabled(True)

    def set_scan_enabled(self, enabled: bool) -> None:
        self._scan_btn.setEnabled(enabled)

    def _on_selection_changed(self, row: int, _col: int, _prev_row: int, _prev_col: int) -> None:
        """Auto-set encryption combo when AP selection changes."""
        if row < 0:
            return
        ssid_item = self._table.item(row, 0)
        if ssid_item is None:
            return
        ap = ssid_item.data(Qt.ItemDataRole.UserRole)
        if ap is None:
            return
        uci_enc = getattr(ap, "uci_encryption", "")
        if uci_enc:
            idx = self._enc_combo.findData(uci_enc)
            if idx >= 0:
                self._enc_combo.setCurrentIndex(idx)

    def _on_scan(self) -> None:
        radio_name = self._radio_combo.currentData()
        if radio_name:
            self.scan_requested.emit(radio_name)

    def _on_associate(self) -> None:
        row = self._table.currentRow()
        if row < 0:
            return
        ssid_item = self._table.item(row, 0)
        if ssid_item is None:
            return
        ap = ssid_item.data(Qt.ItemDataRole.UserRole)
        if ap is None:
            return
        radio_name = self._radio_combo.currentData()
        encryption = self._enc_combo.currentData() or "none"
        key = self._key_input.text()

        count = self._count_spin.value()
        self.vif_create_requested.emit(-1, radio_name, ap.ssid, ap.bssid, encryption, key, count)

    def alloc_vif_index(self) -> int:
        """Allocate the next VIF index. Called by MainWindow after concurrency check."""
        idx = self._next_vif_index
        self._next_vif_index += 1
        return idx

    def reset_vif_index(self) -> None:
        """Reset VIF index counter to 0. Called when all VIFs are deleted."""
        self._next_vif_index = 0

    def get_selected_radio(self) -> str:
        return self._radio_combo.currentData() or ""
