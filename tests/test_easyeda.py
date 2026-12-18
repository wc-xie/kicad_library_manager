"""Offline regression tests using the real converter with a small artificial CAD part."""
import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from app.config import AppConfig
from app.importer.easyeda import lookup, normalize_number, parse_part, validate_name
from app.importer.easyeda_importer import ImportChoices, import_part
from app.library.inventory import LibraryInventory
from app.library.library_manager import LibraryManager
from app.models.component import ComponentSource
from app.parsers.mod_file import FootprintFile
from app.parsers.sexp import SExpQuery


def sample():
    params = {"pre": "R?", "name": "Sample", "package": "R0603",
              "Manufacturer Part": "TEST-01", "Manufacturer": "Testing"}
    model = {"attrs": {"c_rotation": "0,0,90", "uuid": "abc123", "title": "Demo"}}
    return {
        "title": "Sample", "description": 'Resistor 1/8" (10 kΩ)', "lcsc": {"number": "C123"},
        "dataStr": {
            "head": {"c_para": params, "x": 0, "y": 0},
            "shape": [
                "P~show~1~1~0~0~180~p1~0^^0~0^^M 0 0 h10~#000000^^0~15~3~0~1~start~~~#000000^^0~5~-1~0~1~end~~~#000000^^0~7~0^^0~M 10 3 L 13 0 L 10 -3",
                "R~10~-4~~~20~8~#880000~1~0~none~r1~0",
            ],
        },
        "packageDetail": {"title": "R0603", "dataStr": {
            "head": {"x": 0, "y": 0, "c_para": params},
            "shape": ["PAD~RECT~3~0~3~3~1~~1~0~~0~pad1~0~~Y~0~0",
                      "SVGNODE~" + json.dumps(model)],
        }},
    }


class LookupTest(unittest.TestCase):
    def test_number_and_name(self):
        for value in (" c123 ", "123", "C123"):
            self.assertEqual(normalize_number(value), "C123")
        for value in ("", "CC123", "C-12", "../C3", "C1,C2", "１２３"):
            with self.assertRaises(ValueError):
                normalize_number(value)
        for name in ("..", "", "../a", "/etc/passwd", "a:b", "a\\b", "a\n", "x" * 256):
            with self.assertRaises(ValueError):
                validate_name(name)

    def test_exact_catalog_match_and_cad_fallback(self):
        api = Mock()
        api.get_cad_data_of_component.return_value = sample()
        api.search_jlcpcb_components.return_value = {"results": [
            {"lcsc": "C1230", "description": "Wrong"},
            {"lcsc": "C123", "description": "Correct", "datasheet": "https://example.org/demo.pdf"},
        ]}
        part = lookup("123", api)
        self.assertEqual(part.description, "Correct")
        self.assertTrue(part.datasheet.endswith(".pdf"))
        api.search_jlcpcb_components.side_effect = TimeoutError()
        self.assertEqual(lookup("123", api).description, sample()["description"])
        api.get_cad_data_of_component.return_value = {}
        with self.assertRaises(ValueError):
            lookup("C123", api)

    def test_missing_assets_and_identity_mismatch(self):
        part = parse_part("C123", {}, {"lcsc": "C123", "model": "ABC", "datasheet": "file:///example.pdf"})
        self.assertFalse(part.has_symbol or part.has_footprint or part.model_uuid or part.datasheet)
        with self.assertRaises(ValueError):
            parse_part("C999", sample(), {})


class ImportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        cfg = AppConfig(Path(temp.name) / "config.json")
        cfg.library_root = Path(temp.name)
        cfg.kicad_sym_lib_name = "Demo"
        cfg.path_variable_name = "DEMO_ROOT"
        self.mgr = LibraryManager(cfg)
        self.inventory = LibraryInventory(self.mgr)
        self.part = parse_part("C123", sample(), {})
        self.api = Mock()
        self.api.get_step_3d_model.return_value = b"ISO-10303-21;\nHEADER;\nENDSEC;\nEND-ISO-10303-21;"
        self.name = "My-01"
        self.mod = self.mgr.get_footprint_path(self.name)
        self.step = self.mgr.get_model_path(self.name)

    def apply(self, **kwargs):
        return import_part(self.mgr, self.part, self.name, ImportChoices(**kwargs), self.api)

    def contents(self):
        return {p: p.read_bytes() for p in self.mgr.library_root.rglob("*") if p.is_file()}

    def test_real_conversion_and_references(self):
        self.apply(symbol=True, footprint=True, model=True)
        rec, = self.inventory.scan()
        self.assertEqual(rec.source, ComponentSource.EASYEDA)
        self.assertEqual(rec.jlc_no, self.part.number)
        self.assertEqual(rec.description, self.part.description)
        self.assertTrue(rec.has_symbol and rec.has_footprint and rec.has_3d_model)
        sym = self.mgr.get_sym_library().get_symbol(self.name)
        self.assertEqual(sym.get_property("MPN"), "TEST-01")
        self.assertEqual(sym.get_property("Footprint"), "Demo:My-01")
        self.assertEqual(SExpQuery.find_first(sym.node, "symbol")[1], "My-01_0_1")
        fp = FootprintFile.load(self.mod)
        self.assertEqual(fp.name, self.name)
        self.assertEqual(fp.get_model_path(), "${DEMO_ROOT}/3dmodels/My-01.step")
        self.assertIn("270", str(SExpQuery.get_model_node(fp.node)))

    def test_info_only_preserves_files_bom_and_tags(self):
        self.apply(symbol=True, footprint=True, model=True)
        meta = self.mgr.get_metadata()
        meta.set_groups_for(self.name, ["MCU"])
        meta.set_projects_for(self.name, [meta.add_project("Test")])
        meta.save()
        lib = self.mgr.get_sym_library()
        sym = lib.get_symbol(self.name)
        sym.set_property("Custom", "Keep")
        sym.set_property("Datasheet", "Keep this too")
        lib.save()
        before = self.contents()
        self.part = replace(self.part, manufacturer="New", description="Updated")
        self.apply()
        rec, = self.inventory.scan()
        self.assertEqual((rec.manufacturer, rec.description), ("New", "Updated"))
        self.assertEqual((rec.groups, rec.projects), (["MCU"], ["Test"]))
        self.assertEqual(rec.datasheet, "Keep this too")
        for f in (self.step, self.mod, meta.path):
            self.assertEqual(f.read_bytes(), before[f])
        self.apply(symbol=True, overwrite=True)
        self.assertEqual(self.mgr.get_sym_library().get_symbol(self.name).get_property("Custom"), "Keep")

    def test_incremental_download_and_link(self):
        self.apply(footprint=True)
        self.api.get_step_3d_model.assert_not_called()
        self.assertIsNone(FootprintFile.load(self.mod).get_model_path())
        self.assertFalse(self.mgr.sym_lib_path.exists())
        meta = self.mgr.get_metadata()
        meta.set_groups_for(self.name, [])
        meta.save()
        self.assertEqual(self.inventory.scan()[0].jlc_no, "C123")
        self.apply(model=True, link_model=True, overwrite=True)
        self.assertIn("270", str(SExpQuery.get_model_node(FootprintFile.load(self.mod).node)))
        before = self.mod.read_bytes()
        self.apply(symbol=True)
        self.assertEqual(before, self.mod.read_bytes())

    def test_only_step_and_conflict(self):
        self.apply(model=True)
        self.assertFalse(self.mod.exists() or self.mgr.sym_lib_path.exists())
        self.assertEqual(self.inventory.scan()[0].manufacturer, "Testing")
        with self.assertRaises(FileExistsError):
            self.apply(model=True)
        self.part = replace(self.part, number="C456")
        with self.assertRaises(ValueError):
            self.apply()

    def test_invalid_step_does_not_overwrite(self):
        self.apply(symbol=True)
        before = self.contents()
        self.api.get_step_3d_model.return_value = b"<html>Error</html>"
        with self.assertRaises(ValueError):
            self.apply(symbol=True, footprint=True, model=True, overwrite=True)
        self.assertEqual(self.contents(), before)

    def test_rollback_restores_existing_files(self):
        self.apply(footprint=True)
        self.mod.write_bytes(b"original")
        before = self.contents()
        real_replace = os.replace

        def fail(src, dest):
            if dest == self.mgr.sym_lib_path:
                raise OSError("Write failed")
            real_replace(src, dest)

        with patch("app.importer.easyeda_importer.os.replace", side_effect=fail):
            with self.assertRaises(OSError):
                self.apply(symbol=True, footprint=True, model=True, overwrite=True)
        self.assertEqual(self.contents(), before)
        self.assertFalse(self.mgr.has_symbol(self.name))

    def test_damaged_metadata_is_preserved(self):
        self.mgr.metadata_path.write_bytes(b"{")
        before = self.contents()
        with self.assertRaises(ValueError):
            self.apply(symbol=True)
        self.assertEqual(self.contents(), before)
