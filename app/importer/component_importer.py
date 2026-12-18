"""
ComponentImporter — atomic import of a component from a ZIP or existing folder.

On any failure, rolls back by deleting any files written during the attempt.
"""
from __future__ import annotations

import shutil
import tempfile
import zipfile
from pathlib import Path

from app.config import AppConfig
from app.library.library_manager import LibraryManager
from app.models.results import ImportResult
from app.parsers.mod_file import FootprintFile
from app.parsers.sym_file import SymLibraryFile


class ComponentImporter:
    """Execute a complete import transaction."""

    def __init__(self, manager: LibraryManager, config: AppConfig):
        self._mgr = manager
        self._config = config

    # ------------------------------------------------------------------ #
    # ZIP import
    # ------------------------------------------------------------------ #

    def import_from_zip(
        self,
        zip_path: Path,
        confirmed_mpn: str,
        sym_entry: str,              # ZIP-internal path
        mod_entry: str,              # ZIP-internal path
        model_entry: str | None,     # ZIP-internal path, may be None
        overwrite: bool = False,
        archive_zip: bool = True,
    ) -> ImportResult:
        """
        Full atomic import pipeline from a downloaded ZIP file.
        """
        written: list[Path] = []
        sym_saved = False

        try:
            with tempfile.TemporaryDirectory() as tmp_dir:
                tmp = Path(tmp_dir)

                entries_to_extract = [sym_entry, mod_entry]
                if model_entry:
                    entries_to_extract.append(model_entry)

                self._extract_entries(zip_path, entries_to_extract, tmp)
                self._mgr.ensure_structure()

                # --- Symbol ---
                sym_src = tmp / Path(sym_entry).name
                sym_file = SymLibraryFile.load(sym_src)
                sym_def = sym_file.extract_single_symbol()
                sym_def.rename(confirmed_mpn)
                sym_def.set_footprint_ref(
                    self._config.kicad_sym_lib_name, confirmed_mpn
                )

                # --- Footprint ---
                mod_src = tmp / Path(mod_entry).name
                mod_file = FootprintFile.load(mod_src)
                mod_file.rename(confirmed_mpn)
                if model_entry:
                    mod_file.set_model_path(self._mgr.build_model_ref(confirmed_mpn))

                # Write footprint
                dest_mod = self._mgr.get_footprint_path(confirmed_mpn)
                mod_file.save(dest_mod)
                written.append(dest_mod)

                # --- 3D Model ---
                if model_entry:
                    model_src = tmp / Path(model_entry).name
                    dest_model = self._mgr.get_model_path(confirmed_mpn)
                    shutil.copy2(model_src, dest_model)
                    written.append(dest_model)

                # --- Symbol library merge ---
                sym_lib = self._mgr.symbol_owner(confirmed_mpn)
                sym_lib.merge_symbol(sym_def, overwrite=overwrite)
                sym_lib.save()
                sym_saved = True

                # --- Archive ZIP ---
                if archive_zip:
                    dest_zip = self._mgr.source_dir / f"{confirmed_mpn}.zip"
                    shutil.copy2(zip_path, dest_zip)
                    written.append(dest_zip)

            return ImportResult(
                success=True,
                mpn=confirmed_mpn,
                written_sym=True,
                written_mod=True,
                written_model=bool(model_entry),
                archived_zip=archive_zip,
            )

        except Exception as exc:
            self._rollback(written, sym_saved, confirmed_mpn)
            return ImportResult(
                success=False,
                mpn=confirmed_mpn,
                errors=[str(exc)],
            )

    # ------------------------------------------------------------------ #
    # Folder migration import
    # ------------------------------------------------------------------ #

    def import_from_folder(
        self,
        sym_file_path: Path | None,
        mod_file_path: Path,
        model_file_path: Path | None,
        confirmed_mpn: str,
        overwrite: bool = False,
    ) -> ImportResult:
        """
        Migration path: reads from an existing messy component folder.
        Does NOT delete the source folder — originals are preserved.
        """
        written: list[Path] = []
        sym_saved = False

        try:
            self._mgr.ensure_structure()
            warnings: list[str] = []

            # --- Symbol ---
            sym_def = None
            if sym_file_path and sym_file_path.exists():
                sym_file = SymLibraryFile.load(sym_file_path)
                sym_def = sym_file.extract_single_symbol()
                sym_def.rename(confirmed_mpn)
                sym_def.set_footprint_ref(
                    self._config.kicad_sym_lib_name, confirmed_mpn
                )
            else:
                warnings.append("No symbol file found — symbol not added to library")

            # --- Footprint ---
            mod_file = FootprintFile.load(mod_file_path)
            mod_file.rename(confirmed_mpn)
            if model_file_path:
                mod_file.set_model_path(self._mgr.build_model_ref(confirmed_mpn))
            else:
                warnings.append("No 3D model found — model reference not set")

            dest_mod = self._mgr.get_footprint_path(confirmed_mpn)
            mod_file.save(dest_mod)
            written.append(dest_mod)

            # --- 3D Model ---
            if model_file_path and model_file_path.exists():
                dest_model = self._mgr.get_model_path(confirmed_mpn)
                shutil.copy2(model_file_path, dest_model)
                written.append(dest_model)

            # --- Symbol library merge ---
            if sym_def is not None:
                sym_lib = self._mgr.symbol_owner(confirmed_mpn)
                sym_lib.merge_symbol(sym_def, overwrite=overwrite)
                sym_lib.save()
                sym_saved = True

            return ImportResult(
                success=True,
                mpn=confirmed_mpn,
                written_sym=sym_def is not None,
                written_mod=True,
                written_model=bool(model_file_path),
                warnings=warnings,
            )

        except Exception as exc:
            self._rollback(written, sym_saved, confirmed_mpn)
            return ImportResult(
                success=False,
                mpn=confirmed_mpn,
                errors=[str(exc)],
            )

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #

    def _extract_entries(
        self, zip_path: Path, entries: list[str], dest: Path
    ) -> None:
        """Extract listed ZIP entries, flattening directory structure."""
        with zipfile.ZipFile(zip_path, "r") as zf:
            for entry in entries:
                if not entry:
                    continue
                data = zf.read(entry)
                out_path = dest / Path(entry).name
                out_path.write_bytes(data)

    def _rollback(
        self, written: list[Path], sym_saved: bool, mpn: str
    ) -> None:
        """Delete any files written during a failed transaction."""
        for p in written:
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass
        if sym_saved:
            # Remove the symbol we added from the library
            try:
                self._mgr.invalidate_cache()
                sym_lib = self._mgr.symbol_owner(mpn)
                sym_lib.remove_symbol(mpn)
                sym_lib.save()
            except Exception:
                pass
