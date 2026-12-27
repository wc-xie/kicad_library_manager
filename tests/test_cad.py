"""Offline integration tests for vendor-style ZIP layouts, reviews and preservation."""
import os
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app.config import AppConfig
from app.gui.cad_dialog import CadDialog
from app.gui.cad_preview import planar, wireframe
from app.importer.cad import SNAP, UL, portal_url, stage_easy, stage_file
from app.importer.cad_batch import Match, apply, match_online, scan
from app.importer.component_importer import ComponentImporter
from app.importer.easyeda import parse_part, validate_name
from app.library.inventory import LibraryInventory
from app.library.library_manager import LibraryManager
from app.models.component import ComponentRecord
from app.parsers.mod_file import FootprintFile
from tests.test_easyeda import sample


SYM = '''(kicad_symbol_lib (version 20231120) (generator "Example")
(symbol "TEST-01" (property "MPN" "TEST-01") (property "Package" "SOT-23")
(symbol "TEST-01_1_1" (pin passive line (at 1 1 0) (length 2) (number "1")))))'''
MOD = '''(footprint "Test" (pad "1" smd rect (at 0 0) (size 1 2))
(model "sample.stp" (offset (xyz 0 0 1))))'''
STEP = b"""ISO-10303-21;
#1=CARTESIAN_POINT('',(0.,0.,0.));#2=CARTESIAN_POINT('',(1.,2.,3.));
#3=VERTEX_POINT('',#1);#4=VERTEX_POINT('',#2);#5=EDGE_CURVE('',#3,#4,#6,.T.);
END-ISO-10303-21;"""


class CadTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.cfg = AppConfig(self.folder / "cfg.json")
        self.cfg.library_root = self.folder / "library"
        self.cfg.kicad_sym_lib_name = "TestLib"
        self.manager = LibraryManager(self.cfg)
        self.manager.ensure_structure()
        self.inv = LibraryInventory(self.manager)
        self.snap = self.make_zip("part.zip", {"ImportGuide.pdf": "", "part.kicad_sym": SYM,
                                  "footprints.pretty/Test.kicad_mod": MOD, "model.STP": STEP})
        self.ul = self.make_zip("ul_TEST-01.zip", {"KiCad6/how-to-import.txt": "",
                                "KiCad6/Test.kicad_sym": SYM, "KiCad6/Test.pretty/Test.kicad_mod": MOD,
                                "3D/Test.step": STEP})

    def make_zip(self, name, files):
        path = self.folder / name
        with zipfile.ZipFile(path, "w") as z:
            for key, value in files.items():
                z.writestr(key, value)
        return path

    def plan(self, path):
        name, assets, notes = stage_file(path, self.folder)
        self.assertFalse(notes)
        match = Match(name)
        match.include(assets)
        match.prepare(self.inv.scan(), auto_new=True)
        return match

    def before(self):
        return {p:p.read_bytes() for p in self.cfg.library_root.rglob("*") if p.is_file()}

    def test_official_queries(self):
        for provider, key in ((UL, "queryText"), (SNAP, "q")):
            query = "A+B (R) & #2 / 电源"
            url = urlsplit(portal_url(provider, query))
            self.assertEqual(url.scheme, "https")
            self.assertEqual(parse_qs(url.query), {key:[query]})
        for name in ("CON", "AUX.txt", "test.", "a/b", "NUL"):
            with self.assertRaises(ValueError):
                validate_name(name)

    def test_snap_add_verify_repeat(self):
        plan = self.plan(self.snap)
        self.assertTrue(plan.checked)
        self.assertTrue(planar(plan.picks["symbol"]))
        self.assertTrue(planar(plan.picks["footprint"]))
        self.assertEqual(len(wireframe(plan.picks["model"].path)), 1)
        result, = apply(self.manager, [plan])
        self.assertFalse(result.errors)
        row, = self.inv.scan()
        self.assertEqual(row.source.value, SNAP)
        self.assertEqual(row.footprint_ref, "TestLib:TEST-01")
        self.assertEqual(row.asset_sources, dict.fromkeys(plan.picks, SNAP))
        self.assertTrue(row.has_symbol and row.has_footprint and row.has_3d_model)
        self.assertTrue(self.manager.sym_lib_path.exists())
        self.assertIn("xyz 0 0 1", self.manager.get_footprint_path(row.mpn).read_text())
        self.assertTrue(list(self.manager.source_dir.glob("*.zip")))
        before = self.before()
        again = self.plan(self.ul)
        self.assertFalse(again.picks)
        apply(self.manager, [again])
        self.assertEqual(before, self.before())

    def test_ul_preserves_files_and_local_mpn(self):
        fp = self.manager.get_footprint_path("TEST-01")
        fp.write_text(MOD)
        self.manager.get_model_path("TEST-01").with_suffix(".stp").write_bytes(b"custom")
        self.manager.metadata_path.write_text('{"components":{"TEST-01":{"groups":["RF"]}}}')
        self.manager.sym_lib_path.write_text('(kicad_symbol_lib (version 20231120))')
        before = self.before()
        plan = self.plan(self.ul)
        self.assertEqual(list(plan.picks), ["symbol"])
        result, = apply(self.manager, [plan])
        self.assertFalse(result.errors)
        row, = self.inv.scan()
        self.assertEqual(row.groups, ["RF"])
        self.assertEqual(row.source.value, UL)
        for p, data in before.items():
            if p == self.manager.sym_lib_path:
                self.assertTrue(any(b.read_bytes() == data for b in (self.manager.library_root / "backups").rglob(p.name)))
            else:
                self.assertEqual(p.read_bytes(), data)

    def test_variant_conflicts_and_alternatives(self):
        plan = self.plan(self.snap)
        other = self.folder / "other.kicad_mod"
        other.write_text(MOD.replace('pad "1"', 'pad "2"'))
        plan.include(stage_file(other, self.folder)[1])
        plan.prepare([])
        self.assertNotIn("footprint", plan.picks)
        self.assertFalse(plan.checked)
        plan.picks["footprint"] = plan.options["footprint"][1]
        plan.checked = True
        result, = apply(self.manager, [plan])
        self.assertTrue(result.errors)
        self.assertFalse(self.before())

    def test_concurrent_destination_and_tamper(self):
        plan = self.plan(self.ul)
        self.manager.get_model_path(plan.target).write_bytes(b"appeared")
        result, = apply(self.manager, [plan])
        self.assertTrue(result.errors)
        self.assertEqual(self.manager.get_model_path(plan.target).read_bytes(), b"appeared")
        fresh = self.plan(self.ul)
        fresh.picks["symbol"].path.write_text("invalid")
        self.assertTrue(apply(self.manager, [fresh])[0].errors)

    def test_unsafe_zip_and_partial_bad_step(self):
        bad = self.make_zip("bad.zip", {"../test.step": STEP})
        partial = self.make_zip("part2.zip", {"part.kicad_sym": SYM, "x.stp": b"html"})
        groups, notes = scan([bad, partial], self.folder)
        self.assertEqual(len(notes), 2)
        self.assertEqual(len(groups), 1)
        self.assertEqual([a.kind for a in groups[0][1]], ["symbol"])
        stop = Event()
        stop.set()
        self.assertEqual(apply(self.manager, [self.plan(self.snap)], stop), [])
        self.assertFalse(self.before())

    def test_exact_online_and_ambiguous_skip(self):
        hit = {"model":"TEST-01", "lcsc":"C123", "package":"QFP"}
        rows = [ComponentRecord("TEST-01"), ComponentRecord("TEST-01-R")]
        stage = Mock(return_value=("TEST-01", list(self.plan(self.ul).picks.values()), []))
        groups, notes = match_online(rows, self.folder, Event(), Mock(), lambda _: [hit], stage)
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(notes), 1)
        match_online(rows, self.folder, Event(), Mock(), lambda _: [hit, hit], stage)
        stage.assert_called_once()
        name, assets, errors = stage_easy("C123", self.folder,
            fetch=lambda n: parse_part(n, sample(), {}), step=lambda _: STEP)
        self.assertEqual(name, "TEST-01")
        self.assertFalse(errors)
        self.assertEqual(len(assets), 3)

    def test_legacy_zip_call_uses_exclusive_writes(self):
        fp = self.manager.get_footprint_path("TEST-01")
        fp.write_text(MOD)
        importer = ComponentImporter(self.manager, self.cfg)
        result = importer.import_from_zip(self.snap, "TEST-01", "part.kicad_sym",
                    "footprints.pretty/Test.kicad_mod", "model.STP", archive_zip=False)
        self.assertTrue(result.success)
        self.assertFalse(result.written_mod)
        self.assertEqual(fp.read_text(), MOD)
        self.assertFalse(list(self.manager.source_dir.iterdir()))

    def test_gui_watch_batch_preview_and_apply(self):
        app = QApplication.instance() or QApplication([])
        dialog = CadDialog(self.manager, [])
        self.addCleanup(dialog.reject)
        dialog.show()
        def settle():
            end = time.monotonic()+10
            while dialog.job and time.monotonic() < end:
                app.processEvents()
                time.sleep(.01)
            self.assertIsNone(dialog.job)
        dialog.downloads = self.folder / "downloads"
        dialog.downloads.mkdir()
        dialog.watch.setChecked(True)
        (dialog.downloads / "new.zip").write_bytes(self.ul.read_bytes())
        dialog.poll()
        dialog.poll()
        settle()
        self.assertEqual(len(dialog.matches), 1)
        self.assertFalse(dialog.apply_btn.isEnabled())
        dialog.review.item(0,0).setCheckState(Qt.CheckState.Checked)
        self.assertTrue(dialog.apply_btn.isEnabled())
        self.assertFalse(self.before())
        dialog.apply_btn.click()
        settle()
        self.assertIn("1 updated", dialog.summary)
        dialog.query.setText("A+B")
        with patch("app.gui.cad_dialog.QDesktopServices.openUrl", return_value=True) as op:
            dialog.open_provider(UL)
            self.assertIn(b"A%2BB", bytes(op.call_args.args[0].toEncoded()))
