"""Small line icons drawn in code (no image files), in any colour."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

SIZE = 22


def _pen(p: QPainter, color: str, width: float = 1.8) -> None:
    pen = QPen(QColor(color), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)


def _home(p: QPainter, s: float) -> None:
    path = QPainterPath(QPointF(s * 0.15, s * 0.48))
    path.lineTo(s * 0.5, s * 0.17)
    path.lineTo(s * 0.85, s * 0.48)
    p.drawPath(path)
    p.drawRoundedRect(QRectF(s * 0.25, s * 0.42, s * 0.5, s * 0.42), 2, 2)
    p.drawLine(QPointF(s * 0.5, s * 0.84), QPointF(s * 0.5, s * 0.64))


def _wrench(p: QPainter, s: float) -> None:
    p.drawLine(QPointF(s * 0.22, s * 0.78), QPointF(s * 0.55, s * 0.45))
    p.drawArc(QRectF(s * 0.48, s * 0.15, s * 0.36, s * 0.36), 200 * 16, 280 * 16)


def _help(p: QPainter, s: float) -> None:
    path = QPainterPath()
    path.addRoundedRect(QRectF(s * 0.14, s * 0.18, s * 0.72, s * 0.52), 5, 5)
    p.drawPath(path)
    tail = QPainterPath(QPointF(s * 0.32, s * 0.70))
    tail.lineTo(s * 0.28, s * 0.86)
    tail.lineTo(s * 0.48, s * 0.70)
    p.drawPath(tail)
    for x in (0.34, 0.5, 0.66):
        p.drawPoint(QPointF(s * x, s * 0.44))


def _gear(p: QPainter, s: float) -> None:
    c = QPointF(s / 2, s / 2)
    p.drawEllipse(c, s * 0.13, s * 0.13)
    p.drawEllipse(c, s * 0.27, s * 0.27)
    import math

    for i in range(8):
        a = i * math.pi / 4
        p.drawLine(
            QPointF(c.x() + math.cos(a) * s * 0.27, c.y() + math.sin(a) * s * 0.27),
            QPointF(c.x() + math.cos(a) * s * 0.38, c.y() + math.sin(a) * s * 0.38),
        )


def _list(p: QPainter, s: float) -> None:
    for y in (0.3, 0.5, 0.7):
        p.drawPoint(QPointF(s * 0.22, s * y))
        p.drawLine(QPointF(s * 0.36, s * y), QPointF(s * 0.8, s * y))


def _star(p: QPainter, s: float) -> None:
    import math

    path = QPainterPath()
    for i in range(10):
        r = s * (0.36 if i % 2 == 0 else 0.15)
        a = -math.pi / 2 + i * math.pi / 5
        pt = QPointF(s / 2 + math.cos(a) * r, s * 0.53 + math.sin(a) * r)
        if i == 0:
            path.moveTo(pt)
        else:
            path.lineTo(pt)
    path.closeSubpath()
    p.drawPath(path)


def _inbox(p: QPainter, s: float) -> None:
    path = QPainterPath(QPointF(s * 0.15, s * 0.55))
    path.lineTo(s * 0.36, s * 0.55)
    path.lineTo(s * 0.42, s * 0.66)
    path.lineTo(s * 0.58, s * 0.66)
    path.lineTo(s * 0.64, s * 0.55)
    path.lineTo(s * 0.85, s * 0.55)
    p.drawPath(path)
    p.drawRoundedRect(QRectF(s * 0.15, s * 0.22, s * 0.7, s * 0.58), 3, 3)


def _check(p: QPainter, s: float) -> None:
    path = QPainterPath(QPointF(s * 0.22, s * 0.52))
    path.lineTo(s * 0.42, s * 0.72)
    path.lineTo(s * 0.8, s * 0.3)
    p.drawPath(path)


def _chevron(p: QPainter, s: float) -> None:
    path = QPainterPath(QPointF(s * 0.28, s * 0.4))
    path.lineTo(s * 0.5, s * 0.62)
    path.lineTo(s * 0.72, s * 0.4)
    p.drawPath(path)


DRAW = {
    "home": _home,
    "fix": _wrench,
    "help": _help,
    "settings": _gear,
    "details": _list,
    "feedback": _star,
    "reports": _inbox,
    "check": _check,
    "chevron": _chevron,
}


def pixmap(
    name: str, color: str, size: int = SIZE, width: float = 1.8, scale: float = 2.0
) -> QPixmap:
    px = int(size * scale)
    pm = QPixmap(px, px)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    _pen(p, color, width * scale)
    DRAW[name](p, px)
    p.end()
    pm.setDevicePixelRatio(scale)
    return pm


def icon(name: str, normal: str, selected: str) -> QIcon:
    ic = QIcon()
    ic.addPixmap(pixmap(name, normal), QIcon.Mode.Normal)
    ic.addPixmap(pixmap(name, selected), QIcon.Mode.Selected)
    ic.addPixmap(pixmap(name, selected), QIcon.Mode.Active)
    return ic
