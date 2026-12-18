"""
ManageGroupsDialog  — CRUD dialog for component groups.
AssignGroupDialog   — checkbox dialog to assign groups to one or more components.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QInputDialog,
    QLabel, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QVBoxLayout, QWidget,
)

from app.library.metadata import ComponentMetadata


class ManageGroupsDialog(QDialog):
    """Add / Rename / Delete groups."""

    def __init__(self, metadata: ComponentMetadata, parent: QWidget | None = None):
        super().__init__(parent)
        self._meta = metadata
        self.setWindowTitle("Manage Groups")
        self.setMinimumWidth(320)
        self._build_ui()
        self._refresh_list()

    # ------------------------------------------------------------------ #
    # UI
    # ------------------------------------------------------------------ #

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Groups:"))

        self._list = QListWidget()
        layout.addWidget(self._list)

        btn_row = QHBoxLayout()
        self._add_btn    = QPushButton("Add…")
        self._rename_btn = QPushButton("Rename…")
        self._del_btn    = QPushButton("Delete")
        for btn in (self._add_btn, self._rename_btn, self._del_btn):
            btn_row.addWidget(btn)
        layout.addLayout(btn_row)

        self._add_btn.clicked.connect(self._on_add)
        self._rename_btn.clicked.connect(self._on_rename)
        self._del_btn.clicked.connect(self._on_delete)
        self._list.itemSelectionChanged.connect(self._update_buttons)

        bbox = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bbox.rejected.connect(self.accept)
        layout.addWidget(bbox)

        self._update_buttons()

    def _refresh_list(self) -> None:
        self._list.clear()
        for name in self._meta.groups:
            self._list.addItem(name)
        self._update_buttons()

    def _update_buttons(self) -> None:
        has_sel = bool(self._list.selectedItems())
        self._rename_btn.setEnabled(has_sel)
        self._del_btn.setEnabled(has_sel)

    # ------------------------------------------------------------------ #
    # Actions
    # ------------------------------------------------------------------ #

    def _on_add(self) -> None:
        name, ok = QInputDialog.getText(self, "Add Group", "Group name:")
        if not ok or not name.strip():
            return
        name = name.strip()
        if not self._meta.add_group(name):
            QMessageBox.warning(self, "Duplicate", f"Group '{name}' already exists.")
            return
        self._meta.save()
        self._refresh_list()

    def _on_rename(self) -> None:
        items = self._list.selectedItems()
        if not items:
            return
        old = items[0].text()
        new, ok = QInputDialog.getText(self, "Rename Group", "New name:", text=old)
        if not ok or not new.strip() or new.strip() == old:
            return
        new = new.strip()
        if not self._meta.rename_group(old, new):
            QMessageBox.warning(self, "Error",
                                f"Cannot rename: '{new}' already exists.")
            return
        self._meta.save()
        self._refresh_list()

    def _on_delete(self) -> None:
        items = self._list.selectedItems()
        if not items:
            return
        name = items[0].text()
        reply = QMessageBox.question(
            self, "Delete Group",
            f"Delete group '{name}'?\n"
            "It will be removed from all components.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._meta.remove_group(name)
        self._meta.save()
        self._refresh_list()


class AssignGroupDialog(QDialog):
    """
    Show all groups with checkboxes; apply the selection to one or more MPNs.
    """

    def __init__(self, mpns: list[str], metadata: ComponentMetadata,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self._mpns = mpns
        self._meta = metadata
        n = len(mpns)
        self.setWindowTitle(
            f"Assign Groups — {mpns[0]}" if n == 1 else f"Assign Groups — {n} components"
        )
        self.setMinimumWidth(300)
        self._build_ui()

    # ------------------------------------------------------------------ #
    # UI
    # ------------------------------------------------------------------ #

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        if len(self._mpns) == 1:
            layout.addWidget(QLabel(f"Groups for <b>{self._mpns[0]}</b>:"))
        else:
            layout.addWidget(QLabel(
                f"Select groups to apply to <b>{len(self._mpns)}</b> components:<br>"
                "<small>(only checked groups will be added; unchecked groups will be removed)</small>"
            ))

        self._list = QListWidget()
        layout.addWidget(self._list)

        # Pre-populate checkboxes
        # For single-component: show current assignment
        # For multi-component: show intersection (checked if ALL have it)
        if len(self._mpns) == 1:
            current = set(self._meta.get_groups_for(self._mpns[0]))
        else:
            sets = [set(self._meta.get_groups_for(m)) for m in self._mpns]
            current = set.intersection(*sets) if sets else set()

        for grp in self._meta.groups:
            item = QListWidgetItem(grp)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if grp in current else Qt.CheckState.Unchecked
            )
            self._list.addItem(item)

        bbox = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel
        )
        bbox.accepted.connect(self._on_accept)
        bbox.rejected.connect(self.reject)
        layout.addWidget(bbox)

    def _on_accept(self) -> None:
        selected = []
        for i in range(self._list.count()):
            item = self._list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                selected.append(item.text())

        for mpn in self._mpns:
            self._meta.set_groups_for(mpn, selected)
        self._meta.save()
        self.accept()
