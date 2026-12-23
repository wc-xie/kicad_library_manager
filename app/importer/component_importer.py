"""Compatibility API for the migration wizard and existing ZIP callers."""
from __future__ import annotations

import tempfile
from pathlib import Path

from app.importer.cad import stage_file
from app.importer.cad_batch import Match, apply
from app.library.inventory import LibraryInventory
from app.models.results import ImportResult


class ComponentImporter:
    """All file imports use the same exclusive writes as the review queue."""

    def __init__(self, manager, config):
        self._mgr = manager
        self._config = config

    def import_from_zip(self, zip_path: Path, confirmed_mpn: str, sym_entry: str,
                        mod_entry: str, model_entry: str | None, overwrite=False, archive_zip=True):
        return self._add(confirmed_mpn, [zip_path], overwrite,
                         {entry for entry in (sym_entry, mod_entry, model_entry) if entry}, archive_zip)

    def import_from_folder(self, sym_file_path: Path | None, mod_file_path: Path,
                           model_file_path: Path | None, confirmed_mpn: str, overwrite=False):
        return self._add(confirmed_mpn, [p for p in (sym_file_path, mod_file_path, model_file_path) if p],
                         overwrite)

    def _add(self, name, paths, overwrite, members=None, archive=False):
        try:
            if overwrite:
                raise ValueError("File imports only add missing resources.")
            with tempfile.TemporaryDirectory(prefix="klm-import-") as folder:
                match, warnings = Match(name), []
                for path in paths:
                    _, assets, notes = stage_file(path, Path(folder))
                    if members is not None:
                        assets = [a for a in assets if a.origin.partition(" → ")[2] in members]
                    match.include(assets)
                    warnings.extend(notes)
                match.prepare(LibraryInventory(self._mgr).scan())
                if match.error or not any(match.options.values()):
                    raise ValueError(match.error or "No matching files")
                match.checked = True
                outcome, = apply(self._mgr, [match], archive_zips=archive)
                return ImportResult(
                    success=not outcome.errors, mpn=name, written_sym="symbol" in outcome.added,
                    written_mod="footprint" in outcome.added, written_model="model" in outcome.added,
                    archived_zip=bool(archive and self._mgr.archive_zips and outcome.added),
                    warnings=warnings + outcome.notes, errors=outcome.errors,
                )
        except Exception as exc:
            return ImportResult(success=False, mpn=name, errors=[str(exc)])
