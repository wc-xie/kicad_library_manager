"""Look up an LCSC part, preview the online data and select library changes."""
from __future__ import annotations

from functools import partial

from PySide6.QtCore import QObject, QThreadPool, QTimer, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QMouseEvent, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QProgressBar, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from app.importer.easyeda import EasyPart, lookup, normalize_number, validate_name
from app.importer.easyeda_importer import ImportChoices, import_part
from app.library.library_manager import LibraryManager
from app.models.component import ComponentRecord


class _Task(QObject):
    finished = Signal(object, str)

    def __init__(self, function):
        super().__init__()
        self.function = function

    def run(self):
        try:
            result = self.function()
        except Exception as exc:
            self.finished.emit(None, str(exc) or type(exc).__name__)
        else:
            self.finished.emit(result, "")


def _label(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    label.setWordWrap(True)
    return label


class _Preview(QLabel):
    def mouseDoubleClickEvent(self, event: QMouseEvent):
        if not self.pixmap().isNull():
            zoom = QDialog(self)
            zoom.setWindowTitle(self.toolTip().split(" · ")[0])
            view = QLabel()
            view.setAlignment(Qt.AlignmentFlag.AlignCenter)
            extent = self.screen().availableGeometry().size() * 0.8
            _preview(view, self.svg, self.background, extent.width(), extent.height())
            QVBoxLayout(zoom).addWidget(view)
            zoom.exec()
            zoom.deleteLater()


def _preview(label: QLabel, svg: str, background: str, width=280, height=142):
    label.svg = svg
    label.background = background
    label.setText("Preview unavailable")
    label.setStyleSheet("")
    if not svg:
        return
    renderer = QSvgRenderer(svg.encode("utf-8"))
    if svg and renderer.isValid() and not renderer.viewBoxF().isEmpty():
        size = renderer.viewBoxF().size()
        size.scale(width * 2, height * 2, Qt.AspectRatioMode.KeepAspectRatio)
        image = QPixmap(size.toSize())
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        renderer.render(painter)
        painter.end()
        image.setDevicePixelRatio(2)
        label.setStyleSheet(f"background: {background}; border-radius: 6px;")
        label.setPixmap(image)


class EasyedaDialog(QDialog):
    def __init__(self, manager: LibraryManager, records: list[ComponentRecord],
                 target: ComponentRecord | None = None, initial: str = "", parent=None):
        super().__init__(parent)
        self.manager = manager
        self.records = {r.mpn.casefold(): r for r in records}
        self.target = target
        self.part: EasyPart | None = None
        self.task = None
        self.saving = False
        self.summary = ""
        self.setWindowTitle("EasyEDA · LCSC")
        self.setMinimumWidth(660)
        self.setSizeGripEnabled(True)
        self._build()
        self.number.setText(target.jlc_no if target else initial)
        self.number.setFocus()
        self.number.selectAll()
        if self.number.text():
            QTimer.singleShot(0, self._search)

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        row = QHBoxLayout()
        row.addWidget(QLabel("LCSC number"))
        self.number = QLineEdit()
        self.number.setPlaceholderText("C2040 or 2040")
        self.number.setClearButtonEnabled(True)
        self.number.textChanged.connect(self._reset)
        row.addWidget(self.number)
        self.find = QPushButton("Search")
        self.find.setAutoDefault(False)
        self.number.returnPressed.connect(self._search)
        self.find.clicked.connect(self._search)
        row.addWidget(self.find)
        layout.addLayout(row)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        layout.addWidget(self.progress)
        self.status = _label()
        layout.addWidget(self.status)

        self.panel = QWidget()
        body = QVBoxLayout(self.panel)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)
        self.heading = _label()
        font = self.heading.font()
        font.setPointSize(16)
        font.setBold(True)
        self.heading.setFont(font)
        header = QHBoxLayout()
        header.addWidget(self.heading, 1)
        self.sheet = QPushButton("Datasheet ↗")
        self.sheet.setAutoDefault(False)
        self.sheet.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.part.datasheet)))
        header.addWidget(self.sheet)
        body.addLayout(header)
        self.details = _label()
        self.description = _label()
        self.description.setMaximumHeight(62)
        body.addWidget(self.details)
        body.addWidget(self.description)

        previews = QHBoxLayout()
        self.symbol_view, self.fp_view = _Preview(), _Preview()
        for label, title in ((self.symbol_view, "Symbol"), (self.fp_view, "Footprint")):
            label.setFixedHeight(152)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setToolTip(f"EasyEDA {title.lower()} preview · Double-click to enlarge")
            previews.addWidget(label)
        body.addLayout(previews)

        box = QGroupBox("Save to " + self.manager.library_name)
        form = QFormLayout(box)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.name = QLineEdit()
        self.name.setReadOnly(self.target is not None)
        self.name.textChanged.connect(self._destination)
        form.addRow("Component / MPN", self.name)
        self.local = _label()
        self.local.setWordWrap(False)
        form.addRow("", self.local)
        self.info = QCheckBox("Update information")
        self.info.setToolTip("LCSC, MPN, manufacturer, package, description and datasheet. Empty fields are skipped.")
        self.symbol = QCheckBox("Symbol")
        self.fp = QCheckBox("Footprint")
        self.model = QCheckBox("3D model (STEP)")
        self.link = QCheckBox("Link STEP to the existing footprint")
        options = QHBoxLayout()
        for check in (self.info, self.symbol, self.fp, self.model):
            options.addWidget(check)
            check.toggled.connect(self._options)
        form.addRow(options)
        form.addRow(self.link)
        body.addWidget(box)
        layout.addWidget(self.panel)

        buttons = QHBoxLayout()
        buttons.addStretch()
        self.cancel = QPushButton("Cancel")
        self.cancel.setAutoDefault(False)
        self.cancel.clicked.connect(self.reject)
        self.save = QPushButton("Import")
        self.save.setAutoDefault(False)
        self.save.clicked.connect(self._save)
        buttons.addWidget(self.cancel)
        buttons.addWidget(self.save)
        layout.addLayout(buttons)
        self._reset()

    def _reset(self):
        self.part = None
        self.panel.hide()
        self.save.hide()
        self.status.setText(
            f"Look up a number to update {self.target.mpn}." if self.target else
            "Enter a part number to preview its information and available files."
        )
        self.status.show()

    def _start(self, function, message, saving=False):
        self.saving = saving
        self.cancel.setEnabled(not saving)
        self.number.setEnabled(False)
        self.find.setEnabled(False)
        self.panel.setEnabled(False)
        self.save.setEnabled(False)
        self.progress.show()
        self.status.setText(message)
        self.status.show()
        self.task = _Task(function)
        self.task.finished.connect(self._finished)
        QThreadPool.globalInstance().start(self.task.run)

    def _search(self):
        if self.task:
            return
        self._reset()
        try:
            number = normalize_number(self.number.text())
        except ValueError as exc:
            self.status.setText(str(exc))
            self.number.setFocus()
            return
        self.number.setText(number)
        self.number.clearFocus()
        self._start(partial(lookup, number), f"Looking up {number} on EasyEDA and JLCPCB…")

    @Slot(object, str)
    def _finished(self, result, error: str):
        was_saving = self.saving
        self.saving = False
        self.task = None
        self.progress.hide()
        self.cancel.setEnabled(True)
        self.number.setEnabled(True)
        self.find.setEnabled(True)
        self.panel.setEnabled(True)
        if error:
            self.status.setText(("Could not save. " if was_saving else "Search failed. ") + error)
            self._options()
            return
        if was_saving:
            self.summary = result
            self.accept()
            return

        self.part = result
        if not result.has_symbol and not result.has_footprint:
            self.status.setText("Catalog information only. No EasyEDA CAD data received. Retry to check availability.")
        else:
            self.status.hide()
        self.heading.setText(result.mpn)
        self.details.setText("   ·   ".join(filter(None, (result.number, result.manufacturer, result.package))))
        self.description.setText(result.description)
        self.description.setToolTip(result.description)
        self.description.setVisible(bool(result.description))
        self.sheet.setVisible(bool(result.datasheet))
        self.sheet.setToolTip(result.datasheet)
        _preview(self.symbol_view, result.symbol_svg, "#ffffff")
        _preview(self.fp_view, result.footprint_svg, "#000000")
        matches = [r for r in self.records.values() if r.jlc_no.upper().strip() == result.number]
        match = self.target or (matches[0] if len(matches) == 1 else self.records.get(result.suggested_name.casefold()))
        self.name.setText(match.mpn if match else result.suggested_name)
        self._destination()
        self.panel.show()
        self.save.show()
        self.adjustSize()

    def _existing(self):
        return self.records.get(self.name.text().strip().casefold())

    def _destination(self):
        if not self.part:
            return
        rec = self._existing()
        buttons = (
            (self.symbol, self.part.has_symbol, rec and rec.has_symbol),
            (self.fp, self.part.has_footprint, rec and rec.has_footprint),
            (self.model, bool(self.part.model_uuid), rec and rec.has_3d_model),
        )
        self.info.setChecked(True)
        self.info.setEnabled(bool(rec and rec.has_symbol))
        self.info.setText("Update information" if rec else "Part information")
        self.link.setChecked(False)
        for button, available, present in buttons:
            button.setEnabled(available)
            button.setChecked(bool(available and not rec))
            button.setToolTip("Unavailable from EasyEDA" if not available else
                              "Select to replace the local file" if present else "Download to the library")
        self.model.setText("3D model (STEP)" if self.part.model_uuid else "3D unavailable")
        self._options()

    def _options(self):
        if self.task or not self.part:
            return
        rec = self._existing()
        standalone = self.model.isChecked() and not self.fp.isChecked()
        self.link.setVisible(bool(standalone and rec and rec.has_footprint))
        any_file = any(c.isChecked() for c in (self.symbol, self.fp, self.model))
        self.save.setEnabled(bool(self.name.text().strip() and (any_file or (rec and self.info.isChecked()))))
        if rec:
            present = [s for flag, s in ((rec.has_symbol, "symbol"), (rec.has_footprint, "footprint"),
                                         (rec.has_3d_model, "STEP")) if flag]
            self.local.setText(f"Existing · {rec.jlc_no or 'No LCSC number'} · " + ", ".join(present))
            self.save.setText("Update selected" if any_file else "Update information")
        else:
            self.local.setText("New component" if any_file else "Select at least one available file.")
            self.save.setText("Import")

    def _save(self):
        if self.task or not self.part:
            return
        name = self.name.text().strip()
        try:
            validate_name(name)
        except ValueError as exc:
            self.status.setText(str(exc))
            self.status.show()
            return
        rec = self._existing()
        link = self.link.isVisible() and self.link.isChecked()
        if rec:
            name = rec.mpn
            changes = []
            if self.info.isChecked():
                for key, field in (("LCSC", "number"), ("Manufacturer", "manufacturer"),
                                   ("Package", "package"), ("Description", "description"),
                                   ("Datasheet", "datasheet")):
                    old = getattr(rec, "jlc_no" if field == "number" else field)
                    new = getattr(self.part, field)
                    if new and old != new:
                        changes.append(f"{key}   {old or '—'}  →  {new}")
            for check, present, label in ((self.symbol, rec.has_symbol, "symbol"),
                                          (self.fp, rec.has_footprint, "footprint"),
                                          (self.model, rec.has_3d_model, "STEP file")):
                if check.isChecked():
                    changes.append(("Replace " if present else "Add ") + label)
            if link:
                changes.append("Change model reference on the existing footprint")
            if self.part.mpn.casefold() != name.casefold():
                changes.insert(0, f"Online MPN is {self.part.mpn}. The library name will stay {name}.")
            question = QMessageBox(self)
            question.setWindowTitle("Confirm EasyEDA update")
            question.setTextFormat(Qt.TextFormat.PlainText)
            question.setText(f"Update {name} from {self.part.number}?")
            question.setInformativeText("\n".join(changes) or "Refresh the existing part information.")
            question.setStandardButtons(QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel)
            question.setDefaultButton(QMessageBox.StandardButton.Cancel)
            if question.exec() != QMessageBox.StandardButton.Save:
                return
        choices = ImportChoices(info=self.info.isChecked(), symbol=self.symbol.isChecked(),
                                footprint=self.fp.isChecked(), model=self.model.isChecked(),
                                link_model=link, overwrite=bool(rec))
        self._start(partial(import_part, self.manager, self.part, name, choices),
                    f"Saving {name} to {self.manager.library_name}…", saving=True)

    def reject(self):
        if not self.saving:
            super().reject()
