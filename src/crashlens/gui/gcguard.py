"""Run Python's garbage collector only on the GUI thread.

Python's automatic garbage collector can start on ANY thread - including the
background thread that runs a scan or a fix. If it then frees Qt window objects
there, Qt may deadlock or crash, because widgets must only be destroyed on the
GUI thread. So automatic collection is switched off and a timer on the GUI
thread collects instead (the same approach pyqtgraph uses).
"""

from __future__ import annotations

import gc

from PySide6.QtCore import QObject, QTimer

INTERVAL_MS = 2000

_guard: MainThreadGC | None = None


class MainThreadGC(QObject):
    def __init__(self, interval_ms: int = INTERVAL_MS) -> None:
        super().__init__()
        gc.disable()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.collect)
        self.timer.start(interval_ms)

    def collect(self) -> None:
        # Cheap check first, full collection only when generation 0 is over its threshold.
        threshold = gc.get_threshold()[0]
        if gc.get_count()[0] > threshold:
            gc.collect(0)
            if gc.get_count()[1] > gc.get_threshold()[1]:
                gc.collect(1)
                if gc.get_count()[2] > gc.get_threshold()[2]:
                    gc.collect(2)


def install(interval_ms: int = INTERVAL_MS) -> MainThreadGC:
    """Call once, from the GUI thread, after the QApplication exists."""
    global _guard
    if _guard is None:
        _guard = MainThreadGC(interval_ms)
    return _guard
