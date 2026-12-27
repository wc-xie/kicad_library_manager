"""Atomic primary-library updates, legacy consolidation and conflict handling."""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.config import AppConfig
from app.library.library_manager import LibraryManager
from app.library.symbol_store import append_symbols, consolidate
from app.parsers.sym_file import SymLibraryFile
from app.parsers.sexp import SExpQuery as Q
from tests.test_cad import SYM


class SymbolStoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        cfg = AppConfig(self.root / "unused.json")
        cfg.library_root = self.root
        cfg.kicad_sym_lib_name = "Demo"
        self.m = LibraryManager(cfg)
        self.m.ensure_structure()
        self.m.updates_dir.mkdir(parents=True)
        self.primary = self.make("Existing")
        self.primary.save(self.m.sym_lib_path)

    def make(self, name):
        file = self.root / "staging.sym"
        file.write_text(SYM)
        lib = SymLibraryFile.load(file)
        lib.symbols()[0].rename(name)
        return lib

    def delta(self, name, file="CAD-legacy.kicad_sym"):
        lib = self.make(name)
        lib.save(self.m.updates_dir / file)
        return lib

    def test_append_preserves_old_definitions_and_custom_fields(self):
        before = self.m.sym_lib_path.read_bytes()
        node = copy.deepcopy(self.primary.symbols()[0].node)
        backup = append_symbols(self.m, self.make("New"))
        self.assertEqual((backup / self.m.sym_lib_path.name).read_bytes(), before)
        lib = self.m.get_sym_library()
        self.assertEqual(lib.get_symbol("Existing").node, node)
        self.assertTrue(lib.has_symbol("New"))
        with self.assertRaises(ValueError):
            append_symbols(self.m, self.make("existing"))
        self.assertEqual(len(self.m.get_sym_library().symbols()), 2)

    def test_legacy_merge_archives_and_is_idempotent(self):
        self.delta("One")
        self.delta("Two", "EasyEDA-legacy.kicad_sym")
        self.m.invalidate_cache()
        before = {p: p.read_bytes() for p in self.m.updates_dir.glob("*.kicad_sym")}
        added, backup, _ = consolidate(self.m)
        self.assertEqual(set(added), {"One", "Two"})
        self.assertEqual(len(self.m.get_sym_library().symbols()), 3)
        for p, data in before.items():
            self.assertEqual(p.with_suffix(".kicad_sym.merged").read_bytes(), data)
            self.assertEqual((backup / p.name).read_bytes(), data)
        current = self.m.sym_lib_path.read_bytes()
        self.assertEqual(consolidate(self.m), ([], None, []))
        self.assertEqual(current, self.m.sym_lib_path.read_bytes())

    def test_conflicts_leave_primary_and_legacy_untouched(self):
        lib = self.delta("Existing")
        lib.symbols()[0].set_property("Description", "different")
        path = self.m.updates_dir / "CAD-legacy.kicad_sym"
        lib.save(path)
        before = self.m.sym_lib_path.read_bytes()
        with self.assertRaises(ValueError):
            consolidate(self.m)
        self.assertEqual(self.m.sym_lib_path.read_bytes(), before)
        self.assertTrue(path.exists())

    def test_failed_replace_preserves_original_and_backup(self):
        before = self.m.sym_lib_path.read_bytes()
        with patch("app.library.symbol_store.os.replace", side_effect=OSError("busy")):
            with self.assertRaises(OSError):
                append_symbols(self.m, self.make("New"))
        self.assertEqual(before, self.m.sym_lib_path.read_bytes())
        self.assertTrue(any(p.read_bytes() == before for p in (self.root / "backups").rglob("Demo.kicad_sym")))
        self.assertFalse((self.root / ".klm-symbol-write.lock").exists())

    def test_busy_lock_rejects_without_touching_library(self):
        lock = self.root / ".klm-symbol-write.lock"
        lock.touch()
        before = self.m.sym_lib_path.read_bytes()
        with self.assertRaises(FileExistsError):
            append_symbols(self.m, self.make("New"))
        self.assertEqual(before, self.m.sym_lib_path.read_bytes())
        self.assertTrue(lock.exists())

    def test_version_never_downgrades(self):
        old = self.m.get_sym_library()
        Q.find_first(old._lib_node, "version")[1] = "20260206"
        old.save()
        append_symbols(self.m, self.make("New"))
        self.assertEqual(self.m.get_sym_library().version, 20260206)

    def test_identical_primary_duplicate_is_archived(self):
        self.delta("Existing")
        added, backup, duplicates = consolidate(self.m)
        self.assertEqual(added, [])
        self.assertEqual(duplicates, ["Existing"])
        self.assertTrue(backup.is_dir())
        self.assertFalse(self.m.supplements())

    def test_conflicting_deltas_are_rejected_before_writes(self):
        self.delta("New")
        other = self.delta("New", "EasyEDA-other.kicad_sym")
        other.symbols()[0].set_property("Description", "Other")
        other.save()
        original = self.m.sym_lib_path.read_bytes()
        with self.assertRaises(ValueError):
            consolidate(self.m)
        self.assertEqual(original, self.m.sym_lib_path.read_bytes())
        self.assertEqual(len(self.m.supplements()), 2)

    def test_outside_symlink_is_rejected(self):
        original = self.m.sym_lib_path.read_bytes()
        self.m.sym_lib_path.unlink()
        dest = self.root / "outside"
        dest.write_bytes(original)
        try:
            self.m.sym_lib_path.symlink_to(dest)
        except OSError:
            self.skipTest("Symlinks require permissions on this system")
        with self.assertRaises(ValueError):
            append_symbols(self.m, self.make("New"))
        self.assertEqual(dest.read_bytes(), original)
