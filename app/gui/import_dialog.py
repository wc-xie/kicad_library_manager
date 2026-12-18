"""
ImportDialog — preview and confirm a ZIP import before committing.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QGroupBox, QLabel, QLineEdit, QVBoxLayout,
)

from app.models.component import ZipContents


class ImportDialog(QDialog):
    """
    Shows the result of ZIP inspection and lets the user confirm/edit before import.
    """

    def __init__(self, contents: ZipContents, already_exists: bool = False, parent=None):
        super().__init__(parent)
        self._contents = contents
        self.setWindowTitle("Import Component")
        self.setMinimumWidth(540)
        self._build_ui(already_exists)

    # ------------------------------------------------------------------ #
    # UI construction
    # ------------------------------------------------------------------ #

    def _build_ui(self, already_exists: bool) -> None:
        layout = QVBoxLayout(self)

        # --- Source info ---
        src_box = QGroupBox("Detected Source")
        src_form = QFormLayout(src_box)
        src_form.addRow("Source:", QLabel(self._contents.detected_source.value))
        src_form.addRow("ZIP file:", QLabel(self._contents.zip_path.name))
        layout.addWidget(src_box)

        # --- MPN ---
        mpn_box = QGroupBox("Component Identifier")
        mpn_form = QFormLayout(mpn_box)
        self._mpn_edit = QLineEdit(self._contents.candidate_mpn)
        mpn_form.addRow("MPN (canonical name):", self._mpn_edit)
        if self._contents.sym_internal_names:
            mpn_form.addRow(
                "Symbol name in file:",
                QLabel(", ".join(self._contents.sym_internal_names)),
            )
        layout.addWidget(mpn_box)

        # --- Files ---
        files_box = QGroupBox("Files Found in ZIP")
        files_form = QFormLayout(files_box)

        def _tick(items: list[str]) -> str:
            if items:
                return "✓  " + Path(items[0]).name + (
                    f"  (+{len(items)-1} more)" if len(items) > 1 else ""
                )
            return "✗  Not found"

        self._sym_label = QLabel(_tick(self._contents.sym_entries))
        self._mod_label = QLabel(_tick(self._contents.mod_entries))
        self._model_label = QLabel(_tick(self._contents.model_entries))
        files_form.addRow("Symbol (.kicad_sym):", self._sym_label)
        files_form.addRow("Footprint (.kicad_mod):", self._mod_label)
        files_form.addRow("3D Model (.step/.stp):", self._model_label)

        # Footprint selector for multi-variant ZIPs
        self._mod_combo: QComboBox | None = None
        if len(self._contents.mod_entries) > 1:
            self._mod_combo = QComboBox()
            for entry in self._contents.mod_entries:
                self._mod_combo.addItem(Path(entry).name, userData=entry)
            files_form.addRow("Select footprint:", self._mod_combo)

        layout.addWidget(files_box)

        # --- Warnings ---
        if self._contents.warnings:
            warn_box = QGroupBox("Warnings")
            warn_layout = QVBoxLayout(warn_box)
            for w in self._contents.warnings:
                lbl = QLabel(f"⚠  {w}")
                lbl.setStyleSheet("color: #e67e22;")
                lbl.setWordWrap(True)
                warn_layout.addWidget(lbl)
            layout.addWidget(warn_box)

        # --- Overwrite ---
        self._overwrite_check = QCheckBox("Overwrite if component already exists")
        self._overwrite_check.setChecked(already_exists)
        layout.addWidget(self._overwrite_check)

        # --- Buttons ---
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok_btn.setText("Import")
        ok_btn.setEnabled(bool(
            self._contents.sym_entries and self._contents.mod_entries
        ))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    # ------------------------------------------------------------------ #
    # Result accessors
    # ------------------------------------------------------------------ #

    @property
    def confirmed_mpn(self) -> str:
        return self._mpn_edit.text().strip()

    @property
    def selected_sym_entry(self) -> str:
        return self._contents.sym_entries[0] if self._contents.sym_entries else ""

    @property
    def selected_mod_entry(self) -> str:
        if self._mod_combo is not None:
            return self._mod_combo.currentData()
        return self._contents.mod_entries[0] if self._contents.mod_entries else ""

    @property
    def selected_model_entry(self) -> str | None:
        return self._contents.model_entries[0] if self._contents.model_entries else None

    @property
    def overwrite(self) -> bool:
        return self._overwrite_check.isChecked()
