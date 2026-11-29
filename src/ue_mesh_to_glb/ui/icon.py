"""The app icon, drawn in code (no image files): an orange wireframe cube with "GLB" on a navy tile."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

NAVY_TOP, NAVY_BOTTOM, ORANGE = QColor("#2C5282"), QColor("#152238"), QColor("#F08C2E")


def icon_image(size: int = 1024) -> QImage:
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    s = size / 1024.0
    # macOS-style tile: 824 px rounded square centred on a 1024 canvas
    tile = QRectF(100 * s, 100 * s, 824 * s, 824 * s)
    g = QLinearGradient(tile.topLeft(), tile.bottomLeft())
    g.setColorAt(0, NAVY_TOP)
    g.setColorAt(1, NAVY_BOTTOM)
    path = QPainterPath()
    path.addRoundedRect(tile, 185 * s, 185 * s)
    p.fillPath(path, g)
    # isometric cube
    cx, cy, r = 512 * s, 430 * s, 210 * s
    top = QPointF(cx, cy - r)
    ul, ur = QPointF(cx - r * 0.87, cy - r * 0.5), QPointF(cx + r * 0.87, cy - r * 0.5)
    mid = QPointF(cx, cy)
    ll, lr = QPointF(cx - r * 0.87, cy + r * 0.5), QPointF(cx + r * 0.87, cy + r * 0.5)
    bot = QPointF(cx, cy + r)
    faces = [([top, ur, mid, ul], 70), ([ul, mid, bot, ll], 40), ([mid, ur, lr, bot], 20)]
    for pts, alpha in faces:
        f = QPainterPath(pts[0])
        for q in pts[1:]:
            f.lineTo(q)
        f.closeSubpath()
        c = QColor(ORANGE)
        c.setAlpha(alpha)
        p.fillPath(f, c)
    pen = QPen(ORANGE, 26 * s)
    pen.setJoinStyle(Qt.RoundJoin)
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    for a, b in [(top, ur), (ur, lr), (lr, bot), (bot, ll), (ll, ul), (ul, top), (ul, mid), (mid, ur), (mid, bot)]:
        p.drawLine(a, b)
    # label
    font = QFont()
    font.setPixelSize(int(150 * s))
    font.setBold(True)
    p.setFont(font)
    p.setPen(QColor("white"))
    p.drawText(QRectF(tile.left(), 690 * s, tile.width(), 180 * s), Qt.AlignHCenter | Qt.AlignTop, "GLB")
    p.end()
    return img


def app_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 32, 64, 128, 256, 512):
        icon.addPixmap(QPixmap.fromImage(icon_image(size)))
    return icon
