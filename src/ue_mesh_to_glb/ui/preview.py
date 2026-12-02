"""3D preview panel for one GLB, using Qt Quick 3D (ships with PySide6; Metal on macOS, Direct3D on Windows)."""
from __future__ import annotations

import colorsys
import html
import json
import struct
import tempfile
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl, Signal
from PySide6.QtGui import QVector3D
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout,
                               QWidget)

from ..core.verify import GlbError, parse_glb, position_bounds

QML_FILE = Path(__file__).resolve().parent / "qml" / "GlbPreview.qml"

# Distinct, easy-to-tell-apart colours (sRGB hex) for material slots; more slots continue round the hue wheel.
SLOT_COLORS = ["#e6194b", "#3cb44b", "#4363d8", "#ffe119", "#f58231", "#911eb4",
               "#42d4f4", "#f032e6", "#bfef45", "#fabed4", "#469990", "#9a6324"]


def slot_color(i: int) -> str:
    if i < len(SLOT_COLORS):
        return SLOT_COLORS[i]
    r, g, b = colorsys.hsv_to_rgb((i * 0.618034) % 1.0, 0.65, 0.9)
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


def _srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def tint_slots(data: bytes) -> tuple[bytes, list[tuple[str, str]]]:
    """A copy of the GLB where material i is a flat, untextured colour slot_color(i); plus [(slot name, colour)].
    Only for the preview: the geometry and buffer are untouched. Raises GlbError if the file is not a GLB."""
    doc, blob = parse_glb(data)
    legend = []
    for i, mat in enumerate(doc.get("materials", [])):
        hexc = slot_color(i)
        rgb = [_srgb_to_linear(int(hexc[k:k + 2], 16) / 255) for k in (1, 3, 5)]
        legend.append((str(mat.get("name") or f"material {i}"), hexc))
        for key in ("normalTexture", "occlusionTexture", "emissiveTexture", "emissiveFactor", "extensions"):
            mat.pop(key, None)
        mat["pbrMetallicRoughness"] = {"baseColorFactor": rgb + [1.0], "metallicFactor": 0.0, "roughnessFactor": 0.7}
        mat["alphaMode"] = "OPAQUE"
        mat.pop("alphaCutoff", None)
    js = json.dumps(doc).encode()
    js += b" " * ((-len(js)) % 4)
    body = struct.pack("<II", len(js), 0x4E4F534A) + js
    if blob:
        blob += b"\0" * ((-len(blob)) % 4)
        body += struct.pack("<II", len(blob), 0x004E4942) + blob
    return b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body, legend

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
        self._label: str | None = None
        self._bounds = None
        self._legend: list[tuple[str, str]] = []
        self._tmp = tempfile.TemporaryDirectory(prefix="glb_preview_")
        self._tmp_n = 0  # a fresh file name per load, so the loader never reuses an old copy
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.title = QLabel("3D preview")
        self.title.setStyleSheet("font-weight: bold;")
        self.color_slots = QCheckBox("Colour slots")
        self.color_slots.setToolTip("Show each material slot in its own colour (preview only; the GLB is not changed)")
        self.color_slots.setChecked(True)
        self.color_slots.toggled.connect(lambda _: self._path and self.set_glb(self._path, self._label))
        self.open_btn = QPushButton("Open .glb...")
        self.open_btn.clicked.connect(self._open)
        top.addWidget(self.title, 1)
        top.addWidget(self.color_slots)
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
        self._label = label
        self.title.setText(f"3D preview: {label or Path(self._path).stem}")
        self.info.setText("Loading...")
        self._bounds = position_bounds(self._path)
        if r is not None:
            b = self._bounds
            if b is not None:
                r.setProperty("boundsMin", QVector3D(*b[0]))
                r.setProperty("boundsMax", QVector3D(*b[1]))
            r.setProperty("source", QUrl.fromLocalFile(self._display_file()))
            self._poll.start()

    def _display_file(self) -> str:
        """The file the 3D view loads: a slot-coloured temp copy when that is on and works, else the GLB itself."""
        self._legend = []
        if not self.color_slots.isChecked():
            return self._path
        try:
            data, legend = tint_slots(Path(self._path).read_bytes())
        except (OSError, GlbError, ValueError, TypeError):
            return self._path  # the loader reports the real problem
        if not legend:
            return self._path
        self._tmp_n += 1
        out = Path(self._tmp.name) / f"{self._tmp_n}_{Path(self._path).name}"
        out.write_bytes(data)
        self._legend = legend
        return str(out)

    def legend(self) -> list[tuple[str, str]]:
        """[(slot name, colour)] for the model shown, empty when slots are not coloured."""
        return list(self._legend)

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
            text = f"{html.escape(Path(self._path).name)}{dims}"
            if self._legend:
                text += "<br>" + "&nbsp;&nbsp; ".join(
                    f'<span style="color:{c};">&#9632;</span>&nbsp;{html.escape(n)}' for n, c in self._legend)
            self.info.setText(f"{text}<br>Drag to orbit, scroll to zoom.")
        elif st == "error":
            self.info.setText(f"Could not load {Path(self._path).name}: {r.property('errorText')}")
        self.loaded.emit(self._path or "", st)

    def _open(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Open GLB", str(Path(self._path).parent) if self._path else "",
                                           "glTF binary (*.glb)")
        if p:
            self.set_glb(p)
