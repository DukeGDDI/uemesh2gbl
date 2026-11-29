"""Table model + filter proxy for the mesh list."""
from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt

from ..core.models import MeshInfo

COLUMNS = ["", "Name", "Path", "Folder", "Triangles", "Vertices", "Slots", "Bounds (cm)", "Status", "Verified"]
C_CHECK, C_NAME, C_PATH, C_FOLDER, C_TRIS, C_VERTS, C_SLOTS, C_BOUNDS, C_STATUS, C_VERIFIED = range(10)


def _q(v) -> str:
    return "?" if v is None else str(v)


class MeshModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.meshes: list[MeshInfo] = []
        self.checked: set[str] = set()
        self.status: dict[str, str] = {}
        self.verified: dict[str, str] = {}
        self.glb: dict[str, str] = {}  # asset_path -> exported .glb (for the 3D preview)
        self._row: dict[str, int] = {}

    def set_meshes(self, meshes: list[MeshInfo]) -> None:
        self.beginResetModel()
        self.meshes = list(meshes)
        self.checked.clear()
        self.status.clear()
        self.verified.clear()
        self.glb.clear()
        self._row = {m.asset_path: i for i, m in enumerate(self.meshes)}
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.meshes)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return COLUMNS[section]
        return None

    def flags(self, index):
        f = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if index.column() == C_CHECK:
            f |= Qt.ItemIsUserCheckable
        return f

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        m, c = self.meshes[index.row()], index.column()
        if role == Qt.CheckStateRole and c == C_CHECK:
            return Qt.Checked if m.asset_path in self.checked else Qt.Unchecked
        if role == Qt.ToolTipRole and c == C_STATUS:
            return self.status.get(m.asset_path, "")
        if role == Qt.DisplayRole:
            if c == C_NAME:
                return m.name
            if c == C_PATH:
                return m.asset_path
            if c == C_FOLDER:
                return m.folder
            if c == C_TRIS:
                return _q(m.triangles)
            if c == C_VERTS:
                return _q(m.vertices)
            if c == C_SLOTS:
                return _q(m.material_slots)
            if c == C_BOUNDS:
                return "?" if m.bounds_cm is None else " x ".join(f"{x:.1f}" for x in m.bounds_cm)
            if c == C_STATUS:
                return self.status.get(m.asset_path, "")
            if c == C_VERIFIED:
                return self.verified.get(m.asset_path, "")
        if role == Qt.TextAlignmentRole and c in (C_TRIS, C_VERTS, C_SLOTS):
            return int(Qt.AlignRight | Qt.AlignVCenter)
        return None

    def setData(self, index, value, role=Qt.EditRole):
        if role == Qt.CheckStateRole and index.column() == C_CHECK:
            path = self.meshes[index.row()].asset_path
            if Qt.CheckState(value) == Qt.Checked:
                self.checked.add(path)
            else:
                self.checked.discard(path)
            self.dataChanged.emit(index, index, [Qt.CheckStateRole])
            return True
        return False

    def set_status(self, asset_path: str, status: str) -> None:
        self.status[asset_path] = status
        self._touch(asset_path, C_STATUS)

    def set_verified(self, asset_path: str, value: str) -> None:
        self.verified[asset_path] = value
        self._touch(asset_path, C_VERIFIED)

    def clear_results(self) -> None:
        self.status.clear()
        self.verified.clear()
        self.glb.clear()
        if self.meshes:
            self.dataChanged.emit(self.index(0, C_STATUS), self.index(len(self.meshes) - 1, C_VERIFIED))

    def _touch(self, asset_path: str, col: int) -> None:
        r = self._row.get(asset_path)
        if r is not None:
            i = self.index(r, col)
            self.dataChanged.emit(i, i)

    def selected_meshes(self) -> list[MeshInfo]:
        return [m for m in self.meshes if m.asset_path in self.checked]


class MeshFilter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.text = ""
        self.folder = ""  # "" = all; otherwise include this folder and its subfolders

    def _begin(self) -> None:
        if hasattr(self, "beginFilterChange"):  # Qt >= 6.9
            self.beginFilterChange()

    def _end(self) -> None:
        if hasattr(self, "endFilterChange"):
            self.endFilterChange()
        else:
            self.invalidateFilter()

    def set_text(self, t: str) -> None:
        self._begin()
        self.text = t.strip().lower()
        self._end()

    def set_folder(self, f: str) -> None:
        self._begin()
        self.folder = f
        self._end()

    def filterAcceptsRow(self, row, parent):
        m = self.sourceModel().meshes[row]
        if self.text and self.text not in m.name.lower() and self.text not in m.asset_path.lower():
            return False
        if self.folder and not (m.folder == self.folder or m.folder.startswith(self.folder + "/")):
            return False
        return True
