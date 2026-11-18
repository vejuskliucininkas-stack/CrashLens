"""The CrashLens logo, drawn in code (sharp at any size)."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)

# A camera-lens aperture with one blade knocked out of place: "lens" + "something
# is off" - the thing CrashLens finds.
TILE_TOP = "#1e293b"
TILE_BOTTOM = "#0b1120"
RIM = "#334155"
BLADES = ("#38bdf8", None, "#2563eb", "#1d4ed8", "#3b82f6", "#60a5fa")
ODD_BLADE = ("#f59e0b", "#fcd34d")  # amber gradient


def draw(p: QPainter, size: float) -> None:
    s = size
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    g = QLinearGradient(0, 0, 0, s)
    g.setColorAt(0, QColor(TILE_TOP))
    g.setColorAt(1, QColor(TILE_BOTTOM))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(g))
    p.drawRoundedRect(QRectF(0, 0, s, s), s * 0.23, s * 0.23)

    cx = cy = s / 2
    r = s * 0.33
    p.setPen(QPen(QColor(RIM), s * 0.035))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(cx, cy), r + s * 0.045, r + s * 0.045)

    swirl, hole, kick = 18, 0.12, 0.05
    inner = [
        QPointF(
            cx + s * hole * math.cos(math.radians(i * 60 - 90)),
            cy + s * hole * math.sin(math.radians(i * 60 - 90)),
        )
        for i in range(6)
    ]
    for i in range(6):
        a0 = i * 60 - 90 + swirl
        path = QPainterPath(inner[i])
        path.lineTo(cx + r * math.cos(math.radians(a0)), cy + r * math.sin(math.radians(a0)))
        path.arcTo(QRectF(cx - r, cy - r, 2 * r, 2 * r), -a0, -60)
        path.lineTo(inner[(i + 1) % 6])
        path.closeSubpath()
        p.save()
        if BLADES[i] is None:
            mid = math.radians(a0 + 30)
            p.translate(s * kick * math.cos(mid), s * kick * math.sin(mid))
            bg = QLinearGradient(cx, cy, cx + r * math.cos(mid), cy + r * math.sin(mid))
            bg.setColorAt(0, QColor(ODD_BLADE[0]))
            bg.setColorAt(1, QColor(ODD_BLADE[1]))
            p.setBrush(QBrush(bg))
        else:
            p.setBrush(QColor(BLADES[i]))
        p.setPen(QPen(QColor(TILE_BOTTOM), s * 0.018))
        p.drawPath(path)
        p.restore()


def pixmap(size: int) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    draw(p, size)
    p.end()
    return pm


def icon() -> QIcon:
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(pixmap(s))
    return ic
