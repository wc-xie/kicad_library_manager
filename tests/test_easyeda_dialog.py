import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from app.config import AppConfig
from app.gui.easyeda_dialog import EasyedaDialog
from app.gui.main_window import MainWindow
from app.importer.easyeda import parse_part
from app.importer.easyeda_importer import ImportChoices, import_part
from tests.test_easyeda import sample


class DialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        cfg = AppConfig(Path(temp.name) / "config.json")
        cfg.library_root = Path(temp.name)
        self.window = MainWindow(cfg)
        self.addCleanup(self.window.close)
        self.part = parse_part("C123", sample(), {})

    def settle(self, dialog):
        timeout = time.monotonic() + 5
        while dialog.task and time.monotonic() < timeout:
            QTest.qWait(20)
        self.assertIsNone(dialog.task)

    def test_search_preview_save_and_reset(self):
        dialog = EasyedaDialog(self.window._manager, [], parent=self.window)
        dialog.show()
        dialog.number.setText("123")
        with patch("app.gui.easyeda_dialog.lookup", return_value=self.part) as fetch:
            QTest.keyClick(dialog.number, Qt.Key.Key_Return)
            self.settle(dialog)
            fetch.assert_called_once_with("C123")
        self.assertFalse(dialog.symbol_view.pixmap().isNull())
        self.assertTrue(dialog.symbol.isChecked() and dialog.fp.isChecked())
        dialog.number.setText("C124")
        self.assertFalse(dialog.save.isVisible())
        self.assertIsNone(dialog.part)
        with patch("app.gui.easyeda_dialog.lookup", return_value=self.part):
            dialog.number.setText("C123")
            dialog.find.click()
            self.settle(dialog)
        dialog.model.setChecked(False)
        dialog.save.click()
        self.settle(dialog)
        self.assertTrue(dialog.result(), dialog.status.text())
        self.window._refresh_table()
        self.window._table.select_component("TEST-01")
        rec = self.window._table.selected_record()
        self.assertEqual(rec.jlc_no, "C123")
        self.assertFalse(rec.has_3d_model)

    def test_existing_component_defaults_to_info_only(self):
        manager = self.window._manager
        import_part(manager, self.part, "Alias", ImportChoices(symbol=True, footprint=True))
        self.window._refresh_table()
        before = manager.get_footprint_path("Alias").read_bytes()
        dialog = EasyedaDialog(manager, self.window._records, self.window._records[0], parent=self.window)
        with patch("app.gui.easyeda_dialog.lookup", return_value=self.part):
            dialog.show()
            self.app.processEvents()
            self.settle(dialog)
        self.assertTrue(dialog.info.isChecked())
        self.assertFalse(any(c.isChecked() for c in (dialog.symbol, dialog.fp, dialog.model)))
        self.assertEqual(dialog.name.text(), "Alias")
        QTimer.singleShot(10, lambda: self.app.activeModalWidget().button(QMessageBox.StandardButton.Save).click())
        dialog.save.click()
        self.settle(dialog)
        self.assertTrue(dialog.result(), dialog.status.text())
        self.assertEqual(before, manager.get_footprint_path("Alias").read_bytes())
