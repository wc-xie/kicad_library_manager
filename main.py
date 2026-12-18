"""
KiCad Library Manager — entry point.
"""
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app.config import AppConfig
from app.gui.main_window import MainWindow


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("KiCad Library Manager")
    app.setOrganizationName("KiCad Library Manager")
    # AA_UseHighDpiPixmaps is the default in Qt6 — no need to set it

    config = AppConfig()
    window = MainWindow(config)
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
