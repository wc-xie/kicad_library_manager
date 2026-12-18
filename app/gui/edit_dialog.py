"""
EditDialog — view and edit a component's metadata stored in the symbol library.

Editable fields:
  - Manufacturer  → property "MF"
  - Package       → property "PACKAGE"
  - Description   → property "Description"
  - JLC No        → property "LCSC"  (standard key used by JLCPCB import tools)
  - Datasheet     → property "Datasheet"

Also edits group and project membership stored in metadata.json.

MPN is shown but not editable here (rename is a heavier operation).
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QGroupBox,
    QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QVBoxLayout,
)

from app.library.library_manager import LibraryManager
from app.models.component import ComponentRecord


class EditDialog(QDialog):
    """Edit symbol metadata and group/project tags for a single component."""

    def __init__(
        self,
        record: ComponentRecord,
        manager: LibraryManager,
        parent=None,
    ):
        super().__init__(parent)
        self._record = record
        self._manager = manager
        self.setWindowTitle(f"Edit Component — {record.mpn}")
        self.setMinimumWidth(460)
        self._build_ui()
        self._load_values()

    # ------------------------------------------------------------------ #
    # UI
    # ------------------------------------------------------------------ #

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        # MPN (read-only)
        mpn_box = QGroupBox("Component")
        mpn_form = QFormLayout(mpn_box)
        self._mpn_label = QLabel(self._record.mpn)
        self._mpn_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        mpn_form.addRow("MPN:", self._mpn_label)
        layout.addWidget(mpn_box)

        # Editable properties
        props_box = QGroupBox("Properties")
        form = QFormLayout(props_box)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self._mfr_edit       = QLineEdit()
        self._pkg_edit        = QLineEdit()
        self._desc_edit       = QLineEdit()
        self._jlc_edit        = QLineEdit()
        self._datasheet_edit  = QLineEdit()

        self._jlc_edit.setPlaceholderText("e.g. C123456")

        form.addRow("Manufacturer:",   self._mfr_edit)
        form.addRow("Package:",        self._pkg_edit)
        form.addRow("Description:",    self._desc_edit)
        form.addRow("JLC No (LCSC):",  self._jlc_edit)
        form.addRow("Datasheet URL:",  self._datasheet_edit)
        layout.addWidget(props_box)

        # Groups
        grp_box = QGroupBox("Groups")
        grp_layout = QVBoxLayout(grp_box)
        self._groups_list = QListWidget()
        self._groups_list.setMaximumHeight(120)
        grp_layout.addWidget(self._groups_list)
        layout.addWidget(grp_box)

        # Projects
        proj_box = QGroupBox("Projects")
        proj_layout = QVBoxLayout(proj_box)
        self._projects_list = QListWidget()
        self._projects_list.setMaximumHeight(120)
        proj_layout.addWidget(self._projects_list)
        layout.addWidget(proj_box)

        # Status / footprint reference (read-only info)
        info_box = QGroupBox("Library References")
        info_form = QFormLayout(info_box)
        lib_name = self._manager._config.kicad_sym_lib_name
        owner = self._record.symbol_library or lib_name
        ref = self._record.footprint_ref or f"{lib_name}:{self._record.mpn}"
        info_form.addRow("Symbol ref:", QLabel(f"{owner}:{self._record.mpn}" if self._record.has_symbol else "Missing"))
        info_form.addRow("Footprint ref:", QLabel(ref))
        info_form.addRow("Category:", QLabel(self._record.catalog or self._record.category))
        var = self._manager._config.path_variable_name
        model = self._manager.existing_model(self._record.mpn)
        info_form.addRow("3D model:", QLabel(f"${{{var}}}/3dmodels/{model.name}" if model else "Missing"))
        layout.addWidget(info_box)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save |
            QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _load_values(self) -> None:
        """Load current values from the symbol library and metadata into the form."""
        self._mfr_edit.setText(self._record.manufacturer)
        self._pkg_edit.setText(self._record.package)
        self._desc_edit.setText(self._record.description)
        self._jlc_edit.setText(self._record.jlc_no)
        self._datasheet_edit.setText(self._record.datasheet)

        meta = self._manager.get_metadata()
        current_groups   = set(meta.get_groups_for(self._record.mpn))
        current_proj_ids = set(meta.get_projects_for(self._record.mpn))

        for grp in meta.groups:
            item = QListWidgetItem(grp)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if grp in current_groups
                else Qt.CheckState.Unchecked
            )
            self._groups_list.addItem(item)

        for proj in meta.projects:
            item = QListWidgetItem(proj["name"])
            item.setData(Qt.ItemDataRole.UserRole, proj["id"])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if proj["id"] in current_proj_ids
                else Qt.CheckState.Unchecked
            )
            self._projects_list.addItem(item)

    # ------------------------------------------------------------------ #
    # Save
    # ------------------------------------------------------------------ #

    def _save(self) -> None:
        sym_lib = self._manager.symbol_owner(self._record.mpn)
        sym = sym_lib.get_symbol(self._record.mpn)
        meta = self._manager.get_metadata()
        if sym is None:
            # A footprint or STEP can be assigned an LCSC number before it has a symbol.
            info = meta.components.setdefault(self._record.mpn, {}).setdefault("easyeda", {})
            info.update(number=self._jlc_edit.text().strip(), manufacturer=self._mfr_edit.text().strip(),
                        package=self._pkg_edit.text().strip(), description=self._desc_edit.text().strip(),
                        datasheet=self._datasheet_edit.text().strip())
        else:
            mfr_key = "MF" if sym.get_property("MF") is not None else "Manufacturer"
            pkg_key = "PACKAGE" if sym.get_property("PACKAGE") is not None else "Package"
            sym.set_property(mfr_key, self._mfr_edit.text().strip())
            sym.set_property(pkg_key, self._pkg_edit.text().strip())
            sym.set_property("Description", self._desc_edit.text().strip())
            sym.set_property("LCSC", self._jlc_edit.text().strip())
            sym.set_property("Datasheet", self._datasheet_edit.text().strip())

        # Groups
        selected_groups = []
        for i in range(self._groups_list.count()):
            item = self._groups_list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                selected_groups.append(item.text())

        # Projects
        selected_pids = []
        for i in range(self._projects_list.count()):
            item = self._projects_list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                selected_pids.append(item.data(Qt.ItemDataRole.UserRole))

        meta.set_groups_for(self._record.mpn, selected_groups)
        meta.set_projects_for(self._record.mpn, selected_pids)

        try:
            if sym is not None:
                sym_lib.save()
            meta.save()
            self.accept()
        except Exception as exc:
            QMessageBox.critical(self, "Save Failed", str(exc))
