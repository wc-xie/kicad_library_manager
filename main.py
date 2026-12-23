"""
KiCad Library Manager — entry point.
"""
import sys

from app import __version__
from PySide6.QtWidgets import QApplication

from app.config import AppConfig
from app.gui.main_window import MainWindow


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("KiCad Library Manager")
    app.setOrganizationName("KiCad Library Manager")
    app.setApplicationVersion(__version__)
    # AA_UseHighDpiPixmaps is the default in Qt6 — no need to set it

    if "--smoke-test" in sys.argv:
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from app.gui.cad_dialog import CadDialog
        from app.importer.easyeda import _converter
        with TemporaryDirectory() as tmp:
            config = AppConfig(Path(tmp) / "test.json")
            config.library_root = Path(tmp)
            window = MainWindow(config)
            dialog = CadDialog(window._manager, window._records)
            dialog.show()
            app.processEvents()
            _converter()
            dialog.reject()
            window.close()
            with (Path.cwd() / "smoke-ok.txt").open("x") as output:
                output.write(__version__)
        return

    config = AppConfig()
    window = MainWindow(config)
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
