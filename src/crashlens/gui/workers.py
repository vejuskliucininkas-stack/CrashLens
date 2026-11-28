"""Background workers so scans and repairs never freeze the window."""

from __future__ import annotations

import threading

from PySide6.QtCore import QCoreApplication, QObject, Signal, Slot

from crashlens.core.models import ScanReport
from crashlens.environment import Environment
from crashlens.repairs.executor import Approval, RepairOutcome


def _go_home(worker: QObject) -> None:
    """Hand the finished worker back to the GUI thread before reporting.

    Then the window can tidy up the worker and its thread on the GUI thread, and no
    Qt or Python object is ever freed on the dying background thread (which could
    deadlock the window)."""
    app = QCoreApplication.instance()
    if app is not None:
        worker.moveToThread(app.thread())


class ScanWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)  # ScanReport
    failed = Signal(str)

    def __init__(self, env: Environment, days: int) -> None:
        super().__init__()
        self.env = env
        self.days = days
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    @Slot()
    def run(self) -> None:
        try:
            report: ScanReport = self.env.scanner(self.days).run(
                progress=lambda i, t, n: self.progress.emit(i, t, n),
                cancelled=self._cancel.is_set,
            )
        except Exception as exc:  # pragma: no cover - scanner already isolates checks
            _go_home(self)
            self.failed.emit(f"{type(exc).__name__}: {exc}")
            return
        _go_home(self)
        self.finished.emit(report)


class RepairWorker(QObject):
    finished = Signal(object)  # RepairOutcome
    failed = Signal(str)

    def __init__(self, env: Environment, repair_id: str, approval: Approval) -> None:
        super().__init__()
        self.env = env
        self.repair_id = repair_id
        self.approval = approval

    @Slot()
    def run(self) -> None:
        try:
            outcome: RepairOutcome = self.env.executor.execute(self.repair_id, self.approval)
        except Exception as exc:
            _go_home(self)
            self.failed.emit(str(exc))
            return
        _go_home(self)
        self.finished.emit(outcome)


class BatchRepairWorker(QObject):
    """Runs several approved fixes; admin ones share one Windows permission prompt."""

    progress = Signal(int, int, str)
    finished = Signal(object)  # list[RepairOutcome]
    failed = Signal(str)

    def __init__(self, env: Environment, items: list[tuple[str, Approval]]) -> None:
        super().__init__()
        self.env = env
        self.items = items

    @Slot()
    def run(self) -> None:
        try:
            outcomes = self.env.executor.execute_many(
                self.items, progress=lambda i, t, n: self.progress.emit(i, t, n)
            )
        except Exception as exc:
            _go_home(self)
            self.failed.emit(str(exc))
            return
        _go_home(self)
        self.finished.emit(outcomes)
