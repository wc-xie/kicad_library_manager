"""Batch regression tests. No network or user library writes."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from app.config import AppConfig
from app.gui.batch_dialog import BatchDialog
from app.gui.main_window import MainWindow
from app.importer.batch_update import Options, apply_batch, preview
from app.importer.easyeda import parse_part
from app.library.inventory import LibraryInventory
from app.library.library_manager import LibraryManager
from app.models.component import ComponentRecord
from app.parsers.mod_file import FootprintFile
from app.parsers.sym_file import SymbolDefinition
from app.parsers.sexp import Q
from tests.test_easyeda import sample


class BatchTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.cfg = AppConfig(self.root / "empty.json")
        self.cfg.library_root = self.root
        self.cfg.kicad_sym_lib_name = "Demo"
        self.manager = LibraryManager(self.cfg)
        self.manager.ensure_structure()
        self.inventory = LibraryInventory(self.manager)
        self.name = "TEST-01"
        self.fp = self.manager.get_footprint_path(self.name)
        self.step = self.manager.get_model_path(self.name)
        self.part = parse_part("C123", sample(), {"category": "Chip Resistors", "datasheet": "https://example.org/r.pdf"})
        meta = self.manager.get_metadata()
        meta.components[self.name] = {"easyeda": {"number": "C123"}, "groups": ["Other"]}
        meta.set_projects_for(self.name, [meta.add_project("Local")])
        meta.save()
        self.lookup = Mock(return_value=self.part)
        self.download = Mock(return_value=b"ISO-10303-21;\nEND-ISO-10303-21;")

    def files(self):
        return {f.relative_to(self.root): f.read_bytes() for f in self.root.rglob("*") if f.is_file()}

    def check(self, options=Options()):
        return preview(self.inventory.scan(), options, fetch=self.lookup)

    def apply(self, plans):
        return apply_batch(self.manager, plans, step_fetch=self.download)

    def test_create_complete_set_and_repeat_without_writes(self):
        original = self.files()
        plans = self.check()
        self.assertEqual(self.files(), original)
        result, = self.apply(plans)
        self.assertFalse(result.errors)
        self.assertIn("symbol", result.added)
        self.assertEqual(FootprintFile.load(self.fp).get_model_path(), self.manager.build_model_ref(self.name))
        self.assertFalse(self.manager.sym_lib_path.exists())
        library = self.manager.symbol_owner(self.name)
        self.assertEqual(library.get_symbol(self.name).get_property("Footprint"), "Demo:TEST-01")
        self.assertTrue(self.manager.has_symbol(self.name))
        self.assertEqual(self.manager.metadata_path.read_bytes(), original[Path("metadata.json")])
        row, = self.inventory.scan()
        self.assertEqual(row.category, "Passives")
        self.assertEqual(row.groups, ["Other"])
        self.assertEqual(row.projects, ["Local"])
        written = self.files()
        self.lookup.reset_mock()
        self.apply(self.check())
        self.lookup.assert_not_called()
        self.assertEqual(self.files(), written)

    def test_existing_library_fields_and_assets_are_immutable(self):
        lib = self.manager.get_sym_library()
        sym = SymbolDefinition(["symbol", Q(self.name)])
        sym.set_property("MF", "Local Brand")
        sym.set_property("LCSC", "C123")
        sym.set_property("Description", "~")
        sym.set_footprint_ref("Demo", "OtherName")
        lib.merge_symbol(sym)
        lib.save()
        other = self.manager.get_footprint_path("OtherName")
        other.write_text('(footprint "OtherName")')
        self.step.with_suffix(".stp").write_bytes(b"Manual 3D")
        original = self.files()
        self.apply(self.check())
        for f, data in original.items():
            self.assertEqual((self.root / f).read_bytes(), data)
        self.assertFalse(self.fp.exists() or self.step.exists())
        self.download.assert_not_called()
        row = next(r for r in self.inventory.scan() if r.mpn == self.name)
        self.assertEqual(row.manufacturer, "Local Brand")
        self.assertEqual(row.description, self.part.description)
        self.assertEqual(row.datasheet, self.part.datasheet)
        self.assertTrue(row.has_footprint)

    def test_no_overwrite_even_if_destination_appears_during_download(self):
        plans = self.check()
        def arrived(_):
            self.step.write_bytes(b"Externally created")
            return b"New STEP"
        self.download.side_effect = arrived
        result, = self.apply(plans)
        self.assertEqual(self.step.read_bytes(), b"Externally created")
        self.assertTrue(result.errors)
        self.assertNotIn("model", result.added)

    def test_missing_number_invalid_number_duplicate_and_error_isolation(self):
        rows = [ComponentRecord("Alias" + str(i), jlc_no=n) for i, n in
                enumerate(("", "invalid", "123", " c123 ", "C124"))]
        plans = preview(rows, fetch=self.lookup)
        self.assertEqual(self.lookup.call_count, 2)
        self.assertFalse(plans[0].changes)
        self.assertTrue(plans[1].error)
        self.assertTrue(plans[2].changes and plans[3].changes)
        self.assertTrue(plans[4].error)

    def test_network_error_isolated_and_cancellation(self):
        rows = [ComponentRecord("A", jlc_no="C123"), ComponentRecord("B", jlc_no="C124")]
        def query(number):
            if number == "C124":
                raise TimeoutError("Service unavailable")
            return self.part
        plans = preview(rows, fetch=query)
        self.assertTrue(plans[0].changes)
        self.assertIn("unavailable", plans[1].error)
        stop = Event()
        stop.set()
        self.assertEqual(apply_batch(self.manager, self.check(), stop=stop), [])
        self.assertFalse(self.fp.exists())

    def test_stale_id_is_rejected(self):
        plans = self.check()
        meta = self.manager.get_metadata()
        meta.components[self.name]["easyeda"]["number"] = "C987"
        meta.save()
        before = self.files()
        result, = self.apply(plans)
        self.assertTrue(result.errors)
        self.assertEqual(self.files(), before)

    def test_step_failure_still_allows_valid_symbol_and_footprint(self):
        self.download.side_effect = TimeoutError("STEP failed")
        result, = self.apply(self.check())
        self.assertIn("symbol", result.added)
        self.assertTrue(result.errors)
        self.assertFalse(self.step.exists())
        self.assertIsNone(FootprintFile.load(self.fp).get_model_path())
        self.assertEqual(self.check()[0].assets, ["model"])

    def test_footprint_number_and_disabled_options(self):
        fp = self.manager.get_footprint_path("Standalone")
        fp.write_text('(module "Standalone" (property "LCSC Part" "C123"))')
        plans = self.check(Options(symbol=True, footprint=False, info=False, model=False, category=False))
        self.assertTrue(all(plan.changes == ["symbol"] for plan in plans))
        self.apply(plans)
        self.assertTrue(self.manager.has_symbol("Standalone"))
        self.assertFalse(self.fp.exists() or self.step.exists())
        self.assertEqual(len(self.manager.supplements()), 1)

    def test_bad_names_and_symlinks(self):
        self.assertTrue(preview([ComponentRecord("../Outside", jlc_no="C123")], fetch=self.lookup)[0].error)
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        self.manager.models_dir.rmdir()
        self.manager.models_dir.symlink_to(outside.name, target_is_directory=True)
        result, = self.apply(self.check())
        self.assertTrue(result.errors)
        self.assertEqual(list(Path(outside.name).iterdir()), [])

    def test_incomplete_cloud_sync_blocks_writes(self):
        plans = self.check()
        self.manager.updates_dir.mkdir(parents=True)
        for filename in ("batch-truncated.json", "EasyEDA-truncated.kicad_sym"):
            path = self.manager.updates_dir / filename
            path.write_text("")
            before = self.files()
            with self.assertRaises(ValueError):
                self.apply(plans)
            self.assertEqual(self.files(), before)
            path.unlink()

    def test_numeric_metadata_and_info_only(self):
        meta = self.manager.get_metadata()
        meta.components[self.name]["easyeda"]["number"] = 123
        meta.save()
        plans = self.check(Options(category=False, symbol=False, footprint=False, model=False))
        self.lookup.assert_called_once_with("C123")
        self.assertTrue(plans[0].details)
        self.assertNotIn("catalog", plans[0].details)
        self.apply(plans)
        row, = self.inventory.scan()
        self.assertEqual(row.datasheet, self.part.datasheet)
        self.assertFalse(row.has_symbol or row.has_footprint or row.has_3d_model)

    def test_ui_preview_select_apply_filter(self):
        app = QApplication.instance() or QApplication([])
        window = MainWindow(self.cfg)
        self.addCleanup(window.close)
        dialog = BatchDialog(self.manager, self.inventory.scan(), window)
        dialog.show()
        def settle():
            end = time.monotonic() + 8
            while dialog.worker and time.monotonic() < end:
                app.processEvents()
                time.sleep(.01)
            self.assertIsNone(dialog.worker)
        dialog.checks["model"].setChecked(False)
        with patch("app.gui.batch_dialog.preview", side_effect=lambda *a, **k: preview(*a, fetch=self.lookup, **k)):
            dialog.preview_btn.click()
            settle()
        self.assertTrue(dialog.apply_btn.isEnabled(), dialog.status.text())
        dialog.toggle.click()
        self.assertFalse(dialog.apply_btn.isEnabled())
        dialog.toggle.click()
        dialog.apply_btn.click()
        settle()
        self.assertIn("1 component updated", dialog.summary)
        dialog.close()
        window._refresh_table()
        window._on_sidebar_filter("category", "Passives")
        self.assertEqual(window._table.model().rowCount(), 1)
        window._on_sidebar_filter("category", "Memory")
        self.assertEqual(window._table.model().rowCount(), 0)
