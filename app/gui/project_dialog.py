"""
ManageProjectsDialog — CRUD dialog for PCB projects.
AssignProjectDialog  — checkbox dialog to assign projects to one or more components.
BomExportDialog      — preview + CSV export for a project's component list.
"""
from __future__ import annotations

import csv

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from app.config import downloads_dir
from app.library.metadata import ComponentMetadata


# --------------------------------------------------------------------------- #
# Manage Projects
# --------------------------------------------------------------------------- #

class ManageProjectsDialog(QDialog):
    """Add / Edit / Delete projects."""

    def __init__(self, metadata: ComponentMetadata, parent: QWidget | None = None):
        super().__init__(parent)
        self._meta = metadata
        self.setWindowTitle("Manage Projects")
        self.setMinimumWidth(400)
        self._build_ui()
        self._refresh_list()

    # ------------------------------------------------------------------ #
    # UI
    # ------------------------------------------------------------------ #

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Projects:"))

        self._list = QListWidget()
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        layout.addWidget(self._list)

        btn_row = QHBoxLayout()
        self._add_btn  = QPushButton("Add…")
        self._edit_btn = QPushButton("Edit…")
        self._del_btn  = QPushButton("Delete")
        for btn in (self._add_btn, self._edit_btn, self._del_btn):
            btn_row.addWidget(btn)
        layout.addLayout(btn_row)

        self._add_btn.clicked.connect(self._on_add)
        self._edit_btn.clicked.connect(self._on_edit)
        self._del_btn.clicked.connect(self._on_delete)
        self._list.itemSelectionChanged.connect(self._update_buttons)

        bbox = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bbox.rejected.connect(self.accept)
        layout.addWidget(bbox)

        self._update_buttons()

    def _refresh_list(self) -> None:
        self._list.clear()
        for proj in self._meta.projects:
            label = proj["name"]
            if proj.get("description"):
                label += f"  —  {proj['description']}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, proj["id"])
            self._list.addItem(item)
        self._update_buttons()

    def _selected_pid(self) -> str | None:
        items = self._list.selectedItems()
        if not items:
            return None
        return items[0].data(Qt.ItemDataRole.UserRole)

    def _update_buttons(self) -> None:
        has_sel = bool(self._list.selectedItems())
        self._edit_btn.setEnabled(has_sel)
        self._del_btn.setEnabled(has_sel)

    # ------------------------------------------------------------------ #
    # Actions
    # ------------------------------------------------------------------ #

    def _on_add(self) -> None:
        dlg = _ProjectEditDialog(parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._meta.add_project(dlg.name, dlg.description)
        self._meta.save()
        self._refresh_list()

    def _on_edit(self) -> None:
        pid = self._selected_pid()
        if pid is None:
            return
        proj = self._meta.get_project(pid)
        if proj is None:
            return
        dlg = _ProjectEditDialog(name=proj["name"],
                                 description=proj.get("description", ""),
                                 parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._meta.rename_project(pid, dlg.name, dlg.description)
        self._meta.save()
        self._refresh_list()

    def _on_delete(self) -> None:
        pid = self._selected_pid()
        if pid is None:
            return
        proj = self._meta.get_project(pid)
        name = proj["name"] if proj else pid
        reply = QMessageBox.question(
            self, "Delete Project",
            f"Delete project '{name}'?\n"
            "It will be removed from all component associations.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._meta.remove_project(pid)
        self._meta.save()
        self._refresh_list()


class _ProjectEditDialog(QDialog):
    """Small sub-dialog for Add/Edit project name + description."""

    def __init__(self, name: str = "", description: str = "",
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Project")
        self.name = name
        self.description = description

        layout = QVBoxLayout(self)
        form = QFormLayout()
        self._name_edit = QLineEdit(name)
        self._desc_edit = QLineEdit(description)
        form.addRow("Name:", self._name_edit)
        form.addRow("Description:", self._desc_edit)
        layout.addLayout(form)

        bbox = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel
        )
        bbox.accepted.connect(self._on_accept)
        bbox.rejected.connect(self.reject)
        layout.addWidget(bbox)

    def _on_accept(self) -> None:
        name = self._name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Required", "Project name cannot be empty.")
            return
        self.name = name
        self.description = self._desc_edit.text().strip()
        self.accept()


# --------------------------------------------------------------------------- #
# Assign Projects
# --------------------------------------------------------------------------- #

class AssignProjectDialog(QDialog):
    """Show all projects with checkboxes; apply to one or more MPNs."""

    def __init__(self, mpns: list[str], metadata: ComponentMetadata,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self._mpns = mpns
        self._meta = metadata
        n = len(mpns)
        self.setWindowTitle(
            f"Assign Projects — {mpns[0]}" if n == 1
            else f"Assign Projects — {n} components"
        )
        self.setMinimumWidth(320)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        if len(self._mpns) == 1:
            layout.addWidget(QLabel(f"Projects for <b>{self._mpns[0]}</b>:"))
        else:
            layout.addWidget(QLabel(
                f"Select projects to apply to <b>{len(self._mpns)}</b> components:"
            ))

        self._list = QListWidget()
        layout.addWidget(self._list)

        # Pre-populate
        if len(self._mpns) == 1:
            current_ids = set(self._meta.get_projects_for(self._mpns[0]))
        else:
            sets = [set(self._meta.get_projects_for(m)) for m in self._mpns]
            current_ids = set.intersection(*sets) if sets else set()

        for proj in self._meta.projects:
            item = QListWidgetItem(proj["name"])
            item.setData(Qt.ItemDataRole.UserRole, proj["id"])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if proj["id"] in current_ids
                else Qt.CheckState.Unchecked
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
        selected_ids = []
        for i in range(self._list.count()):
            item = self._list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                selected_ids.append(item.data(Qt.ItemDataRole.UserRole))

        for mpn in self._mpns:
            self._meta.set_projects_for(mpn, selected_ids)
        self._meta.save()
        self.accept()


# --------------------------------------------------------------------------- #
# BOM Export
# --------------------------------------------------------------------------- #

class BomExportDialog(QDialog):
    """
    Preview components in a project and export a JLCPCB-compatible BOM CSV.
    """

    _BOM_COLUMNS = ["MPN", "Manufacturer", "Package", "Description", "JLC No"]

    def __init__(self, project_id: str, metadata: ComponentMetadata,
                 inventory_records: list,   # list[ComponentRecord]
                 parent: QWidget | None = None):
        super().__init__(parent)
        self._pid = project_id
        self._meta = metadata
        self._all_records = {r.mpn: r for r in inventory_records}

        proj = metadata.get_project(project_id)
        self._proj_name = proj["name"] if proj else project_id
        self.setWindowTitle(f"Export BOM — {self._proj_name}")
        self.setMinimumSize(700, 400)

        self._component_mpns = metadata.get_components_for_project(project_id)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        hdr = QLabel(
            f"<b>{self._proj_name}</b> — {len(self._component_mpns)} component(s)"
        )
        layout.addWidget(hdr)

        self._table = QTableWidget()
        self._table.setColumnCount(len(self._BOM_COLUMNS))
        self._table.setHorizontalHeaderLabels(self._BOM_COLUMNS)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.verticalHeader().hide()
        self._table.setShowGrid(False)
        layout.addWidget(self._table)

        self._populate_table()

        btn_row = QHBoxLayout()
        export_btn = QPushButton("Export CSV…")
        close_btn  = QPushButton("Close")
        btn_row.addStretch()
        btn_row.addWidget(export_btn)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        export_btn.clicked.connect(self._on_export)
        close_btn.clicked.connect(self.accept)

    def _populate_table(self) -> None:
        rows = self._component_mpns
        self._table.setRowCount(len(rows))
        for r, mpn in enumerate(rows):
            rec = self._all_records.get(mpn)
            values = [
                mpn,
                rec.manufacturer if rec else "",
                rec.package      if rec else "",
                rec.description  if rec else "",
                rec.jlc_no       if rec else "",
            ]
            for c, val in enumerate(values):
                item = QTableWidgetItem(val)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self._table.setItem(r, c, item)
        self._table.resizeColumnsToContents()

    def _on_export(self) -> None:
        default_name = self._proj_name.replace(" ", "_") + "_BOM.csv"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export BOM CSV",
            str(downloads_dir() / default_name),
            "CSV files (*.csv)"
        )
        if not path:
            return

        rows = self._component_mpns
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            # JLCPCB BOM header
            writer.writerow(["Comment", "Designator", "Footprint",
                              "LCSC Part Number"])
            for mpn in rows:
                rec = self._all_records.get(mpn)
                writer.writerow([
                    rec.description if rec else mpn,
                    mpn,
                    rec.package if rec else "",
                    rec.jlc_no  if rec else "",
                ])

        QMessageBox.information(self, "Exported",
                                f"BOM written to:\n{path}")
