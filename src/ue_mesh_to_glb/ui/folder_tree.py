"""Folder sidebar: the scanned meshes' folders as a tree, each with how many meshes it holds (subfolders included)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem

from ..core.models import MeshInfo

FOLDER_ROLE = Qt.UserRole + 1


class FolderTree(QTreeWidget):
    folder_chosen = Signal(str)  # "" = all folders

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.setUniformRowHeights(True)
        self.setMinimumWidth(150)
        self.currentItemChanged.connect(
            lambda cur, _prev: self.folder_chosen.emit(cur.data(0, FOLDER_ROLE) if cur is not None else ""))

    def set_meshes(self, meshes: list[MeshInfo]) -> None:
        self.blockSignals(True)
        self.clear()
        counts: dict[str, int] = {}
        for m in meshes:
            parts = m.folder.strip("/").split("/")
            for i in range(1, len(parts) + 1):
                key = "/" + "/".join(parts[:i])
                counts[key] = counts.get(key, 0) + 1
        root = QTreeWidgetItem([f"All meshes  ({len(meshes)})"])
        root.setData(0, FOLDER_ROLE, "")
        self.addTopLevelItem(root)
        items = {"": root}
        for key in sorted(counts):
            parent_key = key.rsplit("/", 1)[0]
            parent = items.get(parent_key, root)
            it = QTreeWidgetItem([f"{key.rsplit('/', 1)[1]}  ({counts[key]})"])
            it.setData(0, FOLDER_ROLE, key)
            it.setToolTip(0, key)
            parent.addChild(it)
            items[key] = it
        self._items = items
        root.setExpanded(True)
        for key, it in items.items():  # open the first levels; deeper ones on demand
            if key and key.count("/") <= 2:
                it.setExpanded(True)
        self.setCurrentItem(root)
        self.blockSignals(False)
        self.folder_chosen.emit("")

    def select_folder(self, folder: str) -> bool:
        it = getattr(self, "_items", {}).get(folder)
        if it is None:
            return False
        self.setCurrentItem(it)
        return True
