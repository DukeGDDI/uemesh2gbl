"""Table model, filter proxy, tick-all header and view for the mesh list.

Two different things happen in the table: a row's checkbox ("ticked") decides what gets exported, and the
highlighted row decides what the 3D preview shows. The UI words follow that: "tick" / "to export" vs "select".
"""
from __future__ import annotations

import textwrap

from PySide6.QtCore import (QAbstractTableModel, QEvent, QModelIndex, QPointF, QRect, QRectF, QSortFilterProxyModel,
                            Qt, Signal)
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QHeaderView, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableView

from ..core.models import MeshInfo

COLUMNS = ["", "Name", "Result", "Triangles", "Vertices", "Slots", "Bounds (cm)", "Path"]
C_CHECK, C_NAME, C_RESULT, C_TRIS, C_VERTS, C_SLOTS, C_BOUNDS, C_PATH = range(len(COLUMNS))
NUMERIC = (C_TRIS, C_VERTS, C_SLOTS)
SORT_ROLE = Qt.UserRole + 1

# (symbol, label, colour, severity for sorting). Text and symbol carry the meaning; colour only reinforces it.
_RESULT = {
    "queued": ("…", "Queued", None, 1),
    "exported": ("…", "Converting", None, 2),
    "converted": ("✓", "Converted", None, 3),
    "found": ("○", "On disk", None, 3),  # a GLB from before the project, not checked by the tool
    "Verified": ("✓", "Exported", "#2e9e4f", 4),
    "Warning": ("⚠", "Warning", "#d08a00", 5),
    "skipped": ("–", "Skipped", None, 6),
    "Mismatch": ("✕", "Mismatch", "#d64545", 7),
    "failed": ("✕", "Failed", "#d64545", 8),
}


def _q(v) -> str:
    return "?" if v is None else f"{v:,}"


class MeshModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.meshes: list[MeshInfo] = []
        self.checked: set[str] = set()
        self.status: dict[str, tuple[str, str]] = {}  # asset_path -> (pipeline status, message)
        self.verified: dict[str, tuple[str, str]] = {}  # asset_path -> (VerifyStatus value, details)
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
        if orientation != Qt.Horizontal:
            return None
        if role == Qt.DisplayRole:
            return COLUMNS[section]
        if role == Qt.ToolTipRole:
            return {C_CHECK: "Tick the meshes to export (this ticks or unticks every row shown)",
                    C_RESULT: "Outcome of the last export, checked against Unreal's numbers",
                    C_TRIS: "Triangles in LOD0", C_VERTS: "Vertices in LOD0",
                    C_SLOTS: "Material slots"}.get(section)
        if role == Qt.TextAlignmentRole and section in NUMERIC:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        return None

    def flags(self, index):
        f = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if index.column() == C_CHECK:
            f |= Qt.ItemIsUserCheckable
        return f

    # ---- result (merged pipeline status + verification)
    def result_key(self, asset_path: str) -> str | None:
        v = self.verified.get(asset_path)
        if v:
            return v[0]
        s = self.status.get(asset_path)
        return s[0] if s else None

    def result_text(self, asset_path: str) -> str:
        key = self.result_key(asset_path)
        if key is None:
            return ""
        sym, label, _, _ = _RESULT.get(key, ("", key, None, 0))
        return f"{sym} {label}".strip()

    def _result_tip(self, asset_path: str) -> str:
        parts = []
        if asset_path in self.status:
            st, msg = self.status[asset_path]
            parts.append(f"{st}: {msg}" if msg else st)
        if asset_path in self.verified:
            vs, details = self.verified[asset_path]
            parts.append(f"Check: {vs}" + (f"\n{details}" if details else ""))
        # long check details would make a tooltip as wide as the screen
        return "\n".join(textwrap.fill(line, 90, subsequent_indent="    ") for p in parts for line in p.split("\n"))

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        m, c = self.meshes[index.row()], index.column()
        if role == Qt.CheckStateRole and c == C_CHECK:
            return Qt.Checked if m.asset_path in self.checked else Qt.Unchecked
        if role == Qt.DisplayRole:
            if c == C_NAME:
                return m.name
            if c == C_PATH:
                return m.asset_path
            if c == C_TRIS:
                return _q(m.triangles)
            if c == C_VERTS:
                return _q(m.vertices)
            if c == C_SLOTS:
                return _q(m.material_slots)
            if c == C_BOUNDS:
                return "?" if m.bounds_cm is None else " x ".join(f"{x:.1f}" for x in m.bounds_cm)
            if c == C_RESULT:
                return self.result_text(m.asset_path)
        if role == SORT_ROLE:
            if c == C_CHECK:
                return 0 if m.asset_path in self.checked else 1
            if c == C_NAME:
                return m.name.lower()
            if c == C_PATH:
                return m.asset_path.lower()
            if c in NUMERIC:
                v = {C_TRIS: m.triangles, C_VERTS: m.vertices, C_SLOTS: m.material_slots}[c]
                return -1 if v is None else v
            if c == C_BOUNDS:
                return -1.0 if m.bounds_cm is None else float(max(m.bounds_cm))
            if c == C_RESULT:
                key = self.result_key(m.asset_path)
                return _RESULT.get(key, (0, 0, 0, 0))[3] if key else 0
        if role == Qt.ToolTipRole:
            if c == C_RESULT:
                return self._result_tip(m.asset_path) or None
            if c in (C_NAME, C_PATH):
                return m.asset_path
        if role == Qt.ForegroundRole and c == C_RESULT:
            key = self.result_key(m.asset_path)
            colour = _RESULT.get(key, (0, 0, None, 0))[2] if key else None
            return QColor(colour) if colour else None
        if role == Qt.TextAlignmentRole and c in NUMERIC:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        return None

    def setData(self, index, value, role=Qt.EditRole):
        if role == Qt.CheckStateRole and index.column() == C_CHECK:
            self.set_checked([self.meshes[index.row()].asset_path], Qt.CheckState(value) == Qt.Checked)
            return True
        return False

    def set_checked(self, asset_paths, state: bool) -> None:
        """Tick or untick several meshes and repaint only what changed."""
        changed = False
        for p in asset_paths:
            if (p in self.checked) != state:
                (self.checked.add if state else self.checked.discard)(p)
                changed = True
        if changed and self.meshes:
            self.dataChanged.emit(self.index(0, C_CHECK), self.index(len(self.meshes) - 1, C_CHECK),
                                  [Qt.CheckStateRole])

    def set_status(self, asset_path: str, status: str, message: str = "") -> None:
        self.status[asset_path] = (status, message)
        self._touch(asset_path, C_RESULT)

    def set_verified(self, asset_path: str, value: str, details: str = "") -> None:
        self.verified[asset_path] = (value, details)
        self._touch(asset_path, C_RESULT)

    def set_results(self, results: dict[str, tuple[str, str]]) -> None:
        """Load saved results: {asset_path: (result, details)} as recorded in the project file."""
        self.status.clear()
        self.verified.clear()
        for path, (result, details) in results.items():
            if result in ("Verified", "Warning", "Mismatch"):
                self.status[path] = ("converted", "")
                self.verified[path] = (result, details)
            else:
                self.status[path] = (result, details or ("Found in the export folder; not checked by this tool."
                                                         if result == "found" else ""))
        if self.meshes:
            self.dataChanged.emit(self.index(0, C_RESULT), self.index(len(self.meshes) - 1, C_RESULT))

    def clear_results_for(self, asset_paths) -> None:
        for p in asset_paths:
            self.status.pop(p, None)
            self.verified.pop(p, None)
            self._touch(p, C_RESULT)

    def clear_results(self) -> None:
        self.status.clear()
        self.verified.clear()
        self.glb.clear()
        if self.meshes:
            self.dataChanged.emit(self.index(0, C_RESULT), self.index(len(self.meshes) - 1, C_RESULT))

    def _touch(self, asset_path: str, col: int) -> None:
        r = self._row.get(asset_path)
        if r is not None:
            i = self.index(r, col)
            self.dataChanged.emit(i, i)

    def selected_meshes(self) -> list[MeshInfo]:
        """The ticked meshes (the ones to export), in scan order."""
        return [m for m in self.meshes if m.asset_path in self.checked]


class MeshFilter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.text = ""
        self.folder = ""  # "" = all; otherwise include this folder and its subfolders
        self.predicate = None  # optional extra test on a MeshInfo (the Show filter)
        self.setSortRole(SORT_ROLE)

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

    def set_predicate(self, fn) -> None:
        self._begin()
        self.predicate = fn
        self._end()

    def refilter(self) -> None:
        """Re-run the filter (the Show filter depends on results and on files on disk)."""
        self._begin()
        self._end()

    def filterAcceptsRow(self, row, parent):
        m = self.sourceModel().meshes[row]
        if self.predicate is not None and not self.predicate(m):
            return False
        if self.text and self.text not in m.name.lower() and self.text not in m.asset_path.lower():
            return False
        if self.folder and not (m.folder == self.folder or m.folder.startswith(self.folder + "/")):
            return False
        return True

    def shown_paths(self) -> list[str]:
        src = self.sourceModel()
        return [src.meshes[self.mapToSource(self.index(r, 0)).row()].asset_path for r in range(self.rowCount())]

    def shown_check_state(self) -> Qt.CheckState:
        paths = self.shown_paths()
        n = sum(p in self.sourceModel().checked for p in paths)
        if not paths or n == 0:
            return Qt.Unchecked
        return Qt.Checked if n == len(paths) else Qt.PartiallyChecked


def _draw_checkbox(widget, painter, rect: QRect, state: Qt.CheckState) -> None:
    """A checkbox centred in `rect`, drawn with the painter in the palette's accent colour. Not the style's
    native checkbox: in Qt 6.12 the macOS style draws only the first native checkbox per paint of a table."""
    pal = widget.palette()
    size = 16
    box = QRectF(rect.x() + (rect.width() - size) / 2, rect.y() + (rect.height() - size) / 2, size, size)
    state = Qt.CheckState(state)
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    if state == Qt.Unchecked:
        border = QColor(pal.color(QPalette.Text)); border.setAlphaF(0.45)
        painter.setPen(QPen(border, 1.2)); painter.setBrush(pal.color(QPalette.Base))
        painter.drawRoundedRect(box.adjusted(0.6, 0.6, -0.6, -0.6), 3.5, 3.5)
    else:
        painter.setPen(Qt.NoPen); painter.setBrush(pal.color(QPalette.Highlight))
        painter.drawRoundedRect(box, 3.5, 3.5)
        painter.setPen(QPen(pal.color(QPalette.HighlightedText), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if state == Qt.Checked:
            painter.drawPolyline([QPointF(box.x() + 4, box.y() + 8.5), QPointF(box.x() + 7, box.y() + 11.5),
                                  QPointF(box.x() + 12, box.y() + 5)])
        else:  # partly ticked
            painter.drawLine(QPointF(box.x() + 4.5, box.center().y()), QPointF(box.right() - 4.5, box.center().y()))
    painter.restore()


class CheckDelegate(QStyledItemDelegate):
    """Draws and toggles the tick column's checkbox (centred), for every row and every style."""

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.features &= ~QStyleOptionViewItem.HasCheckIndicator
        style = opt.widget.style() if opt.widget else option.styleObject.style()
        style.drawControl(QStyle.CE_ItemViewItem, opt, painter, opt.widget)  # background / selection
        _draw_checkbox(opt.widget, painter, option.rect, index.data(Qt.CheckStateRole) or Qt.Unchecked)

    def editorEvent(self, event, model, option, index):
        if not (index.flags() & Qt.ItemIsUserCheckable):
            return False
        if event.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
            return event.button() == Qt.LeftButton  # swallow, so a double-click does not toggle twice
        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton \
                and option.rect.contains(event.position().toPoint()):
            now = Qt.CheckState(index.data(Qt.CheckStateRole) or Qt.Unchecked)
            return model.setData(index, Qt.Unchecked if now == Qt.Checked else Qt.Checked, Qt.CheckStateRole)
        return False


class CheckHeader(QHeaderView):
    """Horizontal header that draws a tri-state checkbox in the tick column. Clicking it emits `toggled`
    instead of sorting; the other sections behave normally."""

    toggled = Signal()

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.state = Qt.Unchecked
        self.setSectionsClickable(True)

    def set_state(self, state: Qt.CheckState) -> None:
        if state != self.state:
            self.state = state
            self.viewport().update()

    def paintSection(self, painter, rect, logical):
        painter.save()
        super().paintSection(painter, rect, logical)
        painter.restore()
        if logical == C_CHECK:
            _draw_checkbox(self, painter, rect, self.state)

    def mousePressEvent(self, e):
        if self.logicalIndexAt(e.position().toPoint()) == C_CHECK:
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if self.logicalIndexAt(e.position().toPoint()) == C_CHECK:
            self.toggled.emit()
            e.accept()
            return
        super().mouseReleaseEvent(e)


class MeshTableView(QTableView):
    """Space ticks or unticks every selected row (ticks them all unless all are already ticked)."""

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Space and self.selectionModel() is not None:
            proxy = self.model()
            src = proxy.sourceModel()
            rows = {proxy.mapToSource(i).row() for i in self.selectionModel().selectedRows()}
            if rows:
                paths = [src.meshes[r].asset_path for r in rows]
                src.set_checked(paths, not all(p in src.checked for p in paths))
                e.accept()
                return
        super().keyPressEvent(e)
