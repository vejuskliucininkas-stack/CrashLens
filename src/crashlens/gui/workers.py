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


class UpdateCheckWorker(QObject):
    """Asks GitHub whether a newer version of this edition is out."""

    finished = Signal(object)  # UpdateInfo or None (up to date)
    failed = Signal(str)

    def __init__(self, channel: str, build: int) -> None:
        super().__init__()
        self.channel = channel
        self.build = build

    @Slot()
    def run(self) -> None:
        from crashlens import update

        try:
            info = update.check(self.channel, self.build)
        except update.UpdateError as exc:
            _go_home(self)
            self.failed.emit(str(exc))
            return
        except Exception as exc:  # never let an update check crash the app
            _go_home(self)
            self.failed.emit(f"The update check failed ({type(exc).__name__}).")
            return
        _go_home(self)
        self.finished.emit(info)


class UpdateDownloadWorker(QObject):
    """Downloads and verifies a new .exe next to the running one."""

    progress = Signal(int, int, str)
    finished = Signal(object)  # Path of the verified new .exe
    failed = Signal(str)

    def __init__(self, info, dest_dir) -> None:
        super().__init__()
        self.info = info
        self.dest_dir = dest_dir

    @Slot()
    def run(self) -> None:
        from crashlens import update

        last = [-1]

        def report(done: int, total: int) -> None:
            pct = int(done * 100 / total) if total else 0
            if pct != last[0]:
                last[0] = pct
                self.progress.emit(pct, 100, "")

        try:
            path = update.download(self.info, self.dest_dir, report)
        except update.UpdateError as exc:
            _go_home(self)
            self.failed.emit(str(exc))
            return
        except Exception as exc:
            _go_home(self)
            self.failed.emit(f"The download failed ({type(exc).__name__}).")
            return
        _go_home(self)
        self.finished.emit(path)


class FeedbackWorker(QObject):
    """Sends a review or problem report; keeps it in the outbox if offline."""

    finished = Signal(str)  # "sent" or "queued"
    failed = Signal(str)

    def __init__(self, fb, outbox) -> None:
        super().__init__()
        self.fb = fb
        self.outbox = outbox

    @Slot()
    def run(self) -> None:
        from crashlens import feedback

        try:
            feedback.send_pending(self.outbox)
            feedback.send(self.fb)
            status = "sent"
        except feedback.FeedbackError:
            try:
                feedback.save_to_outbox(self.fb, self.outbox)
                status = "queued"
            except OSError as exc:
                _go_home(self)
                self.failed.emit(f"The report couldn't be saved ({exc}).")
                return
        except Exception as exc:
            _go_home(self)
            self.failed.emit(f"Sending failed ({type(exc).__name__}).")
            return
        _go_home(self)
        self.finished.emit(status)


class OutboxWorker(QObject):
    """At start-up: send reports that were saved while the PC was offline."""

    finished = Signal(int)
    failed = Signal(str)

    def __init__(self, outbox) -> None:
        super().__init__()
        self.outbox = outbox

    @Slot()
    def run(self) -> None:
        from crashlens import feedback

        try:
            sent = feedback.send_pending(self.outbox)
        except Exception as exc:
            _go_home(self)
            self.failed.emit(type(exc).__name__)
            return
        _go_home(self)
        self.finished.emit(sent)


class ReportsWorker(QObject):
    """Dev edition: download the reports people sent."""

    finished = Signal(object)  # list[Report]
    failed = Signal(str)

    def __init__(self, url: str) -> None:
        super().__init__()
        self.url = url

    @Slot()
    def run(self) -> None:
        from crashlens import feedback

        try:
            reports = feedback.fetch_reports(self.url)
        except feedback.FeedbackError as exc:
            _go_home(self)
            self.failed.emit(str(exc))
            return
        except Exception as exc:
            _go_home(self)
            self.failed.emit(f"Couldn't read the reports ({type(exc).__name__}).")
            return
        _go_home(self)
        self.finished.emit(reports)


class TrialCheckWorker(QObject):
    """Asks codestore.lt whether this PC has bought the full version yet."""

    finished = Signal(object)  # license.Trial
    failed = Signal(str)

    def __init__(self, first_start: str) -> None:
        super().__init__()
        self.first_start = first_start

    @Slot()
    def run(self) -> None:
        from crashlens import license

        try:
            result = license.trial(first_start=self.first_start)
        except Exception as exc:
            _go_home(self)
            self.failed.emit(type(exc).__name__)
            return
        _go_home(self)
        self.finished.emit(result)
