"""Application entry point."""

import sys

from PySide6.QtWidgets import QApplication

from bpi_vif_manager.gui.main_window import MainWindow


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("BPi VIF Manager")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
