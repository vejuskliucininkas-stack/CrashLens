"""The CrashLens logo, drawn in code (sharp at any size)."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)

from crashlens import buildinfo

# A camera-lens aperture with one blade knocked out of place: "lens" + "something
# is off" - the thing CrashLens finds.
TILE_TOP = "#1e293b"
TILE_BOTTOM = "#0b1120"
RIM = "#334155"
BLADES = ("#38bdf8", None, "#2563eb", "#1d4ed8", "#3b82f6", "#60a5fa")
ODD_BLADE = ("#f59e0b", "#fcd34d")  # amber gradient

# The Dev (test) edition: the same lens on a bright orange tile, so the two apps
# can never be confused - on the Desktop, in the taskbar or in the Start menu.
DEV = {
    "tile": ("#fb923c", "#c2410c"),
    "rim": "#7c2d12",
    "blades": ("#ffffff", None, "#ffedd5", "#fed7aa", "#fff7ed", "#ffffff"),
    "odd": ("#0f172a", "#334155"),
    "edge": "#9a3412",
}


def draw(p: QPainter, size: float, dev: bool = False) -> None:
    s = size
    tile = DEV["tile"] if dev else (TILE_TOP, TILE_BOTTOM)
    rim = DEV["rim"] if dev else RIM
    blades = DEV["blades"] if dev else BLADES
    odd = DEV["odd"] if dev else ODD_BLADE
    edge = DEV["edge"] if dev else TILE_BOTTOM
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    g = QLinearGradient(0, 0, 0, s)
    g.setColorAt(0, QColor(tile[0]))
    g.setColorAt(1, QColor(tile[1]))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(g))
    p.drawRoundedRect(QRectF(0, 0, s, s), s * 0.23, s * 0.23)

    cx = cy = s / 2
    r = s * 0.33
    p.setPen(QPen(QColor(rim), s * 0.035))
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
        if blades[i] is None:
            mid = math.radians(a0 + 30)
            p.translate(s * kick * math.cos(mid), s * kick * math.sin(mid))
            bg = QLinearGradient(cx, cy, cx + r * math.cos(mid), cy + r * math.sin(mid))
            bg.setColorAt(0, QColor(odd[0]))
            bg.setColorAt(1, QColor(odd[1]))
            p.setBrush(QBrush(bg))
        else:
            p.setBrush(QColor(blades[i]))
        p.setPen(QPen(QColor(edge), s * 0.018))
        p.drawPath(path)
        p.restore()


def draw_dev_mark(p: QPainter, size: float) -> None:
    """Amber "DEV" tag in the corner, so the test edition is never mistaken for the real one."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#0f172a"))
    if size < 32:  # too small for letters: a dot
        d = size * 0.42
        p.drawEllipse(QRectF(size - d, size - d, d, d))
    else:
        h = size * 0.30
        rect = QRectF(size * 0.30, size - h, size * 0.70, h)
        p.drawRoundedRect(rect, h * 0.3, h * 0.3)
        font = QFont()
        font.setBold(True)
        font.setPixelSize(max(8, int(h * 0.7)))
        p.setFont(font)
        p.setPen(QColor("#ffffff"))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, "DEV")
    p.restore()


def pixmap(size: int, dev: bool | None = None) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    is_dev = buildinfo.IS_DEV if dev is None else dev
    draw(p, size, is_dev)
    if is_dev and size >= 32:
        draw_dev_mark(p, size)
    p.end()
    return pm


def icon(dev: bool | None = None) -> QIcon:
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(pixmap(s, dev))
    return ic
