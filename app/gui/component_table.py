"""
ComponentTableModel + ComponentTable widget.
"""
from __future__ import annotations

from PySide6.QtCore import (
    QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt,
)
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QHeaderView, QTableView

from app.models.component import ComponentRecord

_COLUMNS = [
    "MPN",          # 0
    "Manufacturer", # 1
    "Package",      # 2
    "JLC No",       # 3
    "Groups",       # 4
    "Projects",     # 5
    "Symbol",       # 6
    "Footprint",    # 7
    "3D Model",     # 8
    "Source",       # 9
    "Category",     # 10
    "Description",  # 11
]

_COL_MPN  = 0
_COL_MFR  = 1
_COL_PKG  = 2
_COL_JLC  = 3
_COL_GRP  = 4
_COL_PRJ  = 5
_COL_SYM  = 6
_COL_FP   = 7
_COL_3D   = 8
_COL_SRC  = 9
_COL_CAT  = 10
_COL_DESC = 11

_STATUS_COLS = (_COL_SYM, _COL_FP, _COL_3D)

_GREEN = QColor("#2ecc71")
_RED   = QColor("#e74c3c")
_GRAY  = QColor("#95a5a6")


class ComponentTableModel(QAbstractTableModel):

    def __init__(self, records: list[ComponentRecord] | None = None):
        super().__init__()
        self._records: list[ComponentRecord] = records or []

    def load(self, records: list[ComponentRecord]) -> None:
        self.beginResetModel()
        self._records = records
        self.endResetModel()

    def record_at(self, row: int) -> ComponentRecord:
        return self._records[row]

    # ------------------------------------------------------------------ #
    # QAbstractTableModel interface
    # ------------------------------------------------------------------ #

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self._records)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(_COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation,
                   role: int = Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return _COLUMNS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        rec = self._records[index.row()]
        col = index.column()

        if role == Qt.ItemDataRole.DisplayRole:
            return self._display(rec, col)

        if role == Qt.ItemDataRole.ToolTipRole:
            if col == _COL_SRC and rec.asset_sources:
                return "\n".join(f"{k.capitalize()} · {v}" for k, v in rec.asset_sources.items())
            if col == _COL_CAT:
                return rec.catalog or rec.category
            if col == _COL_SYM and rec.symbol_library:
                return rec.symbol_library + ":" + rec.mpn
            if col == _COL_FP and rec.footprint_ref:
                return rec.footprint_ref
            return self._display(rec, col) if col not in _STATUS_COLS else _COLUMNS[col]

        if role == Qt.ItemDataRole.ForegroundRole:
            return self._foreground(rec, col)

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if col in _STATUS_COLS:
                return Qt.AlignmentFlag.AlignCenter
            return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

        if role == Qt.ItemDataRole.FontRole:
            if col in _STATUS_COLS:
                font = QFont()
                font.setBold(True)
                return font

        if role == Qt.ItemDataRole.UserRole:
            return rec

        return None

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #

    def _display(self, rec: ComponentRecord, col: int) -> str:
        match col:
            case 0:  return rec.mpn
            case 1:  return rec.manufacturer
            case 2:  return rec.package
            case 3:  return rec.jlc_no
            case 4:  return ", ".join(rec.groups)
            case 5:  return ", ".join(rec.projects)
            case 6:  return "✓" if rec.has_symbol    else "✗"
            case 7:  return "✓" if rec.has_footprint else "✗"
            case 8:  return "✓" if rec.has_3d_model  else "✗"
            case 9:  return rec.source.value
            case 10: return rec.category
            case 11: return rec.description
            case _:  return ""

    def _foreground(self, rec: ComponentRecord, col: int) -> QColor | None:
        if col == _COL_SYM:
            return _GREEN if rec.has_symbol    else _RED
        if col == _COL_FP:
            return _GREEN if rec.has_footprint else _RED
        if col == _COL_3D:
            return _GREEN if rec.has_3d_model  else _GRAY
        return None


# --------------------------------------------------------------------------- #
# Sidebar filter proxy — filters by group or project membership
# --------------------------------------------------------------------------- #

class SidebarFilterProxy(QSortFilterProxyModel):
    """
    Second proxy layer (sits above the text-search proxy) that filters rows
    based on a group or project name selected in the sidebar.
    kind: "all" | "group" | "project"
    name: the group/project name to match (ignored when kind == "all")
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._kind = "all"
        self._name = ""

    def set_sidebar_filter(self, kind: str, name: str) -> None:
        modern = hasattr(self, "endFilterChange")
        if modern:
            self.beginFilterChange()
        self._kind = kind
        self._name = name
        if modern:
            self.endFilterChange()
        else:
            self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        if self._kind == "all":
            return True
        idx = self.sourceModel().index(source_row, 0, source_parent)
        rec: ComponentRecord | None = self.sourceModel().data(
            idx, Qt.ItemDataRole.UserRole
        )
        if rec is None:
            return True
        if self._kind == "category":
            return self._name == rec.category
        if self._kind == "group":
            return self._name in rec.groups
        if self._kind == "project":
            return self._name in rec.projects
        return True


# --------------------------------------------------------------------------- #
# The table widget
# --------------------------------------------------------------------------- #

class ComponentTable(QTableView):
    """Filterable, sortable, multi-selectable table of library components."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._source_model = ComponentTableModel()

        # Text-search proxy (searches all columns)
        self._text_proxy = QSortFilterProxyModel(self)
        self._text_proxy.setSourceModel(self._source_model)
        self._text_proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._text_proxy.setFilterKeyColumn(-1)

        # Sidebar filter proxy (stacked on top of text proxy)
        self._sidebar_proxy = SidebarFilterProxy(self)
        self._sidebar_proxy.setSourceModel(self._text_proxy)

        self.setModel(self._sidebar_proxy)

        # Appearance
        self.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QTableView.SelectionMode.ExtendedSelection)
        self.setSortingEnabled(True)
        self.setAlternatingRowColors(True)
        self.verticalHeader().hide()
        self.setShowGrid(False)
        self.setWordWrap(False)

        hh = self.horizontalHeader()
        # All columns are user-draggable (Interactive mode)
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setStretchLastSection(True)   # Description stretches to fill remaining space

        # Set sensible default widths (user can resize freely after)
        self.setColumnWidth(_COL_MPN,  200)
        self.setColumnWidth(_COL_MFR,  130)
        self.setColumnWidth(_COL_PKG,   90)
        self.setColumnWidth(_COL_JLC,   90)
        self.setColumnWidth(_COL_GRP,  110)
        self.setColumnWidth(_COL_PRJ,  110)
        for col in _STATUS_COLS:
            self.setColumnWidth(col, 70)
        self.setColumnWidth(_COL_SRC,   90)
        self.setColumnWidth(_COL_CAT, 120)
        hh.moveSection(hh.visualIndex(_COL_CAT), _COL_JLC + 1)
        # Keep downloaded file status next to the LCSC number on narrow windows.
        for offset, col in enumerate(_STATUS_COLS):
            hh.moveSection(hh.visualIndex(col), _COL_JLC + 1 + offset)
        # _COL_DESC is the last column — stretches automatically

        self.sortByColumn(0, Qt.SortOrder.AscendingOrder)

    def load(self, records: list[ComponentRecord]) -> None:
        self._source_model.load(records)

    def set_filter(self, text: str) -> None:
        self._text_proxy.setFilterFixedString(text)

    def set_sidebar_filter(self, kind: str, name: str) -> None:
        self._sidebar_proxy.set_sidebar_filter(kind, name)

    def select_component(self, name: str) -> None:
        for row in range(self.model().rowCount()):
            index = self.model().index(row, _COL_MPN)
            if index.data().casefold() == name.casefold():
                self.selectRow(row)
                self.scrollTo(index)
                return

    def selected_record(self) -> ComponentRecord | None:
        """Return the single focused record, or None."""
        records = self.selected_records()
        return records[0] if records else None

    def selected_records(self) -> list[ComponentRecord]:
        """Return all selected records (supports multi-selection)."""
        seen_rows: set[int] = set()
        result: list[ComponentRecord] = []
        for proxy_idx in self.selectedIndexes():
            # Map through sidebar proxy → text proxy → source
            text_idx = self._sidebar_proxy.mapToSource(proxy_idx)
            source_idx = self._text_proxy.mapToSource(text_idx)
            row = source_idx.row()
            if row not in seen_rows:
                seen_rows.add(row)
                result.append(self._source_model.record_at(row))
        return result
