"""Small notices that slide in at the bottom of the window and fade away by themselves."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer
from PySide6.QtWidgets import QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QWidget

from crashlens.gui import style as theme


class Toast(QFrame):
    def __init__(self, parent: QWidget, text: str, level: str = "ok", ms: int = 6000) -> None:
        super().__init__(parent)
        self.setObjectName("Toast")
        c = theme.colors()
        accent = c.get(level, c["accent"])
        self.setStyleSheet(
            f"QFrame#Toast {{ background:{c['card']}; border:1px solid {c['border']};"
            f" border-left:5px solid {accent}; border-radius:12px; }}"
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        self.label = QLabel(text)
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.label)
        self.setMinimumWidth(320)
        self.setMaximumWidth(460)
        self.adjustSize()
        self._effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._effect)
        self._effect.setOpacity(0.0)
        self._anim = QPropertyAnimation(self._effect, b"opacity", self)
        self._anim.setDuration(220)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.place()
        self.show()
        self.raise_()
        self._fade(1.0)
        # The timer belongs to the notice, so it can never fire after the notice is gone.
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)
        self._timer.start(ms)
        self._closing = False

    def place(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        self.adjustSize()
        margin = 24
        self.move(parent.width() - self.width() - margin, parent.height() - self.height() - margin)

    def _fade(self, to: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._effect.opacity())
        self._anim.setEndValue(to)
        self._anim.start()

    def dismiss(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._timer.stop()
        self._fade(0.0)
        self._anim.finished.connect(self.deleteLater)

    def mousePressEvent(self, _event) -> None:  # noqa: N802 - Qt API
        self.dismiss()
