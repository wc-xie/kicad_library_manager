"""Portable defaults and compatibility with previously saved libraries."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QApplication, QLabel

from app.config import AppConfig, downloads_dir
from app.gui.migration_wizard import IntroPage
from app.gui.settings_dialog import SettingsDialog
from app.importer.migration_scanner import MigrationScanner
from app.library.library_manager import LibraryManager


class ConfigTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "config.json"

    def test_first_run_uses_system_folders_without_creating_files(self):
        locations = {
            QStandardPaths.StandardLocation.DocumentsLocation: str(self.root / "Docs"),
            QStandardPaths.StandardLocation.DownloadLocation: str(self.root / "Inbox"),
        }
        with patch.object(QStandardPaths, "writableLocation", side_effect=locations.get):
            cfg = AppConfig(self.path)
            self.assertEqual(downloads_dir(), self.root / "Inbox")
        self.assertEqual(cfg.library_root, self.root / "Docs" / "KiCad Library")
        self.assertEqual(cfg.kicad_sym_lib_name, "MyLibrary")
        self.assertEqual(cfg.path_variable_name, "KLM_ROOT")
        self.assertTrue(cfg.archive_zips)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_saved_values_and_unknown_fields_survive_round_trip(self):
        old = dict(library_root=str(self.root), kicad_sym_lib_name="Shared",
                   path_variable_name="PARTS_DIR", archive_zips=False, extra={"v": 2})
        self.path.write_text(json.dumps(old), encoding="utf-8")
        cfg = AppConfig(self.path)
        manager = LibraryManager(cfg)
        self.assertEqual(manager.sym_lib_path, self.root / "Shared.kicad_sym")
        self.assertEqual(manager.pretty_dir, self.root / "Shared.pretty")
        self.assertEqual(manager.build_model_ref("A"), "${PARTS_DIR}/3dmodels/A.step")
        self.assertFalse(cfg.archive_zips)
        dialog = SettingsDialog(cfg)
        self.assertEqual(dialog._lib_name_edit.text(), "Shared")
        self.assertEqual(dialog._var_edit.text(), "PARTS_DIR")
        cfg.save()
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), old)

    def test_partial_settings_and_missing_system_locations(self):
        self.path.write_text('{"kicad_sym_lib_name":"Existing"}', encoding="utf-8")
        with patch.object(QStandardPaths, "writableLocation", return_value=""):
            cfg = AppConfig(self.path)
            self.assertEqual(downloads_dir(), Path.home() / "Downloads")
        self.assertEqual(cfg.library_root, Path.home() / "Documents" / "KiCad Library")
        self.assertEqual(cfg.kicad_sym_lib_name, "Existing")
        self.assertEqual(cfg.path_variable_name, "KLM_ROOT")

    def test_migration_lists_configured_names_and_skips_library_folders(self):
        cfg = AppConfig(self.path)
        cfg.library_root = self.root
        cfg.kicad_sym_lib_name = "Lab&Co"
        cfg.path_variable_name = "PARTS_DIR"
        page = IntroPage([], cfg)
        notes = " ".join(label.text() for label in page.findChildren(QLabel))
        for expected in ("Lab&amp;Co.kicad_sym", "Lab&amp;Co.pretty", "PARTS_DIR"):
            self.assertIn(expected, notes)
        for folder in ("Lab&Co.pretty", "Other.PRETTY", "source", "3dmodels",
                       "EasyEDA-Updates", ".hidden", "Part"):
            (self.root / folder).mkdir()
        scanner = MigrationScanner(LibraryManager(cfg))
        with patch.object(scanner, "_scan_folder", return_value=None) as scan:
            scanner.scan()
        scan.assert_called_once_with(self.root / "Part")
