"""Connection bar: host, password, connect/disconnect."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)

from bpi_vif_manager.gui.i18n import tr


class ConnectionBar(QWidget):
    """Top bar for BPi connection settings."""

    connect_clicked = Signal(str, str, str)  # host, username, password
    disconnect_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._connected = False
        self._conn_info = ""
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)

        self._addr_label = QLabel(tr("bpi_address"))
        layout.addWidget(self._addr_label)
        self._host_input = QLineEdit("192.168.1.1")
        self._host_input.setMaximumWidth(200)
        layout.addWidget(self._host_input)

        self._username_label = QLabel(tr("username"))
        layout.addWidget(self._username_label)
        self._username_input = QLineEdit("root")
        self._username_input.setMaximumWidth(120)
        layout.addWidget(self._username_input)

        self._pwd_label = QLabel(tr("password"))
        layout.addWidget(self._pwd_label)
        self._password_input = QLineEdit()
        self._password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._password_input.setMaximumWidth(200)
        layout.addWidget(self._password_input)

        self._connect_btn = QPushButton(tr("connect"))
        self._connect_btn.clicked.connect(self._on_connect)
        layout.addWidget(self._connect_btn)

        self._disconnect_btn = QPushButton(tr("disconnect"))
        self._disconnect_btn.setEnabled(False)
        self._disconnect_btn.clicked.connect(self.disconnect_clicked)
        layout.addWidget(self._disconnect_btn)

        self._status_label = QLabel(tr("disconnected"))
        layout.addWidget(self._status_label)
        layout.addStretch()

    def retranslate_ui(self) -> None:
        self._addr_label.setText(tr("bpi_address"))
        self._username_label.setText(tr("username"))
        self._pwd_label.setText(tr("password"))
        self._connect_btn.setText(tr("connect"))
        self._disconnect_btn.setText(tr("disconnect"))
        self._render_status()

    def _on_connect(self) -> None:
        host = self._host_input.text().strip()
        username = self._username_input.text().strip() or "root"
        password = self._password_input.text()
        if host:
            self.connect_clicked.emit(host, username, password)

    def set_connected(self, connected: bool, info: str = "") -> None:
        self._connected = connected
        self._conn_info = info
        self._connect_btn.setEnabled(not connected)
        self._disconnect_btn.setEnabled(connected)
        self._host_input.setEnabled(not connected)
        self._username_input.setEnabled(not connected)
        self._password_input.setEnabled(not connected)
        self._render_status()

    def _render_status(self) -> None:
        """Render the status label from the remembered connection state."""
        if self._connected:
            self._status_label.setText(f"{tr('connected')} {self._conn_info}")
            self._status_label.setStyleSheet("color: green;")
        else:
            self._status_label.setText(tr("disconnected"))
            self._status_label.setStyleSheet("color: red;")

    def clear_password(self) -> None:
        self._password_input.clear()

    def get_host(self) -> str:
        """Return the current host value."""
        return self._host_input.text().strip()

    def set_host(self, host: str) -> None:
        """Update the host input value (e.g., after the BPi address changes)."""
        self._host_input.setText(host)

    def get_password(self) -> str:
        """Return the current password value."""
        return self._password_input.text()

    def get_username(self) -> str:
        """Return the current username value (default 'root')."""
        return self._username_input.text().strip() or "root"
