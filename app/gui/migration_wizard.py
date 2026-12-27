"""
MigrationWizard — QWizard with 3 pages to migrate existing component folders.

Page 1: Intro — summary + warning that originals are NOT deleted
Page 2: Review — scrollable list of candidates, user can edit MPN, pick FP, skip
Page 3: Progress — run migration, show per-component status
"""
from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QHBoxLayout, QLabel,
    QLineEdit, QProgressBar, QScrollArea, QSizePolicy, QTextEdit,
    QVBoxLayout, QWidget, QWizard, QWizardPage,
)

from app.config import AppConfig
from app.gui.workers import MigrationWorker
from app.library.library_manager import LibraryManager
from app.models.results import ImportResult, MigrationCandidate


# ====================================================================== #
# Page 1 — Introduction
# ====================================================================== #

class IntroPage(QWizardPage):

    def __init__(self, candidates: list[MigrationCandidate], config: AppConfig, parent=None):
        super().__init__(parent)
        self.setTitle("Migrate Existing Components")
        self.setSubTitle(
            "This wizard will migrate your existing component folders into the "
            "centralized library with unified naming."
        )
        layout = QVBoxLayout(self)

        total = len(candidates)
        no_3d = sum(1 for c in candidates if c.model_file is None)
        issues = sum(1 for c in candidates if c.issues)

        summary = QLabel(
            f"<b>{total}</b> component folders detected.<br>"
            f"<b>{total - no_3d}</b> have 3D models &nbsp;|&nbsp; "
            f"<b>{no_3d}</b> missing 3D model (will be skipped).<br>"
            f"<b>{issues}</b> components have warnings requiring review."
        )
        summary.setWordWrap(True)
        layout.addWidget(summary)

        note = QLabel(
            "<b>Note:</b> Original component folders will <u>not</u> be deleted. "
            "You can remove them manually after verifying the migration is correct."
        )
        note.setWordWrap(True)
        note.setStyleSheet("padding: 8px; background: #fef9e7; border: 1px solid #f0c040;")
        layout.addWidget(note)

        name = escape(config.kicad_sym_lib_name)
        variable = escape(config.path_variable_name)
        kicad_note = QLabel(
            "After migration, add these to KiCad:<br>"
            f"• <b>Symbol library:</b> {name}.kicad_sym<br>"
            f"• <b>Footprint library:</b> {name}.pretty<br>"
            f"• <b>Path variable:</b> {variable} → library root path"
        )
        kicad_note.setWordWrap(True)
        kicad_note.setStyleSheet("padding: 8px; background: #eaf4fb; border: 1px solid #aed6f1;")
        layout.addWidget(kicad_note)
        layout.addStretch()


# ====================================================================== #
# Page 2 — Review candidates
# ====================================================================== #

class CandidateRowWidget(QWidget):
    """One row in the review list for a single candidate."""

    def __init__(self, candidate: MigrationCandidate, parent=None):
        super().__init__(parent)
        self._candidate = candidate
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(4)

        # Top row: skip checkbox + MPN edit
        top_row = QHBoxLayout()
        self._skip_check = QCheckBox()
        self._skip_check.setChecked(self._candidate.skip)
        self._skip_check.setToolTip("Skip this component")
        self._skip_check.toggled.connect(self._on_skip_toggled)
        top_row.addWidget(self._skip_check)

        mpn_label = QLabel("<b>MPN:</b>")
        top_row.addWidget(mpn_label)
        self._mpn_edit = QLineEdit(
            self._candidate.override_mpn or self._candidate.folder_mpn
        )
        self._mpn_edit.setToolTip("Edit to override the canonical MPN")
        self._mpn_edit.textChanged.connect(
            lambda t: setattr(self._candidate, "override_mpn", t)
        )
        top_row.addWidget(self._mpn_edit)
        outer.addLayout(top_row)

        # Footprint selector (only shown if multiple variants)
        if len(self._candidate.mod_files) > 1:
            fp_row = QHBoxLayout()
            fp_row.addWidget(QLabel("    Footprint:"))
            self._fp_combo = QComboBox()
            for mf in self._candidate.mod_files:
                self._fp_combo.addItem(mf.name, userData=mf)
            if self._candidate.selected_mod_file in self._candidate.mod_files:
                idx = self._candidate.mod_files.index(self._candidate.selected_mod_file)
                self._fp_combo.setCurrentIndex(idx)
            self._fp_combo.currentIndexChanged.connect(self._on_fp_changed)
            fp_row.addWidget(self._fp_combo)
            outer.addLayout(fp_row)

        # Issues
        if self._candidate.issues:
            for issue in self._candidate.issues:
                lbl = QLabel(f"    ⚠ {issue}")
                lbl.setStyleSheet("color: #e67e22; font-size: 11px;")
                lbl.setWordWrap(True)
                outer.addWidget(lbl)

        # Status indicators
        status_parts = []
        if self._candidate.sym_file:
            status_parts.append("SYM ✓")
        if self._candidate.selected_mod_file:
            status_parts.append("FP ✓")
        if self._candidate.model_file:
            status_parts.append("3D ✓")
        else:
            status_parts.append("3D ✗")
        status_lbl = QLabel("    " + "  |  ".join(status_parts))
        status_lbl.setStyleSheet("font-size: 11px; color: #555;")
        outer.addWidget(status_lbl)

        self.setStyleSheet("QWidget { border-bottom: 1px solid #ddd; }")

    def _on_skip_toggled(self, checked: bool) -> None:
        self._candidate.skip = checked
        self._mpn_edit.setEnabled(not checked)

    def _on_fp_changed(self, idx: int) -> None:
        self._candidate.selected_mod_file = self._fp_combo.itemData(idx)


class ReviewPage(QWizardPage):

    def __init__(self, candidates: list[MigrationCandidate], parent=None):
        super().__init__(parent)
        self._candidates = candidates
        self.setTitle("Review Components")
        self.setSubTitle(
            "Review each component. Edit the MPN if needed, select a footprint "
            "variant where applicable, or skip individual components."
        )
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        vbox = QVBoxLayout(container)
        vbox.setSpacing(0)

        for cand in self._candidates:
            row_widget = CandidateRowWidget(cand)
            vbox.addWidget(row_widget)

        vbox.addStretch()
        scroll.setWidget(container)
        layout.addWidget(scroll)

    def active_candidates(self) -> list[MigrationCandidate]:
        return [c for c in self._candidates if not c.skip]


# ====================================================================== #
# Page 3 — Progress
# ====================================================================== #

class ProgressPage(QWizardPage):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTitle("Migrating Components")
        self.setSubTitle("Please wait while components are being migrated…")
        self._worker: MigrationWorker | None = None
        self._complete = False
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 100)
        self._status_label = QLabel("Starting…")
        self._log = QTextEdit()
        self._log.setReadOnly(True)
        self._log.setFont(self._log.font())
        layout.addWidget(self._status_label)
        layout.addWidget(self._progress_bar)
        layout.addWidget(self._log)

    def start_migration(
        self,
        manager: LibraryManager,
        config: AppConfig,
        candidates: list[MigrationCandidate],
    ) -> None:
        self._worker = MigrationWorker(manager, config, candidates)
        self._worker.progress.connect(self._on_progress)
        self._worker.component_done.connect(self._on_component_done)
        self._worker.finished.connect(self._on_finished)
        self._worker.start()

    def _on_progress(self, current: int, total: int, mpn: str) -> None:
        pct = int(100 * current / total)
        self._progress_bar.setValue(pct)
        self._status_label.setText(f"Migrating {current}/{total}: {mpn}")

    def _on_component_done(self, result: ImportResult) -> None:
        if result.success:
            icon = "✓"
            parts = []
            if result.written_sym: parts.append("sym")
            if result.written_mod: parts.append("fp")
            if result.written_model: parts.append("3D")
            detail = ", ".join(parts) or "partial"
            line = f"{icon} {result.mpn}  [{detail}]"
            if result.warnings:
                line += "  ⚠ " + "; ".join(result.warnings)
        else:
            icon = "✗"
            line = f"{icon} {result.mpn}  ERROR: {'; '.join(result.errors)}"
        self._log.append(line)

    def _on_finished(self, results: list[ImportResult]) -> None:
        ok = sum(1 for r in results if r.success)
        fail = len(results) - ok
        self._progress_bar.setValue(100)
        self._status_label.setText(
            f"Done — {ok} migrated successfully, {fail} failed."
        )
        self._complete = True
        self.completeChanged.emit()

    def isComplete(self) -> bool:
        return self._complete


# ====================================================================== #
# Wizard
# ====================================================================== #

class MigrationWizard(QWizard):

    def __init__(
        self,
        manager: LibraryManager,
        config: AppConfig,
        candidates: list[MigrationCandidate],
        parent=None,
    ):
        super().__init__(parent)
        self._manager = manager
        self._config = config
        self._candidates = candidates

        self.setWindowTitle("Migrate Existing Components")
        self.setMinimumSize(640, 520)
        self.setWizardStyle(QWizard.WizardStyle.ModernStyle)

        self._intro_page = IntroPage(candidates, config)
        self._review_page = ReviewPage(candidates)
        self._progress_page = ProgressPage()

        self.addPage(self._intro_page)
        self.addPage(self._review_page)
        self.addPage(self._progress_page)

        self.currentIdChanged.connect(self._on_page_changed)

    def _on_page_changed(self, page_id: int) -> None:
        """Start migration when progress page is shown."""
        if self.currentPage() is self._progress_page:
            active = self._review_page.active_candidates()
            self._progress_page.start_migration(
                self._manager, self._config, active
            )
            self.button(QWizard.WizardButton.BackButton).setEnabled(False)
            self.button(QWizard.WizardButton.CancelButton).setEnabled(False)
