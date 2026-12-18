"""
QThread-based workers for non-blocking operations.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal

from app.config import AppConfig
from app.importer.component_importer import ComponentImporter
from app.library.library_manager import LibraryManager
from app.models.results import ImportResult, MigrationCandidate


class ImportWorker(QThread):
    """Run a single ZIP import in the background."""

    finished = Signal(object)   # ImportResult
    error = Signal(str)

    def __init__(
        self,
        manager: LibraryManager,
        config: AppConfig,
        zip_path: Path,
        confirmed_mpn: str,
        sym_entry: str,
        mod_entry: str,
        model_entry: str | None,
        overwrite: bool,
    ):
        super().__init__()
        self._mgr = manager
        self._cfg = config
        self._zip_path = zip_path
        self._mpn = confirmed_mpn
        self._sym_entry = sym_entry
        self._mod_entry = mod_entry
        self._model_entry = model_entry
        self._overwrite = overwrite

    def run(self) -> None:
        importer = ComponentImporter(self._mgr, self._cfg)
        result = importer.import_from_zip(
            zip_path=self._zip_path,
            confirmed_mpn=self._mpn,
            sym_entry=self._sym_entry,
            mod_entry=self._mod_entry,
            model_entry=self._model_entry,
            overwrite=self._overwrite,
            archive_zip=self._cfg.archive_zips,
        )
        self.finished.emit(result)


class MigrationWorker(QThread):
    """Run bulk migration of existing component folders."""

    progress = Signal(int, int, str)   # current, total, mpn
    component_done = Signal(object)    # ImportResult
    finished = Signal(list)            # list[ImportResult]

    def __init__(
        self,
        manager: LibraryManager,
        config: AppConfig,
        candidates: list[MigrationCandidate],
    ):
        super().__init__()
        self._mgr = manager
        self._cfg = config
        self._candidates = candidates

    def run(self) -> None:
        importer = ComponentImporter(self._mgr, self._cfg)
        results: list[ImportResult] = []
        total = len(self._candidates)

        for i, cand in enumerate(self._candidates):
            mpn = cand.override_mpn or cand.folder_mpn
            self.progress.emit(i + 1, total, mpn)

            result = importer.import_from_folder(
                sym_file_path=cand.sym_file,
                mod_file_path=cand.selected_mod_file,
                model_file_path=cand.model_file,
                confirmed_mpn=mpn,
                overwrite=False,
            )
            results.append(result)
            self.component_done.emit(result)

        self.finished.emit(results)
