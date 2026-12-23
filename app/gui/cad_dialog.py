"""One review queue for official website downloads, saved archives and EasyEDA."""
from __future__ import annotations

import tempfile
from functools import partial
from pathlib import Path
from threading import Event

from PySide6.QtCore import Qt, QStandardPaths, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QSplitter,
    QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from app.gui.cad_preview import Drawing, planar, wireframe
from app.importer.cad import EXT, KINDS, PORTALS, catalog, portal_url, stage_easy
from app.importer.cad_batch import Match, apply, exact, match_online, needs, scan
from app.library.inventory import LibraryInventory
from app.models.component import ComponentRecord


def button(text, callback):
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.clicked.connect(lambda: callback())
    return b


def label(text=""):
    view = QLabel(text)
    view.setTextFormat(Qt.TextFormat.PlainText)
    view.setWordWrap(True)
    view.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return view


def table(headers):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setAlternatingRowColors(True)
    t.setShowGrid(False)
    t.verticalHeader().hide()
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    t.horizontalHeader().setStretchLastSection(True)
    return t


def row(t, index, fields):
    for col, value in enumerate(fields):
        item = QTableWidgetItem(str(value))
        item.setToolTip(str(value))
        t.setItem(index, col, item)


class Job(QThread):
    progress = Signal(int, int, str)

    def __init__(self, owner, fn):
        super().__init__(owner)
        self.fn = fn
        self.cancel = Event()
        self.error = ""
        self.value = None

    def run(self):
        try:
            self.value = self.fn(self.cancel, self.progress.emit)
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__


class CadDialog(QDialog):
    def __init__(self, manager, records, parent=None, scope=None, initial=""):
        super().__init__(parent)
        self.manager, self.rows = manager, records
        self.scope = None if scope is None else {r.mpn for r in scope}
        self.temp = tempfile.TemporaryDirectory(prefix="klm-cad-")
        self.folder = Path(self.temp.name)
        self.downloads = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation))
        self.matches, self.messages, self.hits, self.preview_cache = [], [], [], {}
        self.job = None
        self.summary = ""
        self.setWindowTitle("Find CAD · SnapEDA, Ultra Librarian & EasyEDA")
        self.resize(1060, 655)
        self.setMinimumSize(855, 545)
        self.setAcceptDrops(True)
        layout = QVBoxLayout(self)
        self.body = QWidget()
        box = QVBoxLayout(self.body)
        box.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.body, 1)
        top = QHBoxLayout()
        self.query = QLineEdit(initial)
        self.query.setClearButtonEnabled(True)
        self.query.setPlaceholderText("MPN, manufacturer, keyword or LCSC number")
        self.query.returnPressed.connect(self.search)
        top.addWidget(self.query, 1)
        top.addWidget(button("Search JLCPCB", self.search))
        for provider in PORTALS:
            top.addWidget(button(provider + " ↗", partial(self.open_provider, provider)))
        box.addLayout(top)
        box.addWidget(label("Select a missing part or type a search. Download a KiCad ZIP or STEP in your browser. "
                            "The website may require sign-in. Review files here before adding them."))
        controls = QHBoxLayout()
        controls.addWidget(button("Add files…", self.choose))
        controls.addWidget(button("Scan folder…", self.choose_folder))
        controls.addWidget(button("Saved ZIPs", self.saved))
        controls.addStretch()
        self.watch = QCheckBox("Watch new files in Downloads")
        self.watch.setToolTip("Preview new ZIP, STEP and KiCad files while this window is open. No automatic writes.")
        self.watch.toggled.connect(self.watching)
        controls.addWidget(self.watch)
        box.addLayout(controls)
        self.tabs = QTabWidget()
        box.addWidget(self.tabs, 1)
        self.queue = table(["MPN", "Manufacturer", "LCSC", "Missing"])
        self.queue.setColumnWidth(0, 280)
        self.queue.setColumnWidth(1, 200)
        self.queue.currentCellChanged.connect(self.selected_gap)
        self.tabs.addTab(self.queue, "Library gaps")
        self.results = table(["MPN", "Brand", "LCSC", "Package", "Description"])
        self.results.setColumnWidth(0, 210)
        self.results.setColumnWidth(1, 145)
        self.results.setColumnWidth(3, 160)
        self.results.cellDoubleClicked.connect(lambda *_: self.fetch_hit())
        self.tabs.addTab(self.results, "JLCPCB")
        split = QSplitter()
        self.review = table(["Add", "Target MPN", "New files", "Status"])
        for i, width in enumerate((46, 185, 158)):
            self.review.setColumnWidth(i, width)
        self.review.currentCellChanged.connect(self.show_match)
        self.review.itemChanged.connect(self.select_match)
        split.addWidget(self.review)
        side = QWidget()
        side.setMinimumWidth(280)
        side.setMaximumWidth(402)
        right = QVBoxLayout(side)
        right.setContentsMargins(8, 5, 5, 5)
        target = QHBoxLayout()
        self.target = QComboBox()
        self.target.setEditable(True)
        self.target.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.target.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.target.addItems([r.mpn for r in records])
        target.addWidget(self.target, 1)
        target.addWidget(button("Set target", self.retarget))
        right.addLayout(target)
        self.choices = {}
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        for kind, title in KINDS.items():
            combo = QComboBox()
            combo.setMinimumContentsLength(12)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.activated.connect(partial(self.pick, kind))
            form.addRow(title, combo)
            self.choices[kind] = combo
        right.addLayout(form)
        self.view = QComboBox()
        self.view.activated.connect(lambda *_: self.draw())
        right.addWidget(self.view)
        self.drawing = Drawing()
        right.addWidget(self.drawing, 1)
        self.info = label()
        self.info.setMaximumHeight(78)
        right.addWidget(self.info)
        split.addWidget(side)
        split.setSizes([650, 348])
        self.tabs.addTab(split, "Import review")
        actions = QHBoxLayout()
        self.match_btn = button("Match missing parts online…", self.match_gaps)
        self.fetch_btn = button("Preview EasyEDA files", self.fetch_hit)
        self.toggle = button("Select eligible", self.toggle_matches)
        self.clear = button("Clear queue", self.reset)
        for b in (self.match_btn, self.fetch_btn, self.toggle, self.clear):
            actions.addWidget(b)
        actions.addStretch()
        self.apply_btn = button("Add selected", self.commit)
        actions.addWidget(self.apply_btn)
        box.addLayout(actions)
        footer = QHBoxLayout()
        self.status = label("Only missing resources will be added. Existing files stay unchanged.")
        self.status.setMaximumHeight(58)
        footer.addWidget(self.status, 1)
        self.details = button("Details", self.log)
        footer.addWidget(self.details)
        self.close_btn = button("Close", self.reject)
        footer.addWidget(self.close_btn)
        layout.addLayout(footer)
        self.timer = QTimer(self, interval=1800)
        self.timer.timeout.connect(self.poll)
        self.tabs.currentChanged.connect(self.controls)
        self.fill_gaps()
        self.refresh()
        self.query.setFocus()

    def fill_gaps(self):
        self.gaps = [r for r in self.rows if needs(r) and (self.scope is None or r.mpn in self.scope)]
        self.queue.setRowCount(len(self.gaps))
        for i, r in enumerate(self.gaps):
            row(self.queue, i, [r.mpn, r.manufacturer, r.jlc_no, ", ".join(KINDS[k] for k in needs(r))])
        self.target.clear()
        self.target.addItems([r.mpn for r in self.rows])
        self.tabs.setTabText(0, f"Library gaps ({len(self.gaps)})")
        if self.gaps and not self.query.text():
            self.queue.setCurrentCell(0, 0)

    def selected_gap(self, index, *_):
        if 0 <= index < len(self.gaps):
            self.query.setText(self.gaps[index].mpn)

    def controls(self, *_):
        i = self.tabs.currentIndex()
        self.match_btn.setVisible(i == 0)
        self.match_btn.setEnabled(bool(self.gaps))
        self.fetch_btn.setVisible(i == 1)
        self.fetch_btn.setEnabled(bool(self.hits))
        self.toggle.setText("Select none" if any(m.checked for m in self.matches) else "Select eligible")
        self.toggle.setVisible(i == 2)
        self.clear.setVisible(i == 2)
        count = sum(m.checked for m in self.matches)
        self.apply_btn.setEnabled(i == 2 and count > 0)
        self.apply_btn.setText(f"Add selected ({count})")
        self.details.setEnabled(bool(self.messages))

    def run(self, fn, done, text):
        if self.job:
            return
        self.body.setEnabled(False)
        self.close_btn.setText("Stop")
        self.status.setText(text)
        self.job = Job(self, fn)
        self.job.progress.connect(self.progress)
        self.job.finished.connect(self._job_done)
        self.done_fn = done
        self.job.start()

    def progress(self, i, total, text):
        self.status.setText(f"{i+1} / {total}   {text}")

    def _job_done(self):
        job, self.job = self.job, None
        self.body.setEnabled(True)
        self.close_btn.setText("Close")
        if job.error:
            self.messages.append(job.error)
            self.status.setText(job.error)
        else:
            self.done_fn(job.value)
        if job.cancel.is_set():
            self.status.setText("Stopped. Completed items are kept. " + self.status.text())
        self.controls()
        job.deleteLater()

    def reject(self):
        if self.job:
            self.job.cancel.set()
            self.status.setText("Stopping after the active item…")
            return
        self.timer.stop()
        self.temp.cleanup()
        super().reject()

    def open_provider(self, provider):
        try:
            url = portal_url(provider, self.query.text())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        if QDesktopServices.openUrl(QUrl.fromEncoded(url.encode())):
            self.status.setText(f"{provider} opened in the browser. Drop your download here or choose Add files.")
        else:
            self.status.setText("Could not start your browser. " + url)

    def search(self):
        term = self.query.text().strip()
        if not term:
            return
        self.run(lambda *_: catalog(term), self.show_hits, "Searching JLCPCB…")

    def show_hits(self, hits):
        self.hits = hits
        self.results.setRowCount(len(hits))
        for i, hit in enumerate(hits):
            row(self.results, i, [hit.get(k) or "" for k in ("model","brand","lcsc","package","description")])
        self.tabs.setCurrentIndex(1)
        if hits:
            self.results.setCurrentCell(0, 0)
        self.status.setText("Select a result and preview its available files." if hits else
                            "No results or service unavailable. Try SnapEDA or Ultra Librarian.")

    def fetch_hit(self):
        i = self.results.currentRow()
        if i < 0:
            return
        number = self.hits[i]["lcsc"]
        def fetch(*_):
            name, assets, notes = stage_easy(number, self.folder)
            return ([(name, assets)] if assets else []), notes
        self.run(fetch, partial(self.add_groups, auto_new=True), f"Fetching {number}…")

    def match_gaps(self):
        text = (f"Search JLCPCB / EasyEDA for {len(self.gaps)} incomplete records using LCSC numbers "
                "or exact MPNs? This sends these identifiers to the services. Files are staged for review only.")
        if QMessageBox.question(self, "Match missing parts", text) != QMessageBox.StandardButton.Yes:
            return
        self.run(lambda stop, progress: match_online(self.gaps, self.folder, stop, progress),
                 self.add_groups, "Checking exact part numbers…")

    def choose(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Add CAD files", str(self.downloads),
                    "KiCad files (*.zip *.kicad_sym *.kicad_mod *.step *.stp *.STEP *.STP);;All files (*)")
        if paths:
            self.stage([Path(p) for p in paths], auto_new=len(paths) == 1)

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Scan download folder", str(self.downloads))
        if path:
            self.stage(self.files(Path(path)))

    def saved(self):
        self.stage(sorted(self.manager.source_dir.glob("*.zip")))

    def files(self, directory):
        return sorted(p for p in directory.iterdir() if p.suffix.lower() in (*EXT, ".zip")
                      and p.is_file() and not p.name.startswith("."))

    def watching(self, on):
        if on:
            try:
                self.known = set(self.files(self.downloads))
            except OSError as exc:
                self.status.setText(str(exc))
                self.watch.setChecked(False)
                return
            self.waiting = {}
            self.timer.start()
        else:
            self.timer.stop()

    def poll(self):
        if self.job:
            return
        try:
            ready = []
            for path in set(self.files(self.downloads)) - self.known:
                stamp = path.stat()
                key = (stamp.st_size, stamp.st_mtime_ns)
                if stamp.st_size and self.waiting.get(path) == key:
                    ready.append(path)
                self.waiting[path] = key
            if ready:
                self.known.update(ready)
                self.stage(ready)
        except OSError as exc:
            self.status.setText(str(exc))

    def dragEnterEvent(self, event):
        if not self.job and event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not self.job:
            paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
            self.stage(paths, auto_new=len(paths) == 1)

    def stage(self, paths, auto_new=False):
        if not paths:
            self.status.setText("No ZIP or KiCad downloads found in this folder.")
            return
        self.run(lambda stop, progress: scan(paths, self.folder, stop=stop, progress=progress),
                 partial(self.add_groups, auto_new=auto_new), "Inspecting CAD files…")

    def add_groups(self, result, auto_new=False):
        groups, notes = result
        self.messages.extend(notes)
        for name, assets in groups:
            previous = next((m for m in self.matches if m.target.casefold() == name.casefold()), None)
            match = previous or Match(name)
            if not previous:
                self.matches.append(match)
            match.include(assets)
            match.prepare(self.rows, auto_new)
            if self.scope is not None and match.target not in self.scope:
                match.checked = False
        if self.matches:
            self.tabs.setCurrentIndex(2)
        self.refresh()
        self.status.setText(f"Candidates · {len(groups)}    Notices · {len(notes)}    "
                            "Review the target and check rows to include." if groups else
                            "No usable matches. See Details or try another provider.")

    def refresh(self):
        table = self.review
        index = max(0, table.currentRow())
        table.blockSignals(True)
        table.setRowCount(len(self.matches))
        for i, m in enumerate(self.matches):
            files = ", ".join(KINDS[k] for k in m.picks) or "—"
            status = m.status or m.error or m.review or ("Existing" if not m.picks else
                                                        "Fill gaps" if m.existing else "New part")
            row(table, i, ["", m.target, files, status])
            cell = table.item(i, 0)
            if m.picks and not m.error and not m.status:
                cell.setCheckState(Qt.CheckState.Checked if m.checked else Qt.CheckState.Unchecked)
            else:
                cell.setFlags(Qt.ItemFlag.NoItemFlags)
                m.checked = False
        table.blockSignals(False)
        self.tabs.setTabText(2, f"Import review ({len(self.matches)})")
        if self.matches:
            table.blockSignals(True)
            table.setCurrentCell(min(index, len(self.matches)-1), 1)
            table.blockSignals(False)
        self.show_match()
        self.controls()

    def current(self):
        i = self.review.currentRow()
        return self.matches[i] if 0 <= i < len(self.matches) else None

    def show_match(self, *_):
        m = self.current()
        self.view.clear()
        self.target.setEditText(m.target if m else "")
        found = exact(m.target, self.rows) if m else []
        wanted = needs(found[0]) if found else list(KINDS)
        for kind, combo in self.choices.items():
            combo.clear()
            combo.addItem("Skip" if kind in wanted else "Already in library")
            combo.setEnabled(bool(m and kind in wanted and m.options[kind] and not m.status))
            if not m:
                continue
            for asset in m.options[kind]:
                combo.addItem(f"{asset.source} · {asset.name}", asset)
                combo.setItemData(combo.count()-1, asset.origin, Qt.ItemDataRole.ToolTipRole)
                self.view.addItem(f"{KINDS[kind]} · {asset.source} · {asset.name}", asset)
                if m.picks.get(kind) == asset:
                    combo.setCurrentIndex(combo.count()-1)
        self.draw()

    def draw(self):
        asset = self.view.currentData()
        self.info.setText("")
        self.drawing.show_asset(None)
        if not asset:
            return
        desc = f"{len(asset.pins)} pins / pads" if asset.pins else "STEP edges · drag to rotate"
        if asset.package:
            desc += " · " + asset.package
        self.info.setText(desc + "\n" + asset.origin)
        self.info.setToolTip(asset.origin)
        if asset.digest in self.preview_cache:
            self.drawing.show_asset(asset, self.preview_cache[asset.digest])
        elif asset.kind == "model" and not self.job:
            self.run(lambda *_: wireframe(asset.path), partial(self.display_model, asset), "Reading STEP edges…")
        elif asset.kind != "model":
            try:
                self.drawing.show_asset(asset, planar(asset))
            except Exception:
                pass

    def display_model(self, asset, lines):
        self.preview_cache = {asset.digest: lines}
        self.drawing.show_asset(asset, lines)
        self.status.setText(self.summary or "STEP edge preview. Verify scale, alignment and rotation in KiCad.")

    def retarget(self):
        m = self.current()
        if not m:
            return
        name = self.target.currentText().strip()
        if any(other != m and other.target.casefold() == name.casefold() for other in self.matches):
            self.status.setText("That target already has a row in this batch.")
            return
        m.target = name
        m.prepare(self.rows)
        m.checked = False
        self.refresh()

    def pick(self, kind, index):
        m = self.current()
        if index:
            m.picks[kind] = self.choices[kind].itemData(index)
        else:
            m.picks.pop(kind, None)
        rec = next(iter(exact(m.target, self.rows)), ComponentRecord(m.target))
        m.evaluate(rec)
        m.checked = False
        self.refresh()
        for i in range(self.view.count()):
            if self.view.itemData(i) == m.picks.get(kind):
                self.view.setCurrentIndex(i)
                self.draw()
                break

    def select_match(self, item):
        if item.column() == 0:
            self.matches[item.row()].checked = item.checkState() == Qt.CheckState.Checked
            self.controls()

    def toggle_matches(self):
        clear = any(m.checked for m in self.matches)
        for m in self.matches:
            m.checked = bool(not clear and m.existing and m.picks and not m.error and not m.status
                             and "differs" not in m.review and "Choose" not in m.review
                             and (self.scope is None or m.target in self.scope))
        self.refresh()

    def reset(self):
        self.matches.clear()
        self.preview_cache.clear()
        self.refresh()
        self.tabs.setCurrentIndex(0)
        self.status.setText("Queue cleared. Original downloads kept.")

    def commit(self):
        selected = [m for m in self.matches if m.checked]
        if not selected:
            return
        def save(stop, progress):
            result = apply(self.manager, selected, stop, progress)
            return result, LibraryInventory(self.manager).scan()
        self.run(save, self.applied, "Checking the current library…")

    def applied(self, value):
        results, self.rows = value
        self.fill_gaps()
        by_name = {r.name:r for r in results}
        for m in self.matches:
            if m.target in by_name:
                r = by_name[m.target]
                m.checked = False
                m.status = " · ".join(r.errors) or ("Added" if r.added else "Already present")
                self.messages.append(f"{r.name} · {m.status} · " + ", ".join(r.added + r.notes))
        count = sum(bool(r.added) for r in results)
        errors = sum(bool(r.errors) for r in results)
        self.summary = f"{count} updated · {errors} with errors · Existing files preserved"
        self.refresh()
        self.status.setText(self.summary)

    def log(self):
        box = QMessageBox(self)
        box.setText("CAD import details")
        box.setDetailedText("\n".join(self.messages))
        box.exec()
