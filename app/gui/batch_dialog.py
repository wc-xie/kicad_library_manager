"""Batch preview and selective, non-destructive updates."""
from __future__ import annotations

from threading import Event

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QHBoxLayout, QHeaderView, QLabel,
    QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from app.importer.batch_update import Options, apply_batch, preview
from app.library.classification import classify
from app.library.inventory import LibraryInventory
from app.library.library_manager import LibraryManager
from app.models.component import ComponentRecord

_LABELS = {"catalog": "Category", "model": "STEP", "footprint": "Footprint", "symbol": "Symbol"}


def _labels(keys):
    return ", ".join(_LABELS.get(key, key.capitalize()) for key in keys)


class BatchWorker(QThread):
    progress = Signal(int, int, str)

    def __init__(self, manager, names, options, plans, parent):
        super().__init__(parent)
        self.manager = manager
        self.names = names
        self.options = options
        self.plans = plans
        self.stop = Event()
        self.result = []
        self.error = ""

    def run(self):
        try:
            if self.plans is None:
                rows = LibraryInventory(self.manager).scan(read_cloud=True)
                self.result = preview([r for r in rows if r.mpn in self.names], self.options,
                                      stop=self.stop, progress=self.progress.emit)
            else:
                self.result = apply_batch(self.manager, self.plans, stop=self.stop,
                                          progress=self.progress.emit)
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__


class BatchDialog(QDialog):
    def __init__(self, manager: LibraryManager, records: list[ComponentRecord], parent=None):
        super().__init__(parent)
        self.manager = manager
        self.names = {r.mpn for r in records}
        self.plans = []
        self.worker = None
        self.summary = ""
        self.find_cad = False
        self.setWindowTitle("Batch Update · EasyEDA")
        self.resize(970, 590)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        title = QLabel("Fill missing information and files")
        font = title.font()
        font.setBold(True)
        font.setPointSize(16)
        title.setFont(font)
        layout.addWidget(title)
        note = QLabel("Existing symbols and manual groups are kept. New symbols enter the primary library with a backup. Details go to "
                      "EasyEDA-Updates. Only components with an LCSC number are queried.")
        note.setWordWrap(True)
        layout.addWidget(note)
        options = QHBoxLayout()
        self.checks = {}
        for key, label in (("info", "Part information"), ("category", "Categories"),
                           ("symbol", "Symbol"), ("footprint", "Footprint"), ("model", "3D model (STEP)")):
            check = QCheckBox(label)
            self.checks[key] = check
            check.setChecked(True)
            check.toggled.connect(self._invalidate)
            options.addWidget(check)
        options.addStretch()
        layout.addLayout(options)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Add", "Component", "LCSC", "Category", "Additions", "Status"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for col, width in enumerate((48, 205, 98, 130, 212)):
            self.table.setColumnWidth(col, width)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemChanged.connect(self._selection)
        self.table.currentCellChanged.connect(self._detail)
        layout.addWidget(self.table, 1)
        self.detail = QLabel()
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.detail.setWordWrap(True)
        self.detail.setMinimumHeight(38)
        self.detail.setMaximumHeight(96)
        layout.addWidget(self.detail)
        self.progress = QProgressBar()
        self.progress.hide()
        layout.addWidget(self.progress)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        self.toggle = QPushButton("Select none")
        self.toggle.clicked.connect(self._toggle)
        buttons.addWidget(self.toggle)
        self.more = QPushButton("Find CAD by MPN…")
        self.more.setAutoDefault(False)
        self.more.clicked.connect(self._more)
        buttons.addWidget(self.more)
        buttons.addStretch()
        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.reject)
        self.preview_btn = QPushButton("Preview changes")
        self.preview_btn.clicked.connect(lambda: self._start(None))
        self.apply_btn = QPushButton("Add selected")
        self.apply_btn.clicked.connect(lambda: self._start(self._selected()))
        for button in (self.close_btn, self.preview_btn, self.apply_btn):
            buttons.addWidget(button)
            button.setAutoDefault(False)
        self.preview_btn.setDefault(True)
        layout.addLayout(buttons)
        self._rows = records
        self._invalidate()

    def _render(self, rows, plans=None, results=None):
        self.table.blockSignals(True)
        self.table.setRowCount(len(rows))
        self.detail.clear()
        for i, rec in enumerate(rows):
            plan = plans[i] if plans else None
            actual = results.get(rec.mpn) if results is not None else None
            category = rec.category
            changes = ""
            detail = []
            status = "Ready to check" if rec.jlc_no else "No LCSC number"
            if plan:
                category = classify(rec, plan.details.get("catalog", rec.catalog))
                changes = _labels(plan.changes)
                detail = [f"{_LABELS.get(k, k.capitalize())} · {v}" for k, v in plan.details.items()]
                if plan.part and plan.part.mpn != rec.mpn:
                    detail.insert(0, f"Online MPN · {plan.part.mpn}")
                status = plan.error or "  ".join(plan.notes) or ("Ready" if changes else "No additions")
                if results is not None and changes:
                    status = "Skipped"
                    if actual:
                        changes = _labels(actual.added)
                        status = "Added" if actual.added else "No additions"
                        if actual.errors:
                            status = ("Partial · " if changes else "Failed · ") + "  ".join(actual.errors)
                        if actual.notes:
                            status += "  " + "  ".join(actual.notes)
            values = ("", rec.mpn, rec.jlc_no or "—", category, changes or "—", status)
            for col, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setToolTip(value)
                if col == 0:
                    if plan and plan.changes and results is None:
                        cell.setCheckState(Qt.CheckState.Checked)
                    else:
                        cell.setFlags(Qt.ItemFlag.NoItemFlags)
                if col == 5:
                    text = "    ".join([status, *detail])
                    cell.setToolTip(text)
                self.table.setItem(i, col, cell)
        self.table.blockSignals(False)
        self._detail()

    def _detail(self, *args):
        cell = self.table.item(self.table.currentRow(), 5)
        self.detail.setText(cell.toolTip() if cell else "Select a row to review details.")

    def _invalidate(self):
        self.plans = []
        self._render(self._rows)
        self.apply_btn.setEnabled(False)
        self.toggle.setEnabled(False)
        count = sum(bool(r.jlc_no) for r in self._rows)
        self.status.setText(f"{len(self._rows)} components · {count} with an LCSC number · Preview checks standalone footprints too")
        self.preview_btn.setEnabled(bool(self.names) and any(c.isChecked() for c in self.checks.values()))

    def _selected(self):
        return [p for i, p in enumerate(self.plans)
                if p.changes and self.table.item(i, 0).checkState() == Qt.CheckState.Checked]

    def _selection(self):
        if self.worker:
            return
        n = len(self._selected())
        total = sum(bool(p.changes) for p in self.plans)
        errors = sum(bool(p.error) for p in self.plans)
        self.toggle.setText("Select none" if n else "Select all")
        self.toggle.setEnabled(bool(total))
        self.apply_btn.setEnabled(bool(n))
        self.status.setText(f"{n} of {total} updates selected · {len(self.plans) - total - errors} unchanged or skipped · {errors} errors")

    def _toggle(self):
        state = Qt.CheckState.Unchecked if self._selected() else Qt.CheckState.Checked
        self.table.blockSignals(True)
        for i, p in enumerate(self.plans):
            if p.changes:
                self.table.item(i, 0).setCheckState(state)
        self.table.blockSignals(False)
        self._selection()

    def _start(self, plans):
        if self.worker or plans == []:
            return
        for widget in (*self.checks.values(), self.more, self.preview_btn, self.apply_btn, self.table, self.toggle):
            widget.setEnabled(False)
        self.progress.setRange(0, 0)
        self.progress.show()
        self.close_btn.setText("Stop")
        self.status.setText("Checking LCSC numbers…" if plans is None else "Adding missing files…")
        options = Options(**{key: box.isChecked() for key, box in self.checks.items()})
        self.worker = BatchWorker(self.manager, self.names, options, plans, self)
        self.worker.progress.connect(self._progress)
        self.worker.finished.connect(self._finished)
        self.worker.start()

    def _progress(self, done, total, name):
        if not self.worker or self.worker.stop.is_set():
            return
        self.progress.setRange(0, total)
        self.progress.setValue(done)
        self.status.setText(f"{done} / {total}   {name}")

    def _finished(self):
        job = self.worker
        self.worker = None
        job.deleteLater()
        self.progress.hide()
        for widget in (*self.checks.values(), self.more, self.preview_btn, self.close_btn, self.table):
            widget.setEnabled(True)
        self.close_btn.setText("Close")
        if job.error:
            self._invalidate()
            self.status.setText(job.error)
        elif job.plans is None:
            if job.stop.is_set():
                self._invalidate()
                self.status.setText("Preview stopped. No changes made.")
                return
            self.plans = sorted(job.result, key=lambda p: (not p.changes, not p.error))
            self._rows = [p.record for p in self.plans]
            self._render(self._rows, self.plans)
            self._selection()
        else:
            self._render(self._rows, self.plans, {r.name: r for r in job.result})
            total = sum(bool(r.added) for r in job.result)
            failed = sum(bool(r.errors) for r in job.result)
            prefix = "Stopped · " if job.stop.is_set() else ""
            noun = "component" if total == 1 else "components"
            self.summary = f"{prefix}{total} {noun} updated · {failed} with errors · Existing definitions preserved"
            self.status.setText(self.summary)
            self.plans = []
            self.preview_btn.setText("Check again")

    def _more(self):
        if not self.worker:
            self.find_cad = True
            self.accept()

    def reject(self):
        if self.worker:
            self.worker.stop.set()
            self.close_btn.setEnabled(False)
            self.status.setText("Stopping after active requests. Completed additions are kept.")
            return
        super().reject()
