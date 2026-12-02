"""Stage 2: drive the real app through the demo and record it.

Runs the real scan and export (Unreal and Blender are launched), clicks and types through real widgets, and grabs
the window after each step. Each unique frame is saved once with how long it stays on screen (timeline.json), so a
three-minute video needs a few hundred images, not thousands. The cursor, click rings, speed badge and cards are
drawn here; captions are added later by assemble.py, in the band under the app.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSettings, Qt
from PySide6.QtGui import QColor, QFont, QImage, QMouseEvent, QPainter, QPainterPath, QPen, QPolygonF, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QToolTip

sys.path.insert(0, str(Path(__file__).parent))
from script import SCENES, narration_plan  # noqa: E402

W, H = 1920, 1080
BAND = 150  # caption band under the app
APP_H = H - BAND
FPS = 30
WIN = (1280, round(1280 * APP_H / W))  # the window, in points; scaled up to 1920 wide
DEMO = Path("/Users/Shared/Demo")
PROJECT = DEMO / "D6 Props"
SOURCE = "~/Workspace/D6scend"
REPO = Path(__file__).resolve().parents[2]
CLI = REPO / ".venv" / "bin" / "ue-mesh-to-glb"
BG = QColor("#16181d")
ACCENT = QColor("#3b82f6")
MONO = "Menlo"


# ===================================================================== recorder
class Recorder:
    def __init__(self, build: Path, narration: dict):
        self.dir = build / "frames"
        shutil.rmtree(self.dir, ignore_errors=True)
        self.dir.mkdir(parents=True)
        self.build = build
        self.narration = narration
        self.timeline: list[dict] = []
        self.n = 0
        self.scene = ""
        self.scene_t = 0.0
        self.win = None
        self.cursor: QPointF | None = None
        self.ring = 0
        self.badge = ""

    # ---- frames
    def add(self, img: QImage, dur: float) -> None:
        f = self.dir / f"{self.n:05d}.png"
        img.save(str(f))
        self.n += 1
        self.timeline.append({"file": str(f), "dur": dur, "scene": self.scene})
        self.scene_t += dur

    def hold(self, secs: float) -> None:
        self.timeline[-1]["dur"] += secs
        self.scene_t += secs

    def begin(self, scene: str) -> None:
        self.scene, self.scene_t = scene, 0.0
        print(f"scene {scene}", flush=True)

    def end(self) -> None:
        _, need = narration_plan(self.narration["scenes"][self.scene])
        if self.scene_t < need:
            self.hold(need - self.scene_t)

    def until_sentence(self, i: int) -> None:
        """Hold the current frame until sentence i of this scene's narration starts."""
        times, _ = narration_plan(self.narration["scenes"][self.scene])
        if i < len(times) and self.scene_t < times[i][0]:
            self.hold(times[i][0] - self.scene_t)

    @staticmethod
    def wait(ms: int) -> None:
        QTest.qWait(ms)

    # ---- composing the app frame
    def grab_app(self) -> QImage:
        """The window plus any visible sheet, dialog or tooltip, in device pixels."""
        w = self.win
        QApplication.processEvents()
        pm = w.grab()
        dpr = pm.devicePixelRatio()
        img = pm.toImage().convertToFormat(QImage.Format_ARGB32)
        img.setDevicePixelRatio(1)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        origin = w.mapToGlobal(QPoint(0, 0))
        for tl in QApplication.topLevelWidgets():
            if tl is w or not tl.isVisible() or tl.windowType() == Qt.Desktop or tl.width() < 2:
                continue
            sub = tl.grab()
            sub.setDevicePixelRatio(1)
            g = tl.mapToGlobal(QPoint(0, 0)) - origin
            x, y = g.x() * dpr, g.y() * dpr
            if isinstance(tl, QDialog):
                if not (0 <= x <= img.width() - sub.width() and 0 <= y <= img.height() - sub.height()):
                    x, y = (img.width() - sub.width()) / 2, 0  # a sheet hangs from the top of the window
                for i in range(14, 0, -2):  # soft shadow
                    p.fillRect(QRectF(x - i, y - i / 2, sub.width() + 2 * i, sub.height() + 2 * i),
                               QColor(0, 0, 0, 10))
            p.drawPixmap(QPointF(x, y), sub)
        p.end()
        return img

    def compose(self, app: QImage) -> QImage:
        """The 1920x1080 frame: the app on top, the (empty) caption band below, cursor and badge on top."""
        out = QImage(W, H, QImage.Format_ARGB32)
        out.fill(BG)
        p = QPainter(out)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(QRectF(0, 0, W, APP_H), app)
        s = W / WIN[0]  # points -> video pixels
        if self.cursor is not None:
            c = QPointF(self.cursor.x() * s, self.cursor.y() * s)
            if self.ring:
                r = 10 + self.ring * 7
                p.setPen(QPen(QColor(59, 130, 246, max(0, 230 - self.ring * 40)), 5))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(c, r, r)
            k = 1.9
            arrow = QPolygonF([QPointF(c.x() + x * k, c.y() + y * k) for x, y in
                               [(0, 0), (0, 17), (4.5, 13), (7.5, 20), (10, 19), (7, 12.5), (12.5, 12.5)]])
            p.setPen(QPen(QColor("black"), 2.2))
            p.setBrush(QColor("white"))
            p.drawPolygon(arrow)
        if self.badge:
            p.setFont(QFont("Helvetica Neue", 26, QFont.DemiBold))
            r = QRectF(W - 250, APP_H + 45, 210, 60)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 30))
            p.drawRoundedRect(r, 30, 30)
            p.setPen(QColor("#e5e7eb"))
            p.drawText(r, Qt.AlignCenter, self.badge)
        p.end()
        return out

    def snap(self, dur: float = 1 / FPS, app: QImage | None = None) -> None:
        self.add(self.compose(app if app is not None else self.grab_app()), dur)

    # ---- pointer
    def pos_of(self, widget, point: QPoint | None = None) -> QPointF:
        pt = point if point is not None else widget.rect().center()
        return QPointF(widget.mapToGlobal(pt) - self.win.mapToGlobal(QPoint(0, 0)))

    def move(self, widget, point: QPoint | None = None, secs: float = 0.45) -> None:
        target = self.pos_of(widget, point)
        start = self.cursor if self.cursor is not None else QPointF(WIN[0] * 0.55, WIN[1] * 0.75)
        app = self.grab_app()
        n = max(2, int(secs * FPS))
        for i in range(1, n + 1):
            t = i / n
            e = t * t * (3 - 2 * t)
            self.cursor = start + (target - start) * e
            self.snap(app=app)

    def pulse(self) -> None:
        app = self.grab_app()
        for i in range(1, 6):
            self.ring = i
            self.snap(app=app)
        self.ring = 0

    def click(self, widget, point: QPoint | None = None, secs: float = 0.45) -> None:
        self.move(widget, point, secs)
        pt = point if point is not None else widget.rect().center()
        QTest.mouseClick(widget, Qt.LeftButton, Qt.NoModifier, pt)
        self.wait(150)
        self.pulse()

    def type(self, widget, text: str, per: float = 0.07) -> None:
        for ch in text:
            QTest.keyClicks(widget, ch)
            self.snap(per)

    def drag(self, widget, dx: int, dy: int, secs: float = 2.0) -> None:
        start = widget.rect().center()
        self.move(widget, start)

        def send(kind, pt, buttons):
            ev = QMouseEvent(kind, QPointF(pt), QPointF(widget.mapToGlobal(pt)), Qt.LeftButton, buttons,
                             Qt.NoModifier)
            QApplication.sendEvent(widget, ev)

        send(QEvent.MouseButtonPress, start, Qt.LeftButton)
        n = int(secs * FPS)
        for i in range(1, n + 1):
            pt = start + QPoint(int(dx * i / n), int(dy * i / n))
            send(QEvent.MouseMove, pt, Qt.LeftButton)
            self.cursor = self.pos_of(widget, pt)
            self.wait(20)
            self.snap()
        send(QEvent.MouseButtonRelease, pt, Qt.NoButton)

    def wheel(self, widget, steps: int, delta: int = 120) -> None:
        pt = widget.rect().center()
        for _ in range(steps):
            ev = QWheelEvent(QPointF(pt), QPointF(widget.mapToGlobal(pt)), QPoint(0, 0), QPoint(0, delta),
                             Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
            QApplication.sendEvent(widget, ev)
            self.wait(40)
            self.snap(2 / FPS)

    def live(self, busy, speed: int, interval: float = 0.5) -> None:
        """Record a real, slow step (scan, export) sped up, with a badge saying so."""
        self.badge = f"▶▶  {speed}×"
        while busy():
            self.wait(int(interval * 1000))
            self.snap(interval / speed)
        self.badge = ""


# ===================================================================== cards
def canvas() -> tuple[QImage, QPainter]:
    img = QImage(W, H, QImage.Format_ARGB32)
    img.fill(BG)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    return img, p


def text(p, rect, s, size, colour="#f3f4f6", weight=QFont.Normal, align=Qt.AlignCenter, family="Helvetica Neue"):
    p.setFont(QFont(family, size, weight))
    p.setPen(QColor(colour))
    p.drawText(QRectF(*rect), align | Qt.TextWordWrap, s)


def problem_cards(names: list[str]) -> list[QImage]:
    """Asset tiles, then the same tiles with a 'cannot open' verdict."""
    out = []
    for verdict in (False, True):
        img, p = canvas()
        cols, tw, th, gap = 4, 430, 92, 22
        x0 = (W - cols * tw - (cols - 1) * gap) / 2
        for i, name in enumerate(names[:16]):
            x, y = x0 + (i % cols) * (tw + gap), 110 + (i // cols) * (th + gap)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#23262d"))
            p.drawRoundedRect(QRectF(x, y, tw, th), 14, 14)
            p.setBrush(QColor("#3a3f4a"))
            p.drawRoundedRect(QRectF(x + 20, y + 22, 48, 48), 8, 8)
            text(p, (x + 20, y + 22, 48, 48), "▣", 26, "#9ca3af")
            text(p, (x + 84, y, tw - 96, th), f"{name}.uasset", 20 if len(name) > 16 else 23, "#d1d5db", align=Qt.AlignVCenter | Qt.AlignLeft,
                 family=MONO)
        if verdict:
            p.fillRect(QRectF(0, 0, W, APP_H), QColor(22, 24, 29, 150))
            r = QRectF(W / 2 - 520, 380, 1040, 140)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#7f1d1d"))
            p.drawRoundedRect(r, 24, 24)
            text(p, (r.x(), r.y(), r.width(), r.height()), "✕   Only Unreal can open .uasset files", 46,
                 weight=QFont.DemiBold)
        p.end()
        out.append(img)
    return out


def promise_cards() -> list[QImage]:
    """Title, then the pipeline strip one step at a time."""
    steps = [("Unreal", "#374151"), ("FBX", "#374151"), ("Blender", "#374151"), ("GLB  ✓", "#166534")]
    out = []
    for k in range(len(steps) + 1):
        img, p = canvas()
        text(p, (0, 230, W, 120), "UE Mesh to GLB", 92, weight=QFont.Bold)
        text(p, (0, 360, W, 60), "Static Meshes out of Unreal, as checked .glb files", 36, "#9ca3af")
        bw, bh, gap = 300, 110, 90
        x0 = (W - 4 * bw - 3 * gap) / 2
        for i, (label, colour) in enumerate(steps[:k]):
            x = x0 + i * (bw + gap)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(colour))
            p.drawRoundedRect(QRectF(x, 560, bw, bh), 20, 20)
            text(p, (x, 560, bw, bh), label, 40, weight=QFont.DemiBold)
            if i:
                text(p, (x - gap, 560, gap, bh), "→", 48, "#9ca3af")
        p.end()
        out.append(img)
    return out


def code_card(title: str, lines: list[str], highlight: str = "") -> QImage:
    img, p = canvas()
    r = QRectF(260, 50, W - 520, APP_H - 90)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#0d1117"))
    p.drawRoundedRect(r, 18, 18)
    p.setBrush(QColor("#21262d"))
    path = QPainterPath()
    path.addRoundedRect(QRectF(r.x(), r.y(), r.width(), 64), 18, 18)
    p.drawPath(path)
    p.fillRect(QRectF(r.x(), r.y() + 40, r.width(), 24), QColor("#21262d"))
    for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        p.setBrush(QColor(c))
        p.drawEllipse(QPointF(r.x() + 34 + i * 30, r.y() + 32), 9, 9)
    text(p, (r.x(), r.y(), r.width(), 64), title, 24, "#c9d1d9")
    size = 25 if len(lines) <= 24 else max(16, int(25 * 24 / len(lines)))
    p.setFont(QFont(MONO, size))
    lh = size * 1.45
    y = r.y() + 100
    for line in lines:
        p.setPen(QColor("#7ee787") if line.startswith("$ ") else
                 QColor("#f0b429") if highlight and highlight in line else QColor("#c9d1d9"))
        p.drawText(QPointF(r.x() + 40, y), line)
        y += lh
    p.end()
    return img


def json_lines(project: Path) -> list[str]:
    """A readable excerpt of the real uemesh2glb.json."""
    d = json.loads((project / "uemesh2glb.json").read_text())
    first = next(iter(d["exports"].items()))
    short = {
        "source": d["source"],
        "settings": d["settings"],
        "ticked": d["ticked"][:2] + [f"… {len(d['ticked']) - 2} more"],
        "scan": {"at": d["scan"]["at"], "meshes": f"[ … {len(d['scan']['meshes'])} meshes … ]"},
        "exports": {first[0]: first[1], "…": f"{len(d['exports']) - 1} more"},
    }
    short["source"].pop("uproject_absolute", None)
    lines = json.dumps(short, indent=2, ensure_ascii=False).splitlines()
    return [ln if len(ln) < 92 else ln[:89] + "…" for ln in lines]


def terminal_frames(rec: Recorder, commands: list[tuple[str, list[str]]]) -> None:
    shown: list[str] = []
    for cmd, output in commands:
        typed = "$ "
        for ch in cmd:
            typed += ch
            rec.add(code_card("Terminal", shown + [typed]), 0.035)
        shown.append(typed)
        rec.hold(0.4)
        for line in output:
            shown.append(line)
            rec.add(code_card("Terminal", shown), 0.12)
        rec.hold(1.2)


def end_card() -> QImage:
    img, p = canvas()
    text(p, (0, 300, W, 120), "UE Mesh to GLB", 92, weight=QFont.Bold)
    text(p, (0, 430, W, 60), "Unreal Static Meshes → verified .glb files", 38, "#9ca3af")
    text(p, (0, 560, W, 60), "github.com/ra9r/ue-mesh-to-gbl", 34, "#60a5fa", family=MONO)
    p.end()
    return img


# ===================================================================== the demo
def find_row(w, name: str):
    from ue_mesh_to_glb.ui.mesh_table import C_NAME
    for r in range(w.proxy.rowCount()):
        if w.proxy.index(r, C_NAME).data() == name:
            return r
    raise LookupError(name)


def row_point(w, row: int, col: int) -> QPoint:
    idx = w.proxy.index(row, col)
    w.table.scrollTo(idx)
    return w.table.visualRect(idx).center()


def folder_point(w, folder: str) -> QPoint:
    it = w.folders._items[folder]
    parent = it.parent()
    while parent is not None:
        parent.setExpanded(True)
        parent = parent.parent()
    w.folders.scrollToItem(it)
    return w.folders.visualItemRect(it).center()


def header_check_point(w) -> QPoint:
    from ue_mesh_to_glb.ui.mesh_table import C_CHECK
    h = w.header
    return QPoint(h.sectionViewportPosition(C_CHECK) + h.sectionSize(C_CHECK) // 2, h.height() // 2)


def run_cli(*args) -> list[str]:
    r = subprocess.run([str(CLI), *args], capture_output=True, text=True)
    return (r.stdout + r.stderr).splitlines()


def record(build: Path) -> None:
    from ue_mesh_to_glb.ui.main_window import MainWindow
    from ue_mesh_to_glb.ui.mesh_table import C_CHECK, C_NAME, C_RESULT

    narration = json.loads((build / "narration.json").read_text())
    rec = Recorder(build, narration)
    QMessageBox.exec = lambda self: (self.show(), 0)[1]  # the summary box must not block the recording

    shutil.rmtree(PROJECT, ignore_errors=True)
    DEMO.mkdir(parents=True, exist_ok=True)
    ini = build / "settings.ini"
    ini.unlink(missing_ok=True)
    qs = QSettings(str(ini), QSettings.IniFormat)
    user_blender = QSettings("ue-mesh-to-glb", "ue-mesh-to-glb").value("blender_path", "", str)
    if user_blender:
        qs.setValue("blender_path", user_blender)

    w = MainWindow(qs, open_last=False)
    w.resize(*WIN)
    w.move(80, 80)
    w.show()
    w.raise_()
    w.activateWindow()
    rec.win = w
    rec.wait(1500)

    # ---- 3. create a project
    rec.begin("project")
    rec.snap()
    rec.hold(1.2)
    rec.click(w.welcome_btn)
    rec.wait(500)
    dlg = w._dialog
    rec.snap()
    rec.hold(0.5)
    rec.click(dlg.folder)
    rec.type(dlg.folder, str(PROJECT), per=0.03)
    rec.click(dlg.source)
    rec.type(dlg.source, SOURCE, per=0.045)
    rec.wait(300)
    rec.snap()
    rec.hold(2.2)
    rec.click(dlg.ok_btn)
    rec.wait(900)
    rec.snap()
    rec.hold(1.2)
    rec.end()

    # ---- 4. scan
    rec.begin("scan")
    rec.click(w.scan_btn)
    rec.live(w.is_busy, 4)
    rec.wait(800)
    rec.snap()
    rec.hold(2.0)
    rec.end()

    # ---- 5. find
    rec.begin("find")
    rec.click(w.search)
    rec.type(w.search, "booster", per=0.1)
    rec.hold(1.6)
    w.search.clear()
    rec.snap(0.3)
    rec.click(w.folders.viewport(), folder_point(w, "/Game/Simmm/hologram"))
    rec.hold(1.6)
    rec.click(w.folders.viewport(), folder_point(w, "/Game/D6scend/Assets/Meshes"))
    rec.hold(1.6)
    rec.end()

    # ---- 6. tick
    rec.begin("tick")
    rec.click(w.folders.viewport(), folder_point(w, "/Game/D6scend/Assets/Meshes/Booster"))
    rec.hold(0.6)
    rec.click(w.header.viewport(), header_check_point(w))
    rec.hold(0.8)
    rec.click(w.folders.viewport(), folder_point(w, ""))
    rec.hold(0.4)
    for name in ("SM_Frame", "SM_FX_arc"):
        rec.click(w.table.viewport(), row_point(w, find_row(w, name), C_CHECK))
    rec.move(w.export_btn)
    rec.hold(1.4)
    rec.end()

    # ---- 7. export
    rec.begin("export")
    rec.click(w.export_btn)
    rec.wait(600)
    sheet = w.sheet
    rec.snap()
    rec.hold(2.8)
    rec.click(sheet.export_btn)
    rec.live(w.is_busy, 4)
    rec.wait(800)
    box = next(b for b in QApplication.topLevelWidgets() if isinstance(b, QMessageBox) and b.isVisible())
    rec.snap()
    rec.hold(2.5)
    close = next(b for b in box.buttons() if box.buttonRole(b) == QMessageBox.RejectRole)
    rec.click(close)
    rec.wait(300)
    rec.snap()
    rec.end()

    # ---- 8. preview
    rec.begin("preview")
    rec.click(w.table.viewport(), row_point(w, find_row(w, "SM_Frame"), C_NAME))
    rec.wait(1500)
    rec.snap()
    rec.hold(1.2)
    rec.drag(w.preview.view, 240, 30, secs=2.2)
    rec.wheel(w.preview.view, 4, delta=30)
    rec.hold(1.5)
    rec.end()

    # ---- 9. problems
    rec.begin("problems")
    rec.move(w.show_box)
    w.set_show("problems")
    rec.pulse()
    rec.hold(0.8)
    rec.click(w.table.viewport(), row_point(w, 0, C_NAME))
    rec.wait(1200)
    pt = row_point(w, 0, C_RESULT)
    rec.move(w.table.viewport(), pt)
    QToolTip.showText(w.table.viewport().mapToGlobal(pt + QPoint(10, 16)),
                      w.proxy.index(0, C_RESULT).data(Qt.ToolTipRole), w.table.viewport())
    rec.wait(400)
    rec.snap()
    rec.hold(2.0)
    rec.until_sentence(2)
    QToolTip.hideText()
    rec.wait(200)
    rec.move(w.show_box)
    w.set_show("not_exported")
    rec.pulse()
    rec.hold(1.0)
    rec.end()

    # ---- 10. it remembers
    rec.begin("remembers")
    w.set_show("all")
    rec.snap(0.4)
    geo = w.geometry()
    w.close()
    rec.wait(300)
    black, p = canvas()
    p.end()
    rec.add(black, 0.6)
    w2 = MainWindow(qs, open_last=True)
    w2.setGeometry(geo)
    w2.show()
    w2.raise_()
    rec.win = w2
    rec.cursor = None
    rec.wait(2000)
    rec.snap()
    rec.hold(2.6)
    rec.add(code_card(f"{PROJECT.name}/uemesh2glb.json", json_lines(PROJECT), highlight='"Verified"'), 4.5)
    rec.end()
    w2.close()

    # ---- 11. command line (real runs, output trimmed to its summary lines)
    rec.begin("cli")
    proj = f'"{PROJECT}"'
    info = run_cli("info", str(PROJECT))
    export = [ln for ln in run_cli("export", str(PROJECT), "--select", "SM_Goal*")
              if re.match(r"^(\[|Exported|  (WARNING|MISMATCH|FAILED))", ln)]
    export = [ln if len(ln) < 92 else ln[:89] + "…" for ln in export]
    terminal_frames(rec, [(f"ue-mesh-to-glb info {proj}", info),
                          (f"ue-mesh-to-glb export {proj} --select 'SM_Goal*'", export)])
    rec.end()

    # ---- 1, 2, 12. cards (recorded last: they use the real scan)
    names = [m["name"] for m in json.loads((PROJECT / "uemesh2glb.json").read_text())["scan"]["meshes"]]
    rec.begin("problem")
    a, b = problem_cards(names)
    rec.add(a, 0.5)
    rec.until_sentence(1)
    rec.add(b, 1.0)
    rec.end()
    rec.begin("promise")
    for img in promise_cards():
        rec.add(img, 0.55)
    rec.end()
    rec.begin("end")
    rec.add(end_card(), 1.0)
    rec.end()

    order = {s["id"]: i for i, s in enumerate(SCENES)}
    rec.timeline.sort(key=lambda e: order[e["scene"]])  # stable: frames keep their order within a scene
    (build / "timeline.json").write_text(json.dumps(rec.timeline, indent=1))
    print(f"{rec.n} frames, {sum(e['dur'] for e in rec.timeline):.1f} s")


if __name__ == "__main__":
    app = QApplication(sys.argv[:1])
    app.setApplicationName("UE Mesh to GLB")
    os.chdir(REPO)
    record(Path(sys.argv[1]).resolve())
