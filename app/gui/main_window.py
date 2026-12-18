"""
MainWindow — the root QMainWindow for the KiCad Library Manager.
"""
from __future__ import annotations

import subprocess
from collections import Counter
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QDragEnterEvent, QDropEvent, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QSizePolicy, QStatusBar, QToolBar, QVBoxLayout, QWidget,
)

from app.config import AppConfig
from app.gui.component_table import ComponentTable
from app.gui.batch_dialog import BatchDialog
from app.gui.conflict_dialog import ConflictDialog
from app.gui.edit_dialog import EditDialog
from app.gui.easyeda_dialog import EasyedaDialog
from app.importer.easyeda import normalize_number
from app.gui.group_dialog import AssignGroupDialog, ManageGroupsDialog
from app.gui.import_dialog import ImportDialog
from app.gui.migration_wizard import MigrationWizard
from app.gui.project_dialog import (
    AssignProjectDialog, BomExportDialog, ManageProjectsDialog,
)
from app.gui.settings_dialog import SettingsDialog
from app.gui.sidebar import LibrarySidebar
from app.gui.workers import ImportWorker
from app.importer.migration_scanner import MigrationScanner
from app.importer.zip_inspector import ZipInspector
from app.library.inventory import LibraryInventory
from app.library.library_manager import LibraryManager
from app.models.component import ComponentRecord
from app.models.results import ImportResult
from app.parsers.sexp import SExpParseError


class MainWindow(QMainWindow):

    def __init__(self, config: AppConfig):
        super().__init__()
        self._config = config
        self._manager = LibraryManager(config)
        self._inventory = LibraryInventory(self._manager)
        self._inspector = ZipInspector()
        self._worker: ImportWorker | None = None

        # Active sidebar filter state
        self._sidebar_kind: str = "all"
        self._sidebar_name: str = ""

        self.setWindowTitle("KiCad Library Manager")
        self.setMinimumSize(1100, 640)
        self.resize(1340, 750)
        self.setAcceptDrops(True)

        self._build_ui()
        self._refresh_table()

    # ------------------------------------------------------------------ #
    # UI construction
    # ------------------------------------------------------------------ #

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Toolbar
        toolbar = QToolBar("Main Toolbar")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        self._easyeda_action = QAction("EasyEDA…", self)
        self._easyeda_action.setShortcut(QKeySequence("Ctrl+L"))
        self._easyeda_action.setToolTip("Search EasyEDA by LCSC number and download KiCad files")
        self._easyeda_action.triggered.connect(self._on_easyeda)
        toolbar.addAction(self._easyeda_action)
        self._batch_action = QAction("Batch Update…", self)
        self._batch_action.setShortcut(QKeySequence("Ctrl+Shift+L"))
        self._batch_action.setToolTip("Fill missing data and files from LCSC numbers")
        self._batch_action.triggered.connect(self._on_batch)
        toolbar.addAction(self._batch_action)
        toolbar.addSeparator()

        import_action = QAction("Import ZIP…", self)
        import_action.setShortcut(QKeySequence("Ctrl+O"))
        import_action.triggered.connect(self._on_import)
        toolbar.addAction(import_action)

        toolbar.addSeparator()

        migrate_action = QAction("Migrate Existing…", self)
        migrate_action.triggered.connect(self._on_migrate)
        toolbar.addAction(migrate_action)

        toolbar.addSeparator()

        self._edit_action = QAction("Edit…", self)
        self._edit_action.setShortcut(QKeySequence("Return"))
        self._edit_action.setEnabled(False)
        self._edit_action.triggered.connect(self._on_edit)
        toolbar.addAction(self._edit_action)

        self._delete_action = QAction("Delete", self)
        self._delete_action.setShortcut(QKeySequence.StandardKey.Delete)
        self._delete_action.setEnabled(False)
        self._delete_action.triggered.connect(self._on_delete)
        toolbar.addAction(self._delete_action)

        toolbar.addSeparator()

        groups_action = QAction("Groups…", self)
        groups_action.triggered.connect(self._on_manage_groups)
        toolbar.addAction(groups_action)

        projects_action = QAction("Projects…", self)
        projects_action.triggered.connect(self._on_manage_projects)
        toolbar.addAction(projects_action)

        toolbar.addSeparator()

        settings_action = QAction("Settings…", self)
        settings_action.triggered.connect(self._on_settings)
        toolbar.addAction(settings_action)

        # Spacer + search
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(spacer)
        toolbar.addWidget(QLabel("Search: "))
        self._search_box = QLineEdit()
        self._search_box.setPlaceholderText("Filter by MPN, LCSC…")
        self._search_box.setClearButtonEnabled(True)
        self._search_box.setMaximumWidth(220)
        self._search_box.textChanged.connect(self._on_search)
        toolbar.addWidget(self._search_box)

        # Component table
        self._table = ComponentTable()
        self._table.doubleClicked.connect(self._on_edit)
        self._table.selectionModel().selectionChanged.connect(self._on_selection_changed)
        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._on_context_menu)
        layout.addWidget(self._table)

        # Status bar
        self._status = QStatusBar()
        self.setStatusBar(self._status)
        self._status.showMessage("Ready")

        # Sidebar dock
        self._sidebar = LibrarySidebar(self)
        self._sidebar.filter_changed.connect(self._on_sidebar_filter)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self._sidebar)
        self.resizeDocks([self._sidebar], [185], Qt.Orientation.Horizontal)

    # ------------------------------------------------------------------ #
    # Selection handling
    # ------------------------------------------------------------------ #

    def _on_selection_changed(self) -> None:
        records = self._table.selected_records()
        n = len(records)
        self._edit_action.setEnabled(n == 1)
        self._delete_action.setEnabled(n >= 1)
        if n == 1:
            r = records[0]
            parts = []
            if r.manufacturer: parts.append(r.manufacturer)
            if r.package:      parts.append(r.package)
            if r.jlc_no:       parts.append(f"LCSC: {r.jlc_no}")
            detail = "  |  ".join(parts) if parts else ""
            self._status.showMessage(f"{r.mpn}  {detail}")
        elif n > 1:
            self._status.showMessage(f"{n} components selected")

    # ------------------------------------------------------------------ #
    # Context menu (right-click)
    # ------------------------------------------------------------------ #

    def _on_context_menu(self, pos) -> None:
        records = self._table.selected_records()
        if not records:
            return

        menu = QMenu(self)

        if len(records) == 1:
            edit_act = menu.addAction("Edit…")
            edit_act.triggered.connect(self._on_edit)
            refresh = menu.addAction("Update from EasyEDA…")
            refresh.setEnabled(self._worker is None)
            refresh.triggered.connect(lambda: self._show_easyeda(target=records[0]))
            menu.addSeparator()

        batch = menu.addAction(f"Batch Update Selected ({len(records)})…")
        batch.setEnabled(self._worker is None)
        batch.triggered.connect(lambda: self._show_batch(records))
        menu.addSeparator()

        assign_grp_act = menu.addAction("Assign to Group…")
        assign_grp_act.triggered.connect(self._on_assign_group)

        assign_proj_act = menu.addAction("Assign to Project…")
        assign_proj_act.triggered.connect(self._on_assign_project)

        menu.addSeparator()

        del_act = menu.addAction(
            f"Delete {len(records)} component{'s' if len(records) > 1 else ''}…"
        )
        del_act.triggered.connect(self._on_delete)

        menu.addSeparator()
        open_act = menu.addAction("Open Library Folder in Finder")
        open_act.triggered.connect(self._on_open_finder)

        menu.exec(self._table.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------ #
    # Drag and drop
    # ------------------------------------------------------------------ #

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            if any(u.toLocalFile().lower().endswith(".zip")
                   for u in event.mimeData().urls()):
                event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            path = Path(url.toLocalFile())
            if path.suffix.lower() == ".zip":
                self._start_import(path)
                break

    # ------------------------------------------------------------------ #
    # Actions — import / migrate / settings
    # ------------------------------------------------------------------ #

    def _on_batch(self) -> None:
        self._show_batch(self._records)

    def _show_batch(self, records) -> None:
        if self._worker is not None:
            return
        dlg = BatchDialog(self._manager, records, parent=self)
        dlg.exec()
        self._refresh_table()
        if dlg.summary:
            self._status.showMessage(dlg.summary)
        dlg.deleteLater()

    def _on_easyeda(self) -> None:
        try:
            initial = normalize_number(self._search_box.text())
        except ValueError:
            initial = ""
        self._show_easyeda(initial=initial)

    def _show_easyeda(self, target=None, initial="") -> None:
        if self._worker is not None:
            return
        dialog = EasyedaDialog(self._manager, self._records, target, initial, parent=self)
        if dialog.exec() == EasyedaDialog.DialogCode.Accepted:
            self._refresh_table()
            self._table.select_component(dialog.name.text().strip())
            self._status.showMessage(dialog.summary)
        dialog.deleteLater()

    def _on_import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Open KiCad Component ZIP",
            str(Path.home() / "Downloads"), "ZIP files (*.zip)"
        )
        if path:
            self._start_import(Path(path))

    def _start_import(self, zip_path: Path) -> None:
        try:
            contents = self._inspector.inspect(zip_path)
        except Exception as exc:
            QMessageBox.critical(self, "Invalid ZIP", str(exc))
            return

        already_exists = self._manager.has_symbol(contents.candidate_mpn)
        dlg = ImportDialog(contents, already_exists=already_exists, parent=self)
        if dlg.exec() != ImportDialog.DialogCode.Accepted:
            return

        mpn = dlg.confirmed_mpn
        overwrite = dlg.overwrite

        if self._manager.has_symbol(mpn) and not overwrite:
            conflict = ConflictDialog(mpn, parent=self)
            if conflict.exec() != ConflictDialog.DialogCode.Accepted:
                return
            overwrite = conflict.overwrite

        self._status.showMessage(f"Importing {mpn}…")
        self._worker = ImportWorker(
            manager=self._manager,
            config=self._config,
            zip_path=zip_path,
            confirmed_mpn=mpn,
            sym_entry=dlg.selected_sym_entry,
            mod_entry=dlg.selected_mod_entry,
            model_entry=dlg.selected_model_entry,
            overwrite=overwrite,
        )
        self._easyeda_action.setEnabled(False)
        self._batch_action.setEnabled(False)
        self._worker.finished.connect(self._on_import_finished)
        self._worker.start()

    def _on_import_finished(self, result: ImportResult) -> None:
        if result.success:
            parts = []
            if result.written_sym:   parts.append("symbol")
            if result.written_mod:   parts.append("footprint")
            if result.written_model: parts.append("3D model")
            msg = f"✓ Imported {result.mpn} ({', '.join(parts)})"
            if result.warnings:
                msg += "  ⚠ " + "; ".join(result.warnings)
            self._status.showMessage(msg)
        else:
            err = "; ".join(result.errors)
            self._status.showMessage(f"✗ Import failed: {err}")
            QMessageBox.critical(self, "Import Failed", err)
        self._refresh_table()
        self._worker = None
        self._easyeda_action.setEnabled(True)
        self._batch_action.setEnabled(True)

    def _on_edit(self) -> None:
        rec = self._table.selected_record()
        if rec is None:
            return
        dlg = EditDialog(rec, self._manager, parent=self)
        if dlg.exec() == EditDialog.DialogCode.Accepted:
            self._refresh_table()
            self._status.showMessage(f"✓ Saved {rec.mpn}")

    def _on_delete(self) -> None:
        records = self._table.selected_records()
        if not records:
            return
        n = len(records)
        names = ", ".join(r.mpn for r in records[:3])
        if n > 3:
            names += f" … (+{n - 3} more)"
        reply = QMessageBox.question(
            self, "Delete Components",
            f"Remove <b>{names}</b> from the library?<br>"
            "This will delete their symbol, footprint, and 3D model files.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        meta = self._manager.get_metadata()
        for rec in records:
            self._manager.remove_component(rec.mpn)
            meta.purge_mpn(rec.mpn)

        sym_lib = self._manager.get_sym_library()
        sym_lib.save()
        meta.save()

        self._status.showMessage(
            f"Deleted {n} component{'s' if n > 1 else ''}"
        )
        self._refresh_table()

    def _on_migrate(self) -> None:
        scanner = MigrationScanner(self._manager)
        candidates = scanner.scan()
        if not candidates:
            QMessageBox.information(
                self, "No Components Found",
                "No unmigrated component folders were found in the library root."
            )
            return
        wizard = MigrationWizard(self._manager, self._config, candidates, parent=self)
        wizard.exec()
        self._refresh_table()

    def _on_settings(self) -> None:
        dlg = SettingsDialog(self._config, parent=self)
        if dlg.exec() == SettingsDialog.DialogCode.Accepted:
            self._manager = LibraryManager(self._config)
            self._inventory = LibraryInventory(self._manager)
            self._refresh_table()

    # ------------------------------------------------------------------ #
    # Actions — groups & projects
    # ------------------------------------------------------------------ #

    def _on_manage_groups(self) -> None:
        meta = self._manager.get_metadata()
        dlg = ManageGroupsDialog(meta, parent=self)
        dlg.exec()
        self._refresh_table()

    def _on_manage_projects(self) -> None:
        meta = self._manager.get_metadata()
        dlg = ManageProjectsDialog(meta, parent=self)
        dlg.exec()
        self._refresh_table()

    def _on_assign_group(self) -> None:
        records = self._table.selected_records()
        if not records:
            return
        meta = self._manager.get_metadata()
        if not meta.groups:
            QMessageBox.information(
                self, "No Groups",
                "No groups defined yet. Use Groups… to create some first."
            )
            return
        dlg = AssignGroupDialog([r.mpn for r in records], meta, parent=self)
        if dlg.exec() == AssignGroupDialog.DialogCode.Accepted:
            self._refresh_table()

    def _on_assign_project(self) -> None:
        records = self._table.selected_records()
        if not records:
            return
        meta = self._manager.get_metadata()
        if not meta.projects:
            QMessageBox.information(
                self, "No Projects",
                "No projects defined yet. Use Projects… to create some first."
            )
            return
        dlg = AssignProjectDialog([r.mpn for r in records], meta, parent=self)
        if dlg.exec() == AssignProjectDialog.DialogCode.Accepted:
            self._refresh_table()

    # ------------------------------------------------------------------ #
    # Sidebar filter
    # ------------------------------------------------------------------ #

    def _on_sidebar_filter(self, kind: str, name: str) -> None:
        self._sidebar_kind = kind
        self._sidebar_name = name
        self._table.set_sidebar_filter(kind, name)

    def _on_search(self, text: str) -> None:
        self._table.set_filter(text)

    def _on_open_finder(self) -> None:
        subprocess.Popen(["open", str(self._manager.library_root)])

    # ------------------------------------------------------------------ #
    # Data refresh
    # ------------------------------------------------------------------ #

    def _refresh_table(self) -> None:
        try:
            records = self._inventory.scan()
        except (OSError, ValueError, IndexError, SExpParseError) as exc:
            # Never act on a partially read library, e.g. during cloud sync.
            self._records = []
            self._table.load([])
            self._status.showMessage(f"Library unavailable. Check Settings and reload. {exc}")
            return
        self._records = records
        self._table.load(records)
        self._on_selection_changed()

        # Reapply sidebar filter (persists across refreshes)
        self._table.set_sidebar_filter(self._sidebar_kind, self._sidebar_name)

        # Rebuild sidebar counts
        meta = self._manager.get_metadata()
        counts: dict = {"__all__": len(records), "categories": Counter(r.category for r in records)}
        if self._sidebar_kind == "category" and self._sidebar_name not in counts["categories"]:
            self._on_sidebar_filter("all", "")
        for grp in meta.groups:
            counts[("group", grp)] = sum(1 for r in records if grp in r.groups)
        for proj in meta.projects:
            counts[("project", proj["name"])] = sum(
                1 for r in records if proj["name"] in r.projects
            )
        self._sidebar.refresh(meta, counts)

        n = len(records)
        self._status.showMessage(f"{n} component{'s' if n != 1 else ''} in library")
