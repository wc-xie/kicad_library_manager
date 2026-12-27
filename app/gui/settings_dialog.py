"""
Settings dialog — library root path and KiCad variable name.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QMessageBox,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout,
)

from app.config import AppConfig, DEFAULT_LIBRARY_NAME, DEFAULT_PATH_VARIABLE
from app.importer.easyeda import validate_name


class SettingsDialog(QDialog):

    def __init__(self, config: AppConfig, parent=None):
        super().__init__(parent)
        self._config = config
        self.setWindowTitle("Settings")
        self.setMinimumWidth(500)
        self._build_ui()
        self._load_values()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        # Library root
        root_row = QHBoxLayout()
        self._root_edit = QLineEdit()
        browse_btn = QPushButton("Browse…")
        browse_btn.clicked.connect(self._browse_root)
        root_row.addWidget(self._root_edit)
        root_row.addWidget(browse_btn)
        form.addRow("Library root path:", root_row)

        # Library name
        self._lib_name_edit = QLineEdit()
        form.addRow("KiCad library name:", self._lib_name_edit)
        form.addRow(
            "",
            QLabel(
                "<small>Name used for the .kicad_sym file and .pretty folder "
                f"(e.g. <b>{DEFAULT_LIBRARY_NAME}</b>).</small>"
            ),
        )

        # Path variable
        self._var_edit = QLineEdit()
        form.addRow("KiCad path variable:", self._var_edit)
        form.addRow(
            "",
            QLabel(
                "<small>Set this variable in KiCad → Preferences → Configure Paths "
                f"to point to the library root (e.g. <b>{DEFAULT_PATH_VARIABLE}</b>).</small>"
            ),
        )

        # Archive ZIPs
        self._archive_check = QCheckBox("Archive original ZIP files to source/")
        form.addRow("", self._archive_check)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _load_values(self) -> None:
        self._root_edit.setText(str(self._config.library_root))
        self._lib_name_edit.setText(self._config.kicad_sym_lib_name)
        self._var_edit.setText(self._config.path_variable_name)
        self._archive_check.setChecked(self._config.archive_zips)

    def _browse_root(self) -> None:
        current = self._root_edit.text() or str(Path.home())
        path = QFileDialog.getExistingDirectory(self, "Select Library Root", current)
        if path:
            self._root_edit.setText(path)

    def _save(self) -> None:
        root = Path(self._root_edit.text().strip()).expanduser()
        try:
            validate_name(self._lib_name_edit.text().strip())
            if not root.is_absolute():
                raise ValueError("Choose an absolute library path.")
            root.mkdir(parents=True, exist_ok=True)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Library settings", str(exc))
            return
        self._config.library_root = root
        self._config.kicad_sym_lib_name = self._lib_name_edit.text().strip()
        self._config.path_variable_name = self._var_edit.text().strip()
        self._config.archive_zips = self._archive_check.isChecked()
        self._config.save()
        self.accept()
