"""
LibrarySidebar — left-side dock showing group/project tree for filtering.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDockWidget, QTreeWidget, QTreeWidgetItem, QWidget,
)

from app.library.metadata import ComponentMetadata


class LibrarySidebar(QDockWidget):
    """
    Dockable sidebar with a tree of All / Groups / Projects.
    Emits filter_changed(kind, name) when the user clicks an item.
      kind: "all" | "group" | "project"
      name: group/project name (empty string for "all")
    """

    filter_changed = Signal(str, str)   # (kind, name)

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Library", parent)
        self.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea |
                             Qt.DockWidgetArea.RightDockWidgetArea)
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable |
            QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )

        self._tree = QTreeWidget()
        self._tree.setHeaderHidden(True)
        self._tree.setIndentation(14)
        self._tree.itemClicked.connect(self._on_item_clicked)
        self.setWidget(self._tree)
        self.setMinimumWidth(160)

    # ------------------------------------------------------------------ #
    # Public interface
    # ------------------------------------------------------------------ #

    def refresh(self, metadata: ComponentMetadata,
                counts: dict[str, int] | None = None) -> None:
        """
        Rebuild the tree from metadata.
        counts maps group/project *name* → component count.
        """
        counts = counts or {}
        self._tree.blockSignals(True)
        self._tree.clear()

        # "All Components"
        all_item = QTreeWidgetItem(["All Components"])
        all_item.setData(0, Qt.ItemDataRole.UserRole, ("all", ""))
        total = counts.get("__all__", 0)
        if total:
            all_item.setText(0, f"All Components ({total})")
        self._tree.addTopLevelItem(all_item)

        category_header = QTreeWidgetItem(["Categories"])
        category_header.setFlags(Qt.ItemFlag.ItemIsEnabled)
        font = category_header.font(0)
        font.setBold(True)
        category_header.setFont(0, font)
        self._tree.addTopLevelItem(category_header)
        for category, count in sorted(counts.get("categories", {}).items()):
            item = QTreeWidgetItem([f"{category} ({count})"])
            item.setData(0, Qt.ItemDataRole.UserRole, ("category", category))
            category_header.addChild(item)
        category_header.setExpanded(True)

        # Groups section
        grp_header = QTreeWidgetItem(["Groups"])
        grp_header.setData(0, Qt.ItemDataRole.UserRole, None)
        grp_header.setFlags(Qt.ItemFlag.ItemIsEnabled)   # not selectable
        font = grp_header.font(0)
        font.setBold(True)
        grp_header.setFont(0, font)
        self._tree.addTopLevelItem(grp_header)

        for name in metadata.groups:
            cnt = counts.get(("group", name), 0)
            label = f"{name} ({cnt})" if cnt else name
            child = QTreeWidgetItem([label])
            child.setData(0, Qt.ItemDataRole.UserRole, ("group", name))
            grp_header.addChild(child)
        grp_header.setExpanded(True)

        # Projects section
        proj_header = QTreeWidgetItem(["Projects"])
        proj_header.setData(0, Qt.ItemDataRole.UserRole, None)
        proj_header.setFlags(Qt.ItemFlag.ItemIsEnabled)
        proj_header.setFont(0, font)
        self._tree.addTopLevelItem(proj_header)

        for proj in metadata.projects:
            name = proj["name"]
            cnt = counts.get(("project", name), 0)
            label = f"{name} ({cnt})" if cnt else name
            child = QTreeWidgetItem([label])
            child.setData(0, Qt.ItemDataRole.UserRole, ("project", name))
            proj_header.addChild(child)
        proj_header.setExpanded(True)

        self._tree.blockSignals(False)

    # ------------------------------------------------------------------ #
    # Internal
    # ------------------------------------------------------------------ #

    def _on_item_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data is None:
            return   # section header clicked — ignore
        kind, name = data
        self.filter_changed.emit(kind, name)
