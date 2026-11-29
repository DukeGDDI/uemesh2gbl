"""3D preview panel for one GLB, using Qt Quick 3D (ships with PySide6; Metal on macOS, Direct3D on Windows)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer, QUrl, Signal
from PySide6.QtGui import QVector3D
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ..core.verify import position_bounds

QML_FILE = Path(__file__).resolve().parent / "qml" / "GlbPreview.qml"

try:  # Qt Quick 3D is part of the PySide6 wheels, but degrade to a message if it is missing
    from PySide6.QtQuickWidgets import QQuickWidget
    from PySide6 import QtQuick3D  # noqa: F401  (registers the QML module's Python side)
    HAVE_QUICK3D = True
except ImportError:  # pragma: no cover
    HAVE_QUICK3D = False


class GlbPreview(QWidget):
    """Shows one .glb; `set_glb(path)` or the Open button. Drag to orbit, scroll to zoom."""

    loaded = Signal(str, str)  # path, state ("ready" / "error")

    def __init__(self, parent=None):
        super().__init__(parent)
        self._path: str | None = None
        self._bounds = None
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.title = QLabel("3D preview")
        self.title.setStyleSheet("font-weight: bold;")
        self.open_btn = QPushButton("Open .glb...")
        self.open_btn.clicked.connect(self._open)
        top.addWidget(self.title, 1)
        top.addWidget(self.open_btn)
        v.addLayout(top)
        self.view = None
        if HAVE_QUICK3D:
            self.view = QQuickWidget(self)
            self.view.setResizeMode(QQuickWidget.SizeRootObjectToView)
            self.view.setSource(QUrl.fromLocalFile(str(QML_FILE)))
            self.view.setMinimumSize(280, 240)
            self.view.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            v.addWidget(self.view, 1)
            if self.view.status() == QQuickWidget.Error:
                errs = "; ".join(e.toString() for e in self.view.errors())
                self.view.hide()
                self.view = None
                self._fallback = QLabel(f"3D preview unavailable: {errs}")
                v.addWidget(self._fallback, 1)
        else:  # pragma: no cover
            v.addWidget(QLabel("3D preview unavailable: Qt Quick 3D is not installed."), 1)
        self.info = QLabel("Export a mesh, then click its row to preview the GLB.\nDrag to orbit, scroll to zoom.")
        self.info.setWordWrap(True)
        self.info.setStyleSheet("color: gray;")
        v.addWidget(self.info)
        self._poll = QTimer(self)
        self._poll.setInterval(100)
        self._poll.timeout.connect(self._check_state)

    @property
    def root(self):
        return self.view.rootObject() if self.view is not None else None

    def current(self) -> str | None:
        return self._path

    def state(self) -> str:
        r = self.root
        return str(r.property("state3d")) if r is not None else "unavailable"

    def set_glb(self, path: str | None, label: str | None = None) -> None:
        self._path = path if path and Path(path).is_file() else None
        r = self.root
        if self._path is None:
            self.title.setText(f"3D preview: {label}" if label else "3D preview")
            self.info.setText("No GLB for this mesh yet. Export it, then click its row.\nDrag to orbit, scroll to zoom."
                              if path is not None else "Export a mesh, then click its row to preview the GLB.")
            if r is not None:
                r.setProperty("source", QUrl())
            return
        self.title.setText(f"3D preview: {label or Path(self._path).stem}")
        self.info.setText("Loading...")
        self._bounds = position_bounds(self._path)
        if r is not None:
            b = self._bounds
            if b is not None:
                r.setProperty("boundsMin", QVector3D(*b[0]))
                r.setProperty("boundsMax", QVector3D(*b[1]))
            r.setProperty("source", QUrl.fromLocalFile(self._path))
            self._poll.start()

    def _check_state(self) -> None:
        st = self.state()
        if st == "loading":
            return
        self._poll.stop()
        r = self.root
        if st == "ready":
            dims = ""
            if self._bounds is not None:
                lo, hi = self._bounds
                dims = "  ·  " + " x ".join(f"{(h - l) * 100:.1f}" for l, h in zip(lo, hi)) + " cm"
            self.info.setText(f"{Path(self._path).name}{dims}\nDrag to orbit, scroll to zoom.")
        elif st == "error":
            self.info.setText(f"Could not load {Path(self._path).name}: {r.property('errorText')}")
        self.loaded.emit(self._path or "", st)

    def _open(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Open GLB", str(Path(self._path).parent) if self._path else "",
                                           "glTF binary (*.glb)")
        if p:
            self.set_glb(p)
