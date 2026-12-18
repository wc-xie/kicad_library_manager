"""
ConflictDialog — shown when a component with the same MPN already exists.
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QVBoxLayout,
)


class ConflictDialog(QDialog):
    """Ask user whether to overwrite an existing component."""

    def __init__(self, mpn: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Component Already Exists")
        self._overwrite = False
        self._build_ui(mpn)

    def _build_ui(self, mpn: str) -> None:
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            f"<b>{mpn}</b> already exists in the library.\n\n"
            "Do you want to overwrite the existing symbol, footprint, and 3D model?"
        ))

        buttons = QDialogButtonBox()
        overwrite_btn = buttons.addButton("Overwrite", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)

        overwrite_btn.clicked.connect(self._on_overwrite)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_overwrite(self) -> None:
        self._overwrite = True
        self.accept()

    @property
    def overwrite(self) -> bool:
        return self._overwrite
