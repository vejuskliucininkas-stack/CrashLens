"""The main CrashLens window - made for people who have never used a PC tool before."""

from __future__ import annotations

import contextlib
import html
import logging
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import (
    QByteArray,
    QElapsedTimer,
    QEvent,
    QSize,
    Qt,
    QThread,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from crashlens import APP_NAME, __version__, buildinfo, feedback, feedback_config, update
from crashlens.core.models import Finding, ScanReport, Severity
from crashlens.core.platform import relaunch_as_admin
from crashlens.core.settings import LOOKBACK_CHOICES, Settings
from crashlens.environment import Environment
from crashlens.fixplan import FixPlan, build_plan
from crashlens.gui import friendly, icons, logo
from crashlens.gui import style as theme
from crashlens.gui.dashboard import ScoreRing, Tile, placeholder_tiles, tiles_from_metrics
from crashlens.gui.dialogs import (
    ConfirmRepairDialog,
    Expander,
    FindingDialog,
    FixAllDialog,
    button,
    label,
)
from crashlens.gui.toast import Toast
from crashlens.gui.workers import (
    BatchRepairWorker,
    FeedbackWorker,
    OutboxWorker,
    RepairWorker,
    ReportsWorker,
    ScanWorker,
    TrialCheckWorker,
    UpdateCheckWorker,
    UpdateDownloadWorker,
)
from crashlens.repairs.catalog import REPAIRS
from crashlens.report import render, write_report
from crashlens.triage import Triage, ago, is_event, score_label, triage

P_WELCOME, P_HOME, P_FIX, P_HELP, P_SETTINGS, P_DETAILS, P_FEEDBACK, P_REPORTS, P_DEV = range(9)
NAV_ICONS = ("home", "fix", "help", "settings", "details", "reports")
RELEASES_URL = update.page_url(buildinfo.CHANNEL)
VERSION_TEXT = buildinfo.version_text(__version__)
PUBLISH_URL = f"https://github.com/{buildinfo.REPO}/actions/workflows/publish.yml"


def licence_urls() -> tuple[str, str]:
    from crashlens import license

    return license.BUY_URL, license.ADMIN_URL


NAV = [
    ("Home", P_HOME),
    ("Fix tools", P_FIX),
    ("Get help", P_HELP),
    ("Settings", P_SETTINGS),
    ("Details", P_DETAILS),
    ("Developer", P_DEV),  # Dev edition only
]
# Opened from Settings (no menu item of their own); the menu keeps Settings selected.
SUB_PAGES = {P_FEEDBACK: P_SETTINGS, P_REPORTS: P_SETTINGS}
ALWAYS_SUGGEST = ("sfc_scan", "open_windows_update", "open_storage_settings")


def _clear(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())


_log = logging.getLogger(__name__)


class FitScrollArea(QScrollArea):
    """A scroll area whose page always grows to fit its (word-wrapped) content.

    Qt does not enforce a minimum height on pages whose layout uses
    height-for-width (wrapped labels), so content added later would be squashed.
    """

    def __init__(self) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._pending = False
        self.fit_count = 0  # for tests: how often the page re-measured itself
        self._last_width = -1
        self._burst = 0  # re-measures in a row without a pause (loop guard)
        self._burst_clock = QElapsedTimer()
        self._burst_clock.start()

    def setWidget(self, widget: QWidget) -> None:  # noqa: N802 - Qt API
        super().setWidget(widget)
        widget.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt API
        if obj is self.widget() and event.type() == QEvent.Type.LayoutRequest:
            self._schedule()
        return super().eventFilter(obj, event)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._schedule()

    def _schedule(self) -> None:
        if self._pending:
            return
        self._pending = True
        # Loop guard: normally re-measure straight away, but if the page keeps asking
        # (more than 30 times without a half-second pause) slow down to 5 times a
        # second, so a layout that never settles can never freeze the window.
        if self._burst_clock.restart() > 500:
            self._burst = 0
        self._burst += 1
        if self._burst == 31:
            _log.warning("page layout is not settling (width %s); slowing re-measure", self.width())
        QTimer.singleShot(0 if self._burst <= 30 else 200, self._fit)

    def _fit(self) -> None:
        self._pending = False
        inner = self.widget()
        if inner is None or inner.layout() is None:
            return
        # Measure as if the vertical scrollbar were always shown. Using the live viewport
        # width made the page oscillate forever: taller page -> scrollbar appears ->
        # narrower page -> text wraps differently -> scrollbar disappears -> ...
        # which froze the window.
        bar = max(self.verticalScrollBar().sizeHint().width(), 12)
        width = max(1, self.width() - 2 * self.frameWidth() - bar)
        lay = inner.layout()
        needed = lay.totalHeightForWidth(width) if lay.hasHeightForWidth() else 0
        needed = max(needed, lay.totalMinimumSize().height())
        self.fit_count += 1
        current = inner.minimumHeight()
        if abs(current - needed) <= 1:
            return
        if needed < current and width == self._last_width and self._burst > 30:
            return  # flip-flopping at the same width: keep the taller size, stop here
        self._last_width = width
        inner.setMinimumHeight(needed)


def _count(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _scroll_page(margins=(40, 32, 40, 32)) -> tuple[QScrollArea, QVBoxLayout]:
    area = FitScrollArea()
    inner = QWidget()
    inner.setObjectName("Page")
    lay = QVBoxLayout(inner)
    lay.setContentsMargins(*margins)
    lay.setSpacing(16)
    area.setWidget(inner)
    return area, lay


def _card(name: str = "Card", margins=(22, 18, 22, 18)) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName(name)
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(*margins)
    lay.setSpacing(8)
    return frame, lay


class MainWindow(QMainWindow):
    scan_completed = Signal(object)
    repair_completed = Signal(object)

    def __init__(self, env: Environment, settings: Settings | None = None) -> None:
        super().__init__()
        self.env = env
        self.settings = (settings or Settings.load(env.settings_path)).validated()
        self.report: ScanReport | None = None
        self._threads: list[tuple[QThread, object]] = []
        self._scan_worker: ScanWorker | None = None
        self._repair_running = False
        self._fix_targets: dict[str, list[str]] = {}
        self.plan = FixPlan()
        self._recheck_before: dict[str, str] | None = None
        self._fix_buttons: list[QPushButton] = []
        self.cards: list[QFrame] = []
        self.update_info: update.UpdateInfo | None = None
        self.outbox = env.settings_path.parent / "outbox" if env.settings_path else None
        self.reports: list[feedback.Report] = []
        self._update_busy = False

        self.setWindowTitle(APP_NAME + (" - demo" if env.demo else ""))
        self.setWindowIcon(logo.icon())
        self.resize(1120, 760)
        self.setMinimumSize(820, 580)

        root = QWidget()
        root_lay = QHBoxLayout(root)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)
        self.sidebar = self._build_sidebar()
        root_lay.addWidget(self.sidebar)

        right = QWidget()
        right.setObjectName("Content")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        if buildinfo.IS_DEV:
            rl.addWidget(self._build_dev_strip())
        self.busy = self._build_busy_banner()
        rl.addWidget(self.busy)
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_welcome())
        self.stack.addWidget(self._build_home())
        self.stack.addWidget(self._build_fix())
        self.stack.addWidget(self._build_help())
        self.stack.addWidget(self._build_settings())
        self.stack.addWidget(self._build_details())
        self.stack.addWidget(self._build_feedback())
        self.stack.addWidget(self._build_reports())
        self.stack.addWidget(self._build_developer())
        rl.addWidget(self.stack, 1)
        root_lay.addWidget(right, 1)
        self.setCentralWidget(root)
        self._toast: Toast | None = None
        QShortcut(QKeySequence("F5"), self, activated=self.start_scan)
        if self.settings.geometry:
            with contextlib.suppress(Exception):
                self.restoreGeometry(QByteArray.fromBase64(self.settings.geometry.encode()))

        self._sync_settings_widgets()
        self._apply_details_visibility()
        self._render_fix_tools()
        self._refresh_history()
        self._set_help_enabled(False)
        if self.settings.welcomed:
            self.go(P_HOME)
        else:
            self.go(P_WELCOME)
        if self.settings.auto_update and update.can_self_update():
            QTimer.singleShot(4000, self._auto_check_updates)
            # Keep looking while CrashLens stays open: the Dev edition every 15 minutes
            # (it installs new builds by itself), the public one every 6 hours.
            self._update_timer = QTimer(self)
            self._update_timer.timeout.connect(self._auto_check_updates)
            self._update_timer.start((15 if buildinfo.IS_DEV else 360) * 60 * 1000)
        if self.outbox and feedback.pending(self.outbox) and feedback.is_configured():
            QTimer.singleShot(6000, self._send_outbox)

    # ================================================================== layout

    def _build_sidebar(self) -> QFrame:
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(230)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(0, 22, 0, 16)
        lay.setSpacing(4)
        brand = QHBoxLayout()
        brand.setContentsMargins(22, 0, 16, 14)
        icon = QLabel()
        icon.setPixmap(logo.pixmap(36))
        brand.addWidget(icon)
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(label(APP_NAME, "Brand", wrap=False))
        names.addWidget(
            label("Test edition" if buildinfo.IS_DEV else "PC doctor", "Tagline", wrap=False)
        )
        brand.addLayout(names)
        brand.addStretch(1)
        lay.addLayout(brand)
        self.nav = QListWidget()
        self.nav.setObjectName("Nav")
        self.nav.setCursor(Qt.CursorShape.PointingHandCursor)
        self.nav.setIconSize(QSize(20, 20))
        for text, _ in NAV:
            self.nav.addItem(QListWidgetItem(text))
        self._paint_nav_icons()
        self.nav.currentRowChanged.connect(self._on_nav)
        lay.addWidget(self.nav, 1)
        if buildinfo.IS_DEV:
            badge = QLabel("DEV - test version")
            badge.setObjectName("DevBadge")
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setStyleSheet(
                "QLabel#DevBadge { background: #f59e0b; color: #1f2937; font-weight: 700;"
                " border-radius: 8px; padding: 4px 8px; margin: 0 18px 6px 18px; }"
            )
            lay.addWidget(badge)
        lay.addWidget(label(f"    Version {VERSION_TEXT}", "Small", wrap=False))
        credit = label("    built by plytasuja", "Small", wrap=False)
        lay.addWidget(credit)
        return side

    def _paint_nav_icons(self) -> None:
        for row, name in enumerate(NAV_ICONS):
            item = self.nav.item(row)
            if item is not None:
                item.setIcon(icons.icon(name, theme.color("muted"), theme.color("accent")))

    def _build_busy_banner(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("Banner")
        lay = QHBoxLayout(frame)
        lay.setContentsMargins(20, 12, 20, 12)
        self.busy_text = label("")
        lay.addWidget(self.busy_text, 1)
        bar = QProgressBar()
        bar.setRange(0, 0)
        bar.setFixedWidth(160)
        bar.setTextVisible(False)
        lay.addWidget(bar)
        frame.setVisible(False)
        frame.setContentsMargins(16, 12, 16, 0)
        return frame

    # ------------------------------------------------------------------ welcome

    def _build_welcome(self) -> QWidget:
        area, outer = _scroll_page((40, 40, 40, 40))
        column = QWidget()
        column.setMaximumWidth(820)
        lay = QVBoxLayout(column)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        outer.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(column, 10)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(2)

        icon = QLabel()
        icon.setPixmap(logo.pixmap(96))
        icon.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(icon)
        title = label("Welcome to CrashLens", "H1")
        title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(title)
        sub = label(
            "Finds out why your PC crashes, freezes or slows down - and fixes it.",
            "Muted",
        )
        sub.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(sub)

        steps = QHBoxLayout()
        steps.setSpacing(14)
        for num, head, text in (
            ("1", "Scan", "Reads Windows' own records and system status. Changes nothing."),
            ("2", "Understand", "Every problem in plain words, most important first."),
            ("3", "Fix", "Real fixes, one click each. Each one asks you first."),
        ):
            card, cl = _card()
            n = label(num, "H1")
            n.setStyleSheet(f"color:{theme.color('accent')}")
            cl.addWidget(n)
            cl.addWidget(label(head, "H3"))
            cl.addWidget(label(text, "Muted"))
            cl.addStretch(1)
            steps.addWidget(card, 1)
        lay.addLayout(steps)

        lay.addSpacing(6)
        look = label("Appearance", "H3")
        look.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(look)
        self.welcome_theme = self._choice_row(
            [("Light", "light"), ("Dark", "dark"), ("Same as Windows", "system")],
            self._set_theme,
            centered=True,
        )
        lay.addWidget(self.welcome_theme[0])
        lay.addSpacing(8)
        go = button("Get started", "Big")
        go.clicked.connect(self._finish_welcome)
        self.welcome_button = go
        lay.addWidget(go, 0, Qt.AlignmentFlag.AlignHCenter)
        return area

    def _finish_welcome(self) -> None:
        self.settings.welcomed = True
        self.settings.save(self.env.settings_path)
        self.go(P_HOME)

    # ------------------------------------------------------------------ home

    def _build_home(self) -> QWidget:
        area, lay = _scroll_page()
        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(4)
        self.hello = label("PC health", "H1")
        self.hello_sub = label("Not scanned yet.", "Muted")
        titles.addWidget(self.hello)
        titles.addWidget(self.hello_sub)
        head.addLayout(titles, 1)
        self.cancel_btn = button("Stop")
        self.cancel_btn.clicked.connect(self.cancel_scan)
        self.cancel_btn.setVisible(False)
        head.addWidget(self.cancel_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self.scan_btn = button("Scan now", "Big")
        self.scan_btn.clicked.connect(self.start_scan)
        head.addWidget(self.scan_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(head)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        lay.addWidget(self.progress)
        self.progress_text = label("", "Muted")
        self.progress_text.setVisible(False)
        lay.addWidget(self.progress_text)

        s = self.env.system
        if self.env.demo:
            lay.addWidget(
                self._banner(
                    "<b>Demo mode</b> - this is a sample PC with made-up problems. Nothing on "
                    "this computer is read or changed."
                )
            )
        elif not s.is_windows:
            lay.addWidget(
                self._banner(
                    "<b>This computer isn't running Windows</b>, so it can't be scanned. "
                    "Start CrashLens with --demo to see a sample PC."
                )
            )
        elif not s.is_admin:
            banner = self._banner(
                "Some details (crash dump files, disk wear) are only visible with "
                "administrator rights."
            )
            btn = button("Restart as administrator")
            btn.clicked.connect(self._restart_as_admin)
            banner.layout().addWidget(btn)
            lay.addWidget(banner)

        self.fixed_banner = self._banner("")
        self.fixed_banner.setVisible(False)
        lay.addWidget(self.fixed_banner)

        self.trial_banner = self._banner("")
        self.trial_text = self.trial_banner.layout().itemAt(0).widget()
        trial_buy = button("Buy – 3,99 €", "Primary")
        trial_buy.clicked.connect(self.buy_full_version)
        self.trial_banner.layout().addWidget(trial_buy)
        trial_key = button("Enter key")
        trial_key.clicked.connect(self.change_licence)
        self.trial_banner.layout().addWidget(trial_key)
        lay.addWidget(self.trial_banner)
        self._refresh_trial_banner()

        self.update_banner = self._banner("")
        self.update_text = self.update_banner.layout().itemAt(0).widget()
        self.update_button = button("Update now")
        self.update_button.clicked.connect(lambda: self.install_update())
        self.update_banner.layout().addWidget(self.update_button)
        self.update_later = button("Later")
        self.update_later.clicked.connect(lambda: self.update_banner.setVisible(False))
        self.update_banner.layout().addWidget(self.update_later)
        self.update_banner.setVisible(False)
        lay.addWidget(self.update_banner)

        self.verdict_card, vl = _card("Hero", (26, 22, 26, 22))
        vrow = QHBoxLayout()
        vrow.setSpacing(26)
        self.ring = ScoreRing()
        vrow.addWidget(self.ring, 0, Qt.AlignmentFlag.AlignVCenter)
        vt = QVBoxLayout()
        vt.setSpacing(6)
        vt.addStretch(1)
        self.verdict_title = label("Not scanned yet", "H2")
        self.verdict_sub = label(
            "Press Scan now. Scanning only reads information - it changes nothing on your PC.",
            "Muted",
        )
        self.verdict_meta = label("", "Small")
        vt.addWidget(self.verdict_title)
        vt.addWidget(self.verdict_sub)
        vt.addWidget(self.verdict_meta)
        vt.addStretch(1)
        vrow.addLayout(vt, 1)
        self.fix_all_btn = button("Fix everything", "Big")
        self.fix_all_btn.clicked.connect(self.fix_everything)
        self.fix_all_btn.setVisible(False)
        vrow.addWidget(self.fix_all_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        vl.addLayout(vrow)
        lay.addWidget(self.verdict_card)

        self.tiles_grid = QGridLayout()
        self.tiles_grid.setSpacing(12)
        self.tiles_grid.setContentsMargins(0, 0, 0, 0)
        for i, info in enumerate(placeholder_tiles()):
            self.tiles_grid.addWidget(Tile(info), i // 3, i % 3)
        tiles_box = QWidget()
        tiles_box.setLayout(self.tiles_grid)
        lay.addWidget(tiles_box)

        self.attention_title = label("", "H2")
        self.attention_title.setVisible(False)
        lay.addWidget(self.attention_title)
        self.cards_box = QVBoxLayout()
        self.cards_box.setSpacing(12)
        lay.addLayout(self.cards_box)
        self.extra_box = QVBoxLayout()
        self.extra_box.setSpacing(12)
        lay.addLayout(self.extra_box)
        lay.addStretch(1)
        return area

    def _banner(self, text: str, level: str | None = None) -> QFrame:
        frame = QFrame()
        frame.setObjectName("Banner")
        bl = QHBoxLayout(frame)
        bl.setContentsMargins(18, 12, 18, 12)
        lab = label(text)
        lab.setTextFormat(Qt.TextFormat.RichText)
        bl.addWidget(lab, 1)
        return frame

    def _problem_card(
        self, f: Finding, first: bool, muted: bool = False, fixed: bool = False
    ) -> QFrame:
        card, cl = _card("Card", (24, 16, 22, 16))
        stripe = theme.color("border") if (muted or fixed) else theme.severity_color(f.severity)
        card.setStyleSheet(f"QFrame#Card {{ border-left: 6px solid {stripe}; }}")
        top = QHBoxLayout()
        if fixed:
            badge_text, badge_col = "MARKED AS FIXED", theme.color("ok")
        elif muted:
            badge_text, badge_col = "NOT RECENTLY", theme.color("muted")
        else:
            badge_text, badge_col = friendly.badge(f).upper(), theme.severity_color(f.severity)
        badge = label(badge_text, "Badge", wrap=False)
        badge.setStyleSheet(f"color:{badge_col}")
        top.addWidget(badge)
        if first and not muted and not fixed and f.severity >= Severity.HIGH:
            top.addWidget(label("  \u2022  START HERE", "Badge", wrap=False))
        top.addStretch(1)
        if is_event(f) and f.last_seen:
            top.addWidget(label(f"Last time: {ago(f.last_seen)}", "Small", wrap=False))
        cl.addLayout(top)
        cl.addWidget(label(friendly.headline(f), "H3"))
        if not fixed:
            cl.addWidget(label(friendly.explanation(f), "Muted"))
        row = QHBoxLayout()
        row.setSpacing(10)
        if fixed:
            again = button("Show again", "Link")
            again.clicked.connect(lambda _=False, fid=f.id: self.unmark_fixed(fid))
            row.addWidget(again)
        else:
            if f.repair_ids and not muted:
                rid = f.repair_ids[0]
                fix = button(f"Fix: {friendly.repair_name(rid)}", "Primary")
                fix.clicked.connect(lambda _=False, r=rid, fid=f.id: self.request_repair(r, fid))
                fix.setEnabled(not self._repair_running)
                self._fix_buttons.append(fix)
                row.addWidget(fix)
            more = button("Details")
            more.clicked.connect(lambda _=False, fid=f.id: self.show_finding(fid))
            row.addWidget(more)
            if is_event(f) and f.last_seen:
                done = button("It's fixed", "Link")
                done.setToolTip("Hide this until it happens again")
                done.clicked.connect(lambda _=False, fid=f.id: self.mark_fixed(fid))
                row.addWidget(done)
        row.addStretch(1)
        cl.addLayout(row)
        card.setProperty("finding_id", f.id)
        return card

    def _folded(self, title: str, findings: list[Finding], kind: str):
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(12)
        for f in findings:
            card = self._problem_card(f, False, muted=kind == "old", fixed=kind == "fixed")
            self.cards.append(card)
            hl.addWidget(card)
        holder.setVisible(False)
        count = len(findings)
        toggle = button(f"\u25b8  {title} ({count})", "Link")

        def flip(_=False, t=toggle, h=holder, text=title, n=count) -> None:
            h.setVisible(not h.isVisible())
            arrow = "\u25be" if h.isVisible() else "\u25b8"
            t.setText(f"{arrow}  {text} ({n})")

        toggle.clicked.connect(flip)
        self.extra_box.addWidget(toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.extra_box.addWidget(holder)
        return toggle, holder

    # ------------------------------------------------------------------ fix tools

    def _build_fix(self) -> QWidget:
        area, lay = _scroll_page()
        lay.addWidget(label("Fix tools", "H1"))
        lay.addWidget(
            label(
                "Each tool tells you what it does and asks before it starts. "
                "None of them delete your files.",
                "Muted",
            )
        )
        self.fix_box = QVBoxLayout()
        self.fix_box.setSpacing(10)
        lay.addLayout(self.fix_box)
        self.last_result = self._banner("")
        self.last_result.setVisible(False)
        lay.addWidget(self.last_result)
        lay.addStretch(1)
        return area

    def _render_fix_tools(self) -> None:
        _clear(self.fix_box)
        self._fix_buttons = [b for b in self._fix_buttons if not b.isHidden() and b.parent()]
        suggested = self.report.recommended_repairs() if self.report else list(ALWAYS_SUGGEST)
        others = [rid for rid in REPAIRS if rid not in suggested]
        heading = "Suggested for your computer" if self.report else "Most useful"
        for title, ids in ((heading, suggested), ("More tools", others)):
            if not ids:
                continue
            self.fix_box.addWidget(label(title, "H3"))
            grid = QGridLayout()
            grid.setSpacing(12)
            for i, rid in enumerate(ids):
                card, cl = _card("Card", (20, 16, 20, 16))
                cl.addWidget(label(friendly.repair_name(rid), "H3"))
                desc = label(friendly.repair_text(rid), "Muted")
                cl.addWidget(desc, 1)
                btn = button("Start", "Primary" if title != "More tools" else None)
                btn.clicked.connect(lambda _=False, r=rid: self.request_repair(r))
                btn.setEnabled(not self._repair_running)
                self._fix_buttons.append(btn)
                cl.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)
                grid.addWidget(card, i // 2, i % 2)
            box = QWidget()
            box.setLayout(grid)
            self.fix_box.addWidget(box)

    # ------------------------------------------------------------------ get help

    def _build_help(self) -> QWidget:
        area, lay = _scroll_page()
        lay.addWidget(label("Get help from someone", "H1"))
        lay.addWidget(
            label(
                "Save a report about your computer and send it to a friend, a family member, "
                "a repair shop or a help forum. It shows them exactly what CrashLens found.",
                "Muted",
            )
        )
        self.help_needs_scan = self._banner(
            "First, check your computer on the <b>Home</b> page. Then come back here."
        )
        go_home = button("Go to Home")
        go_home.clicked.connect(lambda: self.go(P_HOME))
        self.help_needs_scan.layout().addWidget(go_home)
        lay.addWidget(self.help_needs_scan)

        card, cl = _card("Card", (26, 22, 26, 22))
        cl.addWidget(label("Save a report", "H2"))
        cl.addWidget(
            label(
                "Creates a file you can attach to an e-mail or a message. Anyone can open it "
                "in a web browser.",
                "Muted",
            )
        )
        self.redact = QCheckBox("Hide my name and my computer's name (recommended)")
        self.redact.setChecked(True)
        cl.addWidget(self.redact)
        fmt_row = QHBoxLayout()
        self.fmt_label = label("File type:", wrap=False)
        fmt_row.addWidget(self.fmt_label)
        self.fmt = QComboBox()
        for text, fmt in (
            ("Web page (.html) - best for most people", "html"),
            ("Text for forums (.md)", "md"),
            ("Data for tools (.json)", "json"),
        ):
            self.fmt.addItem(text, fmt)
        fmt_row.addWidget(self.fmt)
        fmt_row.addStretch(1)
        self.fmt_row = QWidget()
        self.fmt_row.setLayout(fmt_row)
        cl.addWidget(self.fmt_row)
        row = QHBoxLayout()
        self.save_btn = button("Save the report", "Primary")
        self.save_btn.clicked.connect(lambda: self.save_report())
        row.addWidget(self.save_btn)
        self.copy_btn = button("Copy as text")
        self.copy_btn.clicked.connect(self.copy_summary)
        row.addWidget(self.copy_btn)
        row.addStretch(1)
        cl.addLayout(row)
        self.report_status = label("", "Muted")
        cl.addWidget(self.report_status)
        lay.addWidget(card)
        lay.addStretch(1)
        return area

    # ------------------------------------------------------------------ feedback

    def _build_feedback(self) -> QWidget:
        area, lay = _scroll_page()
        lay.addWidget(self._back_to_settings())
        lay.addWidget(label("Feedback", "H1"))
        lay.addWidget(
            label(
                "Something not working, or something you like? Tell us - every message is "
                "read and helps make CrashLens better.",
                "Muted",
            )
        )
        if not feedback.is_configured():
            lay.addWidget(
                self._banner(
                    "Sending isn't switched on in this version yet. Your message will be kept "
                    "and sent automatically once it is."
                )
            )
        card, cl = _card("Card", (26, 22, 26, 22))
        self.fb_kind = self._choice_row(
            [("Report a problem", "problem"), ("Leave a review", "review")], self._set_fb_kind
        )
        cl.addWidget(self.fb_kind[0])

        self.fb_stars_box = QWidget()
        stars = QHBoxLayout(self.fb_stars_box)
        stars.setContentsMargins(0, 6, 0, 0)
        stars.setSpacing(2)
        stars.addWidget(label("How many stars?", "Muted", wrap=False))
        self.fb_stars: list[QPushButton] = []
        for i in range(1, 6):
            b = button("\u2605", "Star")
            b.setCheckable(True)
            b.setToolTip(f"{i} star" + ("s" if i > 1 else ""))
            b.clicked.connect(lambda _=False, n=i: self._set_fb_rating(n))
            stars.addWidget(b)
            self.fb_stars.append(b)
        stars.addStretch(1)
        cl.addWidget(self.fb_stars_box)

        self.fb_prompt = label("", "H2")
        cl.addWidget(self.fb_prompt)
        self.fb_message = QPlainTextEdit()
        self.fb_message.setMinimumHeight(140)
        cl.addWidget(self.fb_message)
        self.fb_email = QLineEdit()
        self.fb_email.setPlaceholderText("Your email - only if you'd like an answer (optional)")
        cl.addWidget(self.fb_email)
        self.fb_details = QCheckBox(
            "Add technical details about this PC (your name and computer name are removed)"
        )
        self.fb_details.setChecked(True)
        cl.addWidget(self.fb_details)
        row = QHBoxLayout()
        self.fb_send = button("Send", "Primary")
        self.fb_send.clicked.connect(self.send_feedback)
        row.addWidget(self.fb_send)
        self.fb_status = label("", "Muted")
        row.addWidget(self.fb_status, 1)
        cl.addLayout(row)
        lay.addWidget(card)
        lay.addStretch(1)
        self._fb_rating = 0
        self._set_fb_kind("problem")
        return area

    def _back_to_settings(self) -> QPushButton:
        back = button("\u2190 Back to Settings", "Link")
        back.clicked.connect(lambda: self.go(P_SETTINGS))
        return back

    def open_feedback(self, kind: str = "problem") -> None:
        self._set_fb_kind(kind)
        self.go(P_FEEDBACK)

    def open_reports(self) -> None:
        self.go(P_REPORTS)
        if self.settings.reports_url and not self.reports:
            self.load_reports()

    def _set_fb_kind(self, kind: str) -> None:
        self._fb_kind_value = kind
        self.fb_kind[2][kind].setChecked(True)
        review = kind == "review"
        self.fb_stars_box.setVisible(review)
        self.fb_details.setVisible(not review)
        self.fb_prompt.setText("What would you like to say?" if review else "What went wrong?")
        self.fb_message.setPlaceholderText(
            "What do you like? What could be better? (optional)"
            if review
            else "For example: 'The scan stops at 40%' or 'Fix everything didn't fix my sound'."
        )

    def _set_fb_rating(self, n: int) -> None:
        self._fb_rating = n
        for i, b in enumerate(self.fb_stars, start=1):
            b.setChecked(i <= n)

    def _feedback_details(self) -> str:
        from crashlens.report.redact import Redactor

        redactor = Redactor(self.env.system)
        lines = [feedback._version_line()]
        if self.report is not None:
            lines.append(render(self.report, "md", redact=True))
        return redactor.text("\n\n".join(lines))

    def send_feedback(self) -> None:
        from crashlens.report.redact import Redactor

        kind = self._fb_kind_value
        fb = feedback.Feedback(
            kind=kind,
            message=Redactor(self.env.system).text(self.fb_message.toPlainText()),
            rating=self._fb_rating if kind == "review" else 0,
            email=self.fb_email.text(),
            details=self._feedback_details()
            if kind == "problem" and self.fb_details.isChecked()
            else "",
        )
        try:
            fb = fb.validated()
        except feedback.FeedbackError as exc:
            self.fb_status.setText(str(exc))
            return
        if self.outbox is None:
            self.fb_status.setText("This copy can't send reports.")
            return
        self.fb_send.setEnabled(False)
        self.fb_status.setText("Sending...")
        worker = FeedbackWorker(fb, self.outbox)
        worker.finished.connect(self._on_feedback_sent)
        worker.failed.connect(self._on_feedback_failed)
        self._start(worker)

    @Slot(str)
    def _on_feedback_sent(self, status: str) -> None:
        self.fb_send.setEnabled(True)
        self.fb_message.clear()
        self._set_fb_rating(0)
        if status == "sent":
            self.fb_status.setText("Sent - thank you!")
            self.notify("<b>Thank you!</b> Your message was sent.")
        else:
            self.fb_status.setText(
                "Saved. It will be sent automatically when CrashLens can reach the internet."
            )
            self.notify("Saved - it will be sent automatically later.", "warn")

    @Slot(str)
    def _on_feedback_failed(self, message: str) -> None:
        self.fb_send.setEnabled(True)
        self.fb_status.setText(message)

    def _send_outbox(self) -> None:
        worker = OutboxWorker(self.outbox)
        worker.finished.connect(self._on_outbox_sent)
        worker.failed.connect(self._on_outbox_failed)
        self._start(worker)

    @Slot(int)
    def _on_outbox_sent(self, sent: int) -> None:
        if sent:
            self.notify(f"{sent} saved message{'s' if sent > 1 else ''} sent - thank you!")

    @Slot(str)
    def _on_outbox_failed(self, _message: str) -> None:
        pass  # tried again next start

    # ------------------------------------------------------------------ reports (Dev)

    def _build_reports(self) -> QWidget:
        area, lay = _scroll_page()
        lay.addWidget(self._back_to_settings())
        lay.addWidget(label("Reports from people", "H1"))
        lay.addWidget(
            label(
                "Problem reports and reviews sent from CrashLens. Only the Dev edition shows "
                "this page.",
                "Muted",
            )
        )
        row = QHBoxLayout()
        sheet = button("Open all reports (Google Sheets)", "Primary")
        sheet.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(feedback_config.SHEET_URL)))
        sheet.setVisible(bool(feedback_config.SHEET_URL))
        row.addWidget(sheet)
        self.reports_refresh = button("Refresh")
        self.reports_refresh.clicked.connect(self.load_reports)
        row.addWidget(self.reports_refresh)
        self.reports_filter = QComboBox()
        for text, value in (("Everything", ""), ("Problems", "problem"), ("Reviews", "review")):
            self.reports_filter.addItem(text, value)
        self.reports_filter.currentIndexChanged.connect(lambda _i: self._render_reports())
        row.addWidget(self.reports_filter)
        row.addStretch(1)
        lay.addLayout(row)
        self.reports_status = label("", "Muted")
        lay.addWidget(self.reports_status)
        self.reports_box = QVBoxLayout()
        self.reports_box.setSpacing(12)
        lay.addLayout(self.reports_box)

        card, cl = _card("Card", (26, 22, 26, 22))
        cl.addWidget(label("Show reports here (optional)", "H2"))
        cl.addWidget(
            label(
                "The private link to your answers sheet (CSV). It is kept only on this PC "
                "and never put inside the app people download.",
                "Small",
            )
        )
        link_row = QHBoxLayout()
        self.reports_url = QLineEdit()
        self.reports_url.setPlaceholderText("https://docs.google.com/spreadsheets/...output=csv")
        link_row.addWidget(self.reports_url, 1)
        save = button("Save")
        save.clicked.connect(self._save_reports_url)
        link_row.addWidget(save)
        cl.addLayout(link_row)
        lay.addWidget(card)
        lay.addStretch(1)
        self.reports_url.setText(self.settings.reports_url)
        return area

    def _save_reports_url(self) -> None:
        self.settings.reports_url = self.reports_url.text().strip()
        self.settings = self.settings.validated()
        self.settings.save(self.env.settings_path)
        self.reports_url.setText(self.settings.reports_url)
        if self.settings.reports_url:
            self.load_reports()
        else:
            self.reports_status.setText("That doesn't look like a Google Sheets link.")

    def load_reports(self) -> None:
        if not self.settings.reports_url:
            self.reports_status.setText("Paste the reports link below first.")
            return
        self.reports_refresh.setEnabled(False)
        self.reports_status.setText("Loading reports...")
        worker = ReportsWorker(self.settings.reports_url)
        worker.finished.connect(self._on_reports_loaded)
        worker.failed.connect(self._on_reports_failed)
        self._start(worker)

    @Slot(object)
    def _on_reports_loaded(self, reports) -> None:
        self.reports_refresh.setEnabled(True)
        self.reports = list(reports)
        self._render_reports()

    @Slot(str)
    def _on_reports_failed(self, message: str) -> None:
        self.reports_refresh.setEnabled(True)
        self.reports_status.setText(f"Couldn't load the reports: {message}")

    def _render_reports(self) -> None:
        while self.reports_box.count():
            item = self.reports_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        want = self.reports_filter.currentData()
        shown = [r for r in self.reports if not want or r.kind.lower() == want]
        problems = sum(1 for r in self.reports if r.kind.lower() == "problem")
        reviews = len(self.reports) - problems
        self.reports_status.setText(
            f"{_count(len(self.reports), 'message')} ({_count(problems, 'problem')}, "
            f"{_count(reviews, 'review')})."
            if self.reports
            else "No messages yet."
        )
        for r in shown[:200]:
            self.reports_box.addWidget(self._report_card(r))

    def _report_card(self, r: feedback.Report) -> QFrame:
        problem = r.kind.lower() == "problem"
        card, cl = _card("Card", (22, 16, 22, 16))
        col = theme.color("warn") if problem else theme.color("ok")
        card.setStyleSheet(f"QFrame#Card {{ border-left: 6px solid {col}; }}")
        top = QHBoxLayout()
        badge = "PROBLEM" if problem else "REVIEW"
        if not problem and r.rating.isdigit():
            badge += "  " + "\u2605" * int(r.rating) + "\u2606" * (5 - int(r.rating))
        b = label(badge, "Small", wrap=False)
        b.setStyleSheet(f"color: {col}; font-weight: 700;")
        top.addWidget(b)
        top.addStretch(1)
        top.addWidget(label(r.when, "Small", wrap=False))
        cl.addLayout(top)
        cl.addWidget(label(r.message or "(no message)"))
        meta = " | ".join(x for x in (r.email and f"Reply to: {r.email}", r.version) if x)
        if meta:
            small = label(meta, "Small")
            small.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            cl.addWidget(small)
        if r.details:
            text = QPlainTextEdit(r.details)
            text.setReadOnly(True)
            text.setMinimumHeight(160)
            cl.addWidget(Expander("Technical details", text))
        return card

    # ------------------------------------------------------------------ developer (Dev)

    def _build_dev_strip(self) -> QWidget:
        strip = QLabel(
            f"DEV TEST VERSION  \u00b7  build {buildinfo.BUILD or '-'}  \u00b7  "
            "updates itself  \u00b7  people get changes only after you publish them"
        )
        strip.setObjectName("DevStrip")
        strip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        strip.setStyleSheet(
            "QLabel#DevStrip { background: #f59e0b; color: #1f2937; font-weight: 700;"
            " padding: 5px 12px; letter-spacing: 1px; }"
        )
        return strip

    def _build_developer(self) -> QWidget:
        area, lay = _scroll_page()
        lay.addWidget(label("Developer", "H1"))
        lay.addWidget(
            label(
                "Only the Dev edition has this page. Test new changes here first; when "
                "they work, publish them to everyone.",
                "Muted",
            )
        )
        card, cl = _card("Card", (26, 22, 26, 22))
        cl.addWidget(label(f"This build: {html.escape(VERSION_TEXT)}", "H2"))
        notes = buildinfo.NOTES.strip() or "No description."
        cl.addWidget(label(f"<b>What changed:</b> {html.escape(notes)}"))
        if buildinfo.COMMIT:
            commit = label(f"Code version {html.escape(buildinfo.COMMIT[:7])}", "Small")
            commit.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            cl.addWidget(commit)
        lay.addWidget(card)

        card, cl = _card("Card", (26, 22, 26, 22))
        cl.addWidget(label("Updates", "H2"))
        cl.addWidget(
            label(
                "This copy installs every new build by itself (it checks every 15 minutes "
                "while open, and when it starts). Turn off <i>Look for new versions</i> in "
                "Settings to stop that.",
                "Muted",
            )
        )
        row = QHBoxLayout()
        now = button("Update now", "Primary")
        now.clicked.connect(lambda: self.check_for_updates(manual=True))
        row.addWidget(now)
        publish = button("Publish this version to everyone")
        publish.clicked.connect(self.publish_to_everyone)
        row.addWidget(publish)
        row.addStretch(1)
        cl.addLayout(row)
        cl.addWidget(
            label(
                "<b>Publish</b> gives this build to everyone: their CrashLens shows the "
                "update a few minutes later.",
                "Small",
            )
        )
        lay.addWidget(card)

        card, cl = _card("Card", (26, 22, 26, 22))
        cl.addWidget(label("Give CrashLens for free", "H2"))
        cl.addWidget(
            label(
                "Creates a free full licence. Send the key to anyone - they paste it into "
                "their trial and it becomes the full version.",
                "Muted",
            )
        )
        self.gift_email = QLineEdit()
        self.gift_email.setPlaceholderText("Their email (optional - the key is emailed to them)")
        cl.addWidget(self.gift_email)
        self.gift_note = QLineEdit()
        self.gift_note.setPlaceholderText("Note for yourself, e.g. their name (optional)")
        cl.addWidget(self.gift_note)
        row = QHBoxLayout()
        gift = button("Create free licence", "Primary")
        gift.clicked.connect(self.give_free_licence)
        row.addWidget(gift)
        self.gift_copy = button("Copy key")
        self.gift_copy.setVisible(False)
        self.gift_copy.clicked.connect(
            lambda: QApplication.clipboard().setText(self.gift_key.text())
        )
        row.addWidget(self.gift_copy)
        row.addStretch(1)
        cl.addLayout(row)
        self.gift_key = label("", "H2")
        self.gift_key.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.gift_key.setVisible(False)
        cl.addWidget(self.gift_key)
        self.gift_status = label("", "Small")
        cl.addWidget(self.gift_status)
        dash = button("Sales, licences and free keys (also on your phone)", "Link")
        dash.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(licence_urls()[1])))
        cl.addWidget(dash)
        lay.addWidget(card)

        card, cl = _card("Card", (26, 22, 26, 22))
        cl.addWidget(label("Reports from people", "H2"))
        row = QHBoxLayout()
        inbox = button("See reports from people", "Primary")
        inbox.clicked.connect(self.open_reports)
        row.addWidget(inbox)
        test = button("Send a test report")
        test.clicked.connect(lambda: self.open_feedback("problem"))
        row.addWidget(test)
        row.addStretch(1)
        cl.addLayout(row)
        lay.addWidget(card)

        card, cl = _card("Card", (26, 22, 26, 22))
        cl.addWidget(label("Tools", "H2"))
        row = QHBoxLayout()
        data = button("Open the data folder")
        data.clicked.connect(self._open_data_folder)
        row.addWidget(data)
        expert = button("Expert details on/off")
        expert.clicked.connect(
            lambda: self.details_box.setChecked(not self.details_box.isChecked())
        )
        row.addWidget(expert)
        rescan = button("Check this PC again")
        rescan.clicked.connect(self.start_scan)
        row.addWidget(rescan)
        row.addStretch(1)
        cl.addLayout(row)
        where = update.current_exe()
        cl.addWidget(
            label("Running from: " + html.escape(str(where) if where else "source code"), "Small")
        )
        lay.addWidget(card)
        lay.addStretch(1)
        return area

    def _owner_call(self, action: str, **fields) -> dict:
        from crashlens import license

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            return license.admin(self.settings.license_key, action, **fields)
        finally:
            QApplication.restoreOverrideCursor()

    def give_free_licence(self) -> None:
        ans = self._owner_call(
            "grant", email=self.gift_email.text().strip(), note=self.gift_note.text().strip()
        )
        if not ans.get("ok"):
            self.gift_status.setText(html.escape(str(ans.get("message", "Didn't work."))))
            return
        self.gift_key.setText(str(ans.get("key", "")))
        self.gift_key.setVisible(True)
        self.gift_copy.setVisible(True)
        self.gift_status.setText(
            "Emailed to them too." if ans.get("emailed") else "Copy the key and send it to them."
        )
        self.gift_email.clear()
        self.gift_note.clear()

    def publish_to_everyone(self) -> None:
        notes, ok = QInputDialog.getText(
            self,
            "Publish to everyone",
            f"Give build {buildinfo.BUILD or '-'} to everyone.\n\nWhat's new (people see this):",
            text=buildinfo.NOTES or "Improvements and fixes.",
        )
        if not ok:
            return
        ans = self._owner_call("publish", notes=notes.strip() or "Improvements and fixes.")
        if ans.get("ok"):
            self.notify(html.escape(str(ans.get("message", "Publishing started."))))
        else:
            self.notify(html.escape(str(ans.get("message", "Didn't work."))), "warn")
            QDesktopServices.openUrl(QUrl(PUBLISH_URL))  # do it on GitHub instead

    def _toggle_expert(self) -> None:
        self.details_box.setChecked(not self.details_box.isChecked())

    def _open_data_folder(self) -> None:
        folder = self.env.settings_path.parent if self.env.settings_path else None
        if folder:
            folder.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # ------------------------------------------------------------------ settings

    def _choice_row(self, options, on_pick, centered=False) -> tuple[QWidget, QButtonGroup, dict]:
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        if centered:
            row.addStretch(1)
        group = QButtonGroup(box)
        group.setExclusive(True)
        buttons = {}
        for text, value in options:
            b = button(text, "Choice")
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, v=value: on_pick(v))
            group.addButton(b)
            buttons[value] = b
            row.addWidget(b)
        row.addStretch(1)
        return box, group, buttons

    def _build_settings(self) -> QWidget:
        area, lay = _scroll_page()
        lay.addWidget(label("Settings", "H1"))
        lay.addWidget(label("Changes are saved straight away.", "Muted"))

        card, cl = _card("Card", (26, 22, 26, 22))
        cl.addWidget(label("Look", "H2"))
        cl.addWidget(label("Light, dark, or match your Windows setting.", "Muted"))
        self.theme_choice = self._choice_row(
            [("Light", "light"), ("Dark", "dark"), ("Same as Windows", "system")],
            self._set_theme,
        )
        cl.addWidget(self.theme_choice[0])
        lay.addWidget(card)

        card, cl = _card("Card", (26, 22, 26, 22))
        cl.addWidget(label("Text size", "H2"))
        cl.addWidget(label("Make everything bigger and easier to read.", "Muted"))
        self.size_choice = self._choice_row(
            [("Normal", "normal"), ("Large", "large"), ("Extra large", "xlarge")],
            self._set_text_size,
        )
        cl.addWidget(self.size_choice[0])
        lay.addWidget(card)

        card, cl = _card("Card", (26, 22, 26, 22))
        cl.addWidget(label("How far back to look", "H2"))
        cl.addWidget(label("CrashLens looks for problems that happened in this time.", "Muted"))
        self.lookback = QComboBox()
        for days in LOOKBACK_CHOICES:
            self.lookback.addItem("The last year" if days == 365 else f"The last {days} days", days)
        self.lookback.currentIndexChanged.connect(self._set_lookback)
        cl.addWidget(self.lookback, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(card)

        card, cl = _card("Card", (26, 22, 26, 22))
        cl.addWidget(label("Feedback", "H2"))
        cl.addWidget(
            label("Found a problem, or want to say what you think? We read every message.", "Muted")
        )
        fb_row = QHBoxLayout()
        report = button("Report a problem")
        report.clicked.connect(lambda: self.open_feedback("problem"))
        fb_row.addWidget(report)
        review = button("Leave a review")
        review.clicked.connect(lambda: self.open_feedback("review"))
        fb_row.addWidget(review)
        if buildinfo.IS_DEV:
            inbox = button("See reports from people", "Primary")
            inbox.clicked.connect(self.open_reports)
            fb_row.addWidget(inbox)
        fb_row.addStretch(1)
        cl.addLayout(fb_row)
        lay.addWidget(card)

        card, cl = _card("Card", (26, 22, 26, 22))
        cl.addWidget(label("For experts", "H2"))
        self.details_box = QCheckBox("Show technical details and the Details page")
        self.details_box.toggled.connect(self._set_details)
        cl.addWidget(self.details_box)
        lay.addWidget(card)

        card, cl = _card("Card", (26, 22, 26, 22))
        about = QHBoxLayout()
        about.setSpacing(16)
        mark = QLabel()
        mark.setPixmap(logo.pixmap(56))
        about.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        info = QVBoxLayout()
        info.setSpacing(2)
        info.addWidget(label(f"{APP_NAME} {VERSION_TEXT}", "H2"))
        info.addWidget(
            label(
                "Finds out why your PC crashes, freezes or slows down - and "
                "fixes it. Every fix asks you first.",
                "Muted",
            )
        )
        if buildinfo.IS_DEV:
            info.addWidget(
                label(
                    "This is the <b>Dev</b> edition: it gets every new change first so you can "
                    "test it. Everyone else gets a change only after it is published.",
                    "Small",
                )
            )
        links = QHBoxLayout()
        self.check_update_button = button("Check for updates")
        self.check_update_button.clicked.connect(lambda: self.check_for_updates(manual=True))
        links.addWidget(self.check_update_button)
        page = button("Open the download page", "Link")
        page.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(RELEASES_URL)))
        links.addWidget(page)
        links.addStretch(1)
        info.addLayout(links)
        self.update_status = label("", "Small")
        self.update_status.setVisible(False)
        info.addWidget(self.update_status)
        lic = QHBoxLayout()
        self.licence_label = label(self._licence_text(), "Small")
        lic.addWidget(self.licence_label)
        change = button("Change licence key", "Link")
        change.clicked.connect(self.change_licence)
        lic.addWidget(change)
        lic.addStretch(1)
        info.addLayout(lic)
        self.auto_update_box = QCheckBox("Look for new versions when CrashLens starts")
        self.auto_update_box.toggled.connect(self._set_auto_update)
        info.addWidget(self.auto_update_box)
        about.addLayout(info, 1)
        cl.addLayout(about)
        lay.addWidget(card)
        lay.addStretch(1)
        return area

    # ------------------------------------------------------------------ details (experts)

    def _build_details(self) -> QWidget:
        page = QWidget()
        page.setObjectName("Page")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(40, 32, 40, 32)
        lay.setSpacing(12)
        lay.addWidget(label("Details", "H1"))
        lay.addWidget(label("Everything CrashLens found, in technical detail.", "Muted"))
        tabs = QTabWidget()
        split = QSplitter(Qt.Orientation.Horizontal)
        self.problem_list = QListWidget()
        self.problem_list.setWordWrap(True)
        self.problem_list.currentItemChanged.connect(self._show_problem_detail)
        split.addWidget(self.problem_list)
        self.problem_view = QTextBrowser()
        split.addWidget(self.problem_view)
        split.setSizes([340, 520])
        tabs.addTab(split, "All findings")
        self.check_table = self._table(["Check", "Status", "Result", "Time"])
        tabs.addTab(self.check_table, "Checks")
        self.history = self._table(["Time (UTC)", "Event", "Fix", "Result"])
        tabs.addTab(self.history, "Fix history")
        lay.addWidget(tabs, 1)
        return page

    def _table(self, headers: list[str]) -> QTableWidget:
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setWordWrap(True)
        hh = t.horizontalHeader()
        for i in range(len(headers)):
            hh.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        return t

    # ================================================================== navigation

    def go(self, page: int) -> None:
        self.stack.setCurrentIndex(page)
        self.sidebar.setVisible(page != P_WELCOME)
        page = SUB_PAGES.get(page, page)
        for row, (_, p) in enumerate(NAV):
            if p == page and self.nav.currentRow() != row:
                self.nav.blockSignals(True)
                self.nav.setCurrentRow(row)
                self.nav.blockSignals(False)

    def _on_nav(self, row: int) -> None:
        if 0 <= row < len(NAV):
            self.stack.setCurrentIndex(NAV[row][1])

    # ================================================================== settings

    def _sync_settings_widgets(self) -> None:
        for box in (self.theme_choice, self.welcome_theme):
            box[2][self.settings.theme].setChecked(True)
        self.size_choice[2][self.settings.text_size].setChecked(True)
        self.lookback.blockSignals(True)
        self.lookback.setCurrentIndex(LOOKBACK_CHOICES.index(self.settings.lookback_days))
        self.lookback.blockSignals(False)
        self.details_box.blockSignals(True)
        self.details_box.setChecked(self.settings.show_details)
        self.details_box.blockSignals(False)
        self.auto_update_box.blockSignals(True)
        self.auto_update_box.setChecked(self.settings.auto_update)
        self.auto_update_box.blockSignals(False)

    def _changed(self) -> None:
        self.settings.save(self.env.settings_path)
        self.apply_look()
        self._sync_settings_widgets()

    def _set_theme(self, value: str) -> None:
        self.settings.theme = value
        self._changed()

    def _set_text_size(self, value: str) -> None:
        self.settings.text_size = value
        self._changed()

    def _set_lookback(self, index: int) -> None:
        self.settings.lookback_days = LOOKBACK_CHOICES[index]
        self.settings.save(self.env.settings_path)

    def _set_details(self, on: bool) -> None:
        self.settings.show_details = on
        self.settings.save(self.env.settings_path)
        self._apply_details_visibility()

    def _apply_details_visibility(self) -> None:
        show = self.settings.show_details
        rows = {page: row for row, (_, page) in enumerate(NAV)}
        self.nav.item(rows[P_DETAILS]).setHidden(not show)
        self.nav.item(rows[P_DEV]).setHidden(not buildinfo.IS_DEV)
        self.fmt_row.setVisible(show)
        if not show and self.stack.currentIndex() == P_DETAILS:
            self.go(P_SETTINGS)

    def apply_look(self) -> None:
        """Re-apply theme and text size, and redraw the parts that use theme colours."""
        app = QApplication.instance()
        if app is not None:
            theme.apply(app, self.settings)
        self._paint_nav_icons()
        if self.report:
            self._render_results()
        else:
            _clear(self.tiles_grid)
            for i, info in enumerate(placeholder_tiles()):
                self.tiles_grid.addWidget(Tile(info), i // 3, i % 3)
            self.ring.update()
        self._render_fix_tools()

    # ================================================================== scanning

    def start_scan(self) -> None:
        if self._scan_worker is not None:
            return
        worker = ScanWorker(self.env, self.settings.lookback_days)
        worker.progress.connect(self._on_progress)
        worker.finished.connect(self._on_scan_finished)
        worker.failed.connect(self._on_scan_failed)
        self._scan_worker = worker
        self.scan_btn.setEnabled(False)
        self.scan_btn.setText("Scanning...")
        self.cancel_btn.setVisible(True)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.progress_text.setVisible(True)
        self.progress_text.setText("Getting started...")
        self._start(worker)

    def cancel_scan(self) -> None:
        if self._scan_worker:
            self._scan_worker.cancel()
            self.progress_text.setText("Stopping...")

    def _on_progress(self, i: int, total: int, name: str) -> None:
        self.progress.setMaximum(max(total, 1))
        self.progress.setValue(i)
        if name != "Done":
            self.progress_text.setText(f"Looking at: {name.lower()}  ({i + 1} of {total})")

    def _scan_done(self) -> None:
        self._scan_worker = None
        self.scan_btn.setEnabled(True)
        self.scan_btn.setText("Scan again")
        self.cancel_btn.setVisible(False)
        self.progress.setVisible(False)
        self.progress_text.setVisible(False)

    def _on_scan_failed(self, message: str) -> None:
        self._scan_done()
        self.progress_text.setVisible(True)
        self.progress_text.setText(f"Something went wrong while checking: {message}")

    def _on_scan_finished(self, report: ScanReport) -> None:
        self._scan_done()
        before = self._recheck_before
        self._recheck_before = None
        self.report = report
        self._render_results()
        self._render_fix_tools()
        self._fill_details()
        self._set_help_enabled(True)
        if before is not None:
            now_ids = {f.id for f in self.triaged().problems}
            gone = [name for fid, name in before.items() if fid not in now_ids]
            if gone:
                items = "".join(f"<li>{html.escape(n)}</li>" for n in gone)
                text = f"<b>Checked again - fixed:</b><ul style='margin:4px 0'>{items}</ul>"
            else:
                text = (
                    "<b>Checked again.</b> The problems below are still there - try the "
                    "next suggested fix, or open Details for more steps."
                )
            self.fixed_banner.layout().itemAt(0).widget().setText(text)
            self.fixed_banner.setVisible(True)
        else:
            self.fixed_banner.setVisible(False)
        if before is None:
            done = self.verdict_title.text()
            healthy = not self.triaged().problems
            self.notify(
                f"<b>Scan finished.</b> {html.escape(done)}.", "ok" if healthy else "warn", ms=4000
            )
        self.scan_completed.emit(report)

    def triaged(self) -> Triage:
        return triage(self.report.findings if self.report else [], self.settings.resolved)

    def _render_results(self) -> None:
        if self.report is None:
            return
        t = self.triaged()
        problems, minor = t.important, t.minor
        score = t.score
        self.ring.set_score(score)
        n = len(problems)
        minor_text = (
            f"{len(minor)} minor issue{'s' if len(minor) != 1 else ''} below." if minor else ""
        )
        if n == 0 and not minor:
            self.verdict_title.setText("No problems found")
            self.verdict_sub.setText("Your PC looks healthy.")
        elif n == 0:
            self.verdict_title.setText("No serious problems")
            self.verdict_sub.setText(minor_text)
        else:
            serious = sum(1 for f in problems if f.severity >= Severity.HIGH)
            word = "problem needs" if n == 1 else "problems need"
            self.verdict_title.setText(f"{n} {word} attention")
            lead = (
                f"{serious} important - start with the first one."
                if serious
                else ("Nothing urgent.")
            )
            self.verdict_sub.setText(f"{lead} {minor_text}".strip())
        when = self.report.started_at.astimezone()
        self.hello_sub.setText(
            f"Health: {score_label(score)}  \u2022  Last scan {when:%d %b %Y, %H:%M}"
        )
        meta = [f"Looked at the last {self.settings.lookback_days} days"]
        if t.old:
            meta.append(f"{len(t.old)} older problem(s) not happening any more")
        if t.fixed:
            meta.append(f"{len(t.fixed)} marked as fixed")
        self.verdict_meta.setText("  \u2022  ".join(meta))

        self.plan = build_plan(t)
        self.fix_all_btn.setVisible(bool(self.plan))
        self.fix_all_btn.setEnabled(not self._repair_running)
        if self.plan:
            n_fix = len([s for s in self.plan.steps if s.repair_id != "restore_point"])
            self.fix_all_btn.setText(f"Fix everything ({n_fix})")

        _clear(self.tiles_grid)
        for i, info in enumerate(tiles_from_metrics(self.report.metrics)):
            self.tiles_grid.addWidget(Tile(info), i // 3, i % 3)

        _clear(self.cards_box)
        _clear(self.extra_box)
        self.cards = []
        self._fix_buttons = []
        shown = problems or minor
        folded_minor = list(minor) if problems else []
        if self.settings.show_details:
            folded_minor += [f for f in t.active if f.severity < Severity.LOW]
        self.attention_title.setText("Needs attention" if shown else "")
        self.attention_title.setVisible(bool(shown))
        for i, f in enumerate(shown):
            card = self._problem_card(f, first=(i == 0))
            self.cards.append(card)
            self.cards_box.addWidget(card)
        self.minor_toggle = self.minor_holder = None
        self.old_toggle = self.old_holder = None
        self.fixed_toggle = self.fixed_holder = None
        if folded_minor:
            self.minor_toggle, self.minor_holder = self._folded(
                "Minor issues", folded_minor, "minor"
            )
        if t.old:
            self.old_toggle, self.old_holder = self._folded("Not happened recently", t.old, "old")
        if t.fixed:
            self.fixed_toggle, self.fixed_holder = self._folded("Marked as fixed", t.fixed, "fixed")

    def mark_fixed(self, fid: str) -> None:
        self.settings.resolved[fid] = datetime.now(timezone.utc).isoformat()
        self.settings.save(self.env.settings_path)
        self._render_results()

    def unmark_fixed(self, fid: str) -> None:
        self.settings.resolved.pop(fid, None)
        self.settings.save(self.env.settings_path)
        self._render_results()

    def _finding(self, fid: str | None) -> Finding | None:
        if not self.report or not fid:
            return None
        return next((f for f in self.report.findings if f.id == fid), None)

    def finding_dialog(self, fid: str) -> FindingDialog | None:
        f = self._finding(fid)
        if f is None:
            return None
        dlg = FindingDialog(f, self.settings.show_details, self)
        dlg.fix_requested.connect(self.request_repair)
        for b in dlg.fix_buttons:
            b.setEnabled(not self._repair_running)
        return dlg

    def show_finding(self, fid: str) -> None:
        dlg = self.finding_dialog(fid)
        if dlg is not None:
            dlg.exec()

    # ================================================================== fixes

    def approval_dialog(self, rid: str) -> ConfirmRepairDialog:
        repair = REPAIRS[rid]
        _, elevate = self.env.executor.plan(repair)
        return ConfirmRepairDialog(repair, elevate, self.env.executor.dry_run, self)

    def request_repair(self, rid: str, finding_id: str | None = None) -> None:
        if self._repair_running or rid not in REPAIRS:
            return
        if not self.env.system.is_windows and not self.env.executor.dry_run:
            QMessageBox.information(self, APP_NAME, "Fixes only work on Windows.")
            return
        dialog = self.approval_dialog(rid)
        if dialog.exec() != ConfirmRepairDialog.DialogCode.Accepted:
            return
        self.run_approved_repair(rid, finding_id)

    def run_approved_repair(self, rid: str, finding_id: str | None = None) -> None:
        """Called only after the person said yes in the dialog."""
        approval = self.env.executor.approvals.grant(rid, approved_by="gui")
        worker = RepairWorker(self.env, rid, approval)
        worker.finished.connect(self._on_single_fix)
        worker.failed.connect(self._on_repair_failed)
        self._fix_targets = {rid: [finding_id] if finding_id else []}
        self._set_repair_running(True, rid)
        self._start(worker)

    def _on_single_fix(self, outcome) -> None:
        self._after_fixes([outcome])

    # ------------------------------------------------------------------ fix everything

    def fix_all_dialog(self) -> FixAllDialog | None:
        if self.report is None or not self.plan:
            return None
        elevate = any(self.env.executor.plan(REPAIRS[rid])[1] for rid in self.plan.repair_ids)
        return FixAllDialog(self.plan, elevate, self.env.executor.dry_run, self)

    def fix_everything(self) -> None:
        if self._repair_running:
            return
        if not self.env.system.is_windows and not self.env.executor.dry_run:
            QMessageBox.information(self, APP_NAME, "Fixes only work on Windows.")
            return
        dialog = self.fix_all_dialog()
        if dialog is None or dialog.exec() != FixAllDialog.DialogCode.Accepted:
            return
        self.run_approved_batch(dialog.selected_ids(), self.plan)

    def run_approved_batch(self, repair_ids: list[str], plan: FixPlan) -> None:
        """Called only after the person said yes to this list in the Fix everything dialog."""
        if not repair_ids:
            return
        items = [
            (rid, self.env.executor.approvals.grant(rid, approved_by="gui-fix-all"))
            for rid in repair_ids
        ]
        targets = {s.repair_id: [f.id for f in s.findings] for s in plan.steps}
        self._fix_targets = {rid: targets.get(rid, []) for rid in repair_ids}
        worker = BatchRepairWorker(self.env, items)
        worker.progress.connect(self._on_batch_progress)
        worker.finished.connect(self._after_fixes)
        worker.failed.connect(self._on_repair_failed)
        self._set_repair_running(True)
        n = len(repair_ids)
        self.busy_text.setText(
            f"<b>Fixing: {n} fix{'es' if n != 1 else ''} running</b> - this can take a while. "
            "You can keep using your computer."
        )
        self.busy_text.setTextFormat(Qt.TextFormat.RichText)
        self._start(worker)

    def _on_batch_progress(self, i: int, total: int, name: str) -> None:
        self.busy_text.setText(
            f"<b>Fixing ({min(i + 1, total)} of {total}):</b> {html.escape(name)}. "
            "You can keep using your computer."
        )

    def _set_repair_running(self, running: bool, rid: str | None = None) -> None:
        self._repair_running = running
        if running and rid:
            self.busy_text.setText(
                f"<b>Working on: {html.escape(friendly.repair_name(rid))}</b> - "
                f"this can take {html.escape(REPAIRS[rid].duration)}. "
                "You can keep using your computer."
            )
            self.busy_text.setTextFormat(Qt.TextFormat.RichText)
        self.busy.setVisible(running)
        alive = []
        for b in self._fix_buttons:
            try:
                b.setEnabled(not running)
                alive.append(b)
            except RuntimeError:  # widget already deleted
                continue
        self._fix_buttons = alive

    def _result_words(self, outcome) -> tuple[str, str]:
        name = friendly.repair_name(outcome.repair_id)
        if outcome.status == "success":
            title = f"{name}: done"
        elif outcome.status == "launched":
            title = f"{name}: started"
        elif outcome.status == "simulated":
            title = f"{name}: practice run finished"
        elif outcome.status == "cancelled":
            title = f"{name}: cancelled"
        else:
            title = f"{name}: didn't work"
        text = outcome.message
        if outcome.status == "simulated":
            text = (
                "This was the demo, so nothing really happened. On your own computer, "
                "this would have started for real."
            )
        if outcome.follow_up:
            text += "\n\nWhat to do next:\n" + "\n".join(f"• {s}" for s in outcome.follow_up)
        return title, text

    def _after_fixes(self, outcomes: list) -> None:
        """Show results, mark problems fixed, and scan again to show what changed."""
        self._set_repair_running(False)
        self._refresh_history()
        targets, self._fix_targets = self._fix_targets, {}
        good = {"success", "simulated"}
        if len(outcomes) == 1:
            title, text = self._result_words(outcomes[0])
        else:
            ok = sum(1 for o in outcomes if o.status in good)
            title = f"Fix everything: {ok} of {len(outcomes)} done"
            lines = []
            for o in outcomes:
                mark = "\u2713" if o.status in good else "\u2717"
                msg = o.message
                if o.status == "simulated":
                    msg = "Practice run (demo) - nothing really happened."
                lines.append(f"{mark} {friendly.repair_name(o.repair_id)}: {msg}")
                lines += [f"     Next: {step}" for step in o.follow_up]
            text = "\n".join(lines)
        self.last_result.layout().itemAt(0).widget().setText(
            f"<b>{html.escape(title)}</b><br>{html.escape(text).replace(chr(10), '<br>')}"
        )
        self.last_result.setVisible(True)
        worked = [o for o in outcomes if o.status in good]
        recheck = bool(worked) and self.report is not None and self._scan_worker is None
        if recheck:
            # Remember what needed attention before, to show what the fixes changed.
            self._recheck_before = {f.id: friendly.headline(f) for f in self.triaged().problems}
        now = datetime.now(timezone.utc).isoformat()
        changed = False
        for o in worked:
            for fid in targets.get(o.repair_id, []):
                f = self._finding(fid)
                if f is not None and is_event(f):
                    self.settings.resolved[fid] = now
                    changed = True
        if changed:
            self.settings.save(self.env.settings_path)
        for o in outcomes:
            self.repair_completed.emit(o)
        level = "ok" if len(worked) == len(outcomes) else ("warn" if worked else "bad")
        self.notify(
            f"<b>{html.escape(title)}</b><br>" + html.escape(text).replace(chr(10), "<br>"),
            level,
            ms=9000,
        )
        if recheck:
            self.go(P_HOME)
            self.start_scan()

    def _on_repair_failed(self, message: str) -> None:
        self._set_repair_running(False)
        self.last_result.layout().itemAt(0).widget().setText(
            f"<b>That didn't start.</b><br>{html.escape(message)}"
        )
        self.last_result.setVisible(True)
        self._refresh_history()

    # ================================================================== details data

    def _fill_details(self) -> None:
        if self.report is None:
            return
        self.problem_list.clear()
        for f in self.report.findings:
            item = QListWidgetItem(f"{f.severity.label.upper()}  -  {f.title}")
            item.setData(Qt.ItemDataRole.UserRole, f.id)
            item.setForeground(QColor(theme.severity_color(f.severity)))
            self.problem_list.addItem(item)
        if self.problem_list.count():
            self.problem_list.setCurrentRow(0)
        t = self.check_table
        t.setRowCount(0)
        for r in self.report.results:
            row = t.rowCount()
            t.insertRow(row)
            text, col = theme.STATUS_TEXT[r.status]
            t.setItem(row, 0, QTableWidgetItem(r.name))
            st = QTableWidgetItem(text)
            st.setForeground(QColor(theme.color(col)))
            t.setItem(row, 1, st)
            t.setItem(row, 2, QTableWidgetItem(r.message))
            t.setItem(row, 3, QTableWidgetItem(f"{r.duration_s:.1f}s"))
        t.resizeRowsToContents()

    def _show_problem_detail(self, current, _prev=None) -> None:
        f = self._finding(current.data(Qt.ItemDataRole.UserRole) if current else None)
        if not f:
            return
        e = html.escape
        parts = [theme.html_styles(), f"<h2>{e(f.title)}</h2><p>{e(f.summary)}</p>"]
        if f.details:
            parts.append(f"<p>{e(f.details)}</p>")
        if f.recommendations:
            parts.append("<ol>" + "".join(f"<li>{e(r)}</li>" for r in f.recommendations) + "</ol>")
        if f.evidence:
            parts.append(
                "<ul class='muted'>" + "".join(f"<li>{e(x)}</li>" for x in f.evidence) + "</ul>"
            )
        self.problem_view.setHtml("".join(parts))

    def _refresh_history(self) -> None:
        rows = list(reversed(self.env.audit.read(100)))
        t = self.history
        t.setRowCount(0)
        for row in rows:
            i = t.rowCount()
            t.insertRow(i)
            t.setItem(i, 0, QTableWidgetItem(str(row.get("time", ""))[:19].replace("T", " ")))
            t.setItem(i, 1, QTableWidgetItem(str(row.get("event", "")).replace("repair.", "")))
            rid = str(row.get("repair_id", ""))
            t.setItem(i, 2, QTableWidgetItem(friendly.repair_name(rid) if rid else ""))
            t.setItem(i, 3, QTableWidgetItem(str(row.get("status") or row.get("reason") or "")))

    # ================================================================== reports

    def _set_help_enabled(self, enabled: bool) -> None:
        self.save_btn.setEnabled(enabled)
        self.copy_btn.setEnabled(enabled)
        self.help_needs_scan.setVisible(not enabled)

    def selected_format(self) -> str:
        return self.fmt.currentData() if self.settings.show_details else "html"

    def save_report(self, path: str | None = None) -> Path | None:
        if not self.report:
            return None
        fmt = self.selected_format()
        if not path:
            stamp = self.report.started_at.astimezone().strftime("%Y-%m-%d")
            default = str(Path.home() / "Desktop" / f"CrashLens report {stamp}.{fmt}")
            if not (Path.home() / "Desktop").is_dir():
                default = str(Path.home() / f"CrashLens report {stamp}.{fmt}")
            filters = {
                "html": "Web page (*.html)",
                "md": "Markdown (*.md)",
                "json": "JSON (*.json)",
            }
            path, _ = QFileDialog.getSaveFileName(self, "Save the report", default, filters[fmt])
            if not path:
                return None
        target = Path(path)
        if target.suffix.lower().lstrip(".") != fmt:
            target = target.with_name(target.name + f".{fmt}")
        try:
            # The save dialog already asked before replacing an existing file.
            out = write_report(
                self.report, target, fmt, redact=self.redact.isChecked(), overwrite=True
            )
        except OSError as exc:
            self.report_status.setText(f"Couldn't save the report: {exc}")
            return None
        self.report_status.setText(f"Saved: {out}. You can now attach this file to a message.")
        return out

    def copy_summary(self) -> None:
        if not self.report:
            return
        QGuiApplication.clipboard().setText(render(self.report, "md", self.redact.isChecked()))
        self.report_status.setText("Copied. You can now paste it into a message (Ctrl+V).")

    # ================================================================== helpers

    def notify(self, html_text: str, level: str = "ok", ms: int = 6000) -> Toast:
        """Show a small notice in the corner that disappears by itself."""
        if self._toast is not None:
            with contextlib.suppress(RuntimeError):  # already gone
                self._toast.dismiss()
        self._toast = Toast(self.centralWidget(), html_text, level, ms)
        return self._toast

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        if self._toast is not None:
            try:
                self._toast.place()
            except RuntimeError:
                self._toast = None

    # ================================================================== updates

    def buy_full_version(self) -> None:
        """Open the buy page; then watch for the payment and unlock by itself."""
        from crashlens import license

        QDesktopServices.openUrl(QUrl(license.buy_url()))
        self._paid_checks = 0
        if not hasattr(self, "_paid_timer"):
            self._paid_timer = QTimer(self)
            self._paid_timer.timeout.connect(self._check_paid)
        self._paid_timer.start(10_000)
        self.notify("Pay in the browser - CrashLens unlocks itself when the payment arrives.")

    def _check_paid(self) -> None:
        self._paid_checks += 1
        if self._paid_checks > 90:  # 15 minutes
            self._paid_timer.stop()
            return
        if getattr(self, "_paid_busy", False):
            return
        self._paid_busy = True
        worker = TrialCheckWorker(self.settings.first_start)
        worker.finished.connect(self._on_paid_checked)
        worker.failed.connect(lambda _m: setattr(self, "_paid_busy", False))
        self._start(worker)

    @Slot(object)
    def _on_paid_checked(self, trial) -> None:
        from crashlens.gui.licence_dialog import unlock

        self._paid_busy = False
        if trial.key:
            self._paid_timer.stop()
            unlock(self.settings, self.env.settings_path, trial.key, trial.licence_token)
            self.licence_label.setText(self._licence_text())
            self._refresh_trial_banner()
            self.notify("<b>Thank you!</b> CrashLens is now the full version.")

    def _refresh_trial_banner(self) -> None:
        mode = getattr(self.settings, "licence_mode", "full")
        days = self.settings.trial_days_left
        self.trial_banner.setVisible(mode == "trial")
        if mode == "trial":
            left = "1 day" if days == 1 else f"{days} days"
            self.trial_text.setText(
                f"<b>Free trial - {left} left.</b> Like CrashLens? Buy the full version and "
                "enter your key - no new download."
            )

    def _licence_text(self) -> str:
        from crashlens import license

        if license.licence_valid(self.settings.license_key, self.settings.licence_token):
            return f"Licence: {license.masked(self.settings.license_key)} (active)"
        if update.can_self_update():
            return "Licence: not activated"
        return "Licence: not needed for this copy"

    def change_licence(self) -> None:
        from crashlens.gui.licence_dialog import LicenceDialog

        dialog = LicenceDialog(self.settings, self.env.settings_path, self)
        if dialog.exec():
            self.settings.licence_mode = "full"
            self.licence_label.setText(self._licence_text())
            self._refresh_trial_banner()
            self.notify("<b>Thank you!</b> CrashLens is now the full version.")

    def _set_auto_update(self, on: bool) -> None:
        self.settings.auto_update = bool(on)
        self.settings.save(self.env.settings_path)

    def _auto_check_updates(self) -> None:
        self.check_for_updates(manual=False)

    def _show_update_status(self, text: str) -> None:
        self.update_status.setText(text)
        self.update_status.setVisible(bool(text))

    def check_for_updates(self, manual: bool = True) -> None:
        """Ask GitHub for a newer version of this edition (in the background)."""
        if self._update_busy:
            return
        if buildinfo.CHANNEL not in buildinfo.RELEASE_TAG:
            self._show_update_status(
                "This copy runs from the source code, so it doesn't update itself. "
                "Use the download page for the ready-made app."
            )
            return
        self._update_busy = True
        self._update_manual = manual
        self.check_update_button.setEnabled(False)
        self._show_update_status("Looking for a new version...")
        worker = UpdateCheckWorker(buildinfo.CHANNEL, buildinfo.BUILD)
        worker.finished.connect(self._on_update_checked)
        worker.failed.connect(self._on_update_check_failed)
        self._start(worker)

    @Slot(object)
    def _on_update_checked(self, info) -> None:
        self._update_busy = False
        self.check_update_button.setEnabled(True)
        self.update_info = info
        if info is None:
            self._show_update_status(f"You have the newest version ({VERSION_TEXT}).")
            if self._update_manual:
                self.notify("You have the newest version.")
            return
        self._show_update_status(f"Version {info.label} is ready to install.")
        notes = html.escape(info.notes.strip().splitlines()[0]) if info.notes.strip() else ""
        self.update_text.setText(
            f"<b>A new version of {html.escape(APP_NAME)} is ready</b> "
            f"({html.escape(info.label)})." + (f"<br>{notes}" if notes else "")
        )
        self.update_button.setEnabled(True)
        self.update_later.setVisible(True)
        self.update_banner.setVisible(True)
        if self.auto_installs_updates() and update.can_self_update():
            self.install_update(ask=False)  # Dev edition: always take the newest build
            return
        if self._update_manual:
            self.go(P_HOME)

    @Slot(str)
    def _on_update_check_failed(self, message: str) -> None:
        self._update_busy = False
        self.check_update_button.setEnabled(True)
        self._show_update_status(f"Couldn't check for updates: {message}")
        if self._update_manual:
            self.notify(html.escape(message), "warn")

    def _confirm_update(self, info: update.UpdateInfo) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle(APP_NAME)
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f"Install version {info.label} now?")
        box.setInformativeText(
            "CrashLens will download the new version, check that it is genuine, then close "
            "and open again by itself. It takes about a minute."
        )
        yes = box.addButton("Update now", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Not now", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(yes)
        box.exec()
        return box.clickedButton() is yes

    def auto_installs_updates(self) -> bool:
        """The Dev edition (the owner's test copy) installs every new build by itself."""
        return buildinfo.IS_DEV and self.settings.auto_update

    def _work_running(self) -> bool:
        return bool(getattr(self, "_repair_running", False)) or self.scan_worker_running()

    def scan_worker_running(self) -> bool:
        return self._scan_worker is not None

    def install_update(self, ask: bool = True) -> None:
        """Download, check and install the new version.

        The public edition always asks first. The Dev edition installs by itself, but
        never in the middle of a check or a fix (it tries again later)."""
        info = self.update_info
        if info is None or self._update_busy:
            return
        if not ask and self._work_running():
            return  # retried by the update timer
        target = update.current_exe()
        if target is None or not update.folder_is_writable(target.parent):
            QMessageBox.information(
                self,
                APP_NAME,
                "CrashLens can't replace itself in the folder it is in. The download page "
                "will open - download the new version there and use it instead.",
            )
            QDesktopServices.openUrl(QUrl(RELEASES_URL))
            return
        if ask and not self._confirm_update(info):
            return
        self._update_busy = True
        self._update_target = target
        self.update_button.setEnabled(False)
        self.update_later.setVisible(False)
        self.update_text.setText("<b>Downloading the new version...</b> 0%")
        worker = UpdateDownloadWorker(info, target.parent)
        worker.progress.connect(self._on_update_progress)
        worker.finished.connect(self._on_update_downloaded)
        worker.failed.connect(self._on_update_download_failed)
        self._start(worker)

    @Slot(int, int, str)
    def _on_update_progress(self, pct: int, _total: int, _name: str) -> None:
        self.update_text.setText(f"<b>Downloading the new version...</b> {pct}%")

    @Slot(object)
    def _on_update_downloaded(self, path) -> None:
        self.update_text.setText("<b>Installing...</b> CrashLens will open again in a moment.")
        try:
            update.start_install(Path(path), self._update_target)
        except OSError as exc:
            self._on_update_download_failed(f"The installer couldn't start ({exc}).")
            return
        QTimer.singleShot(300, self._quit_for_update)

    def _quit_for_update(self) -> None:
        QApplication.instance().quit()

    @Slot(str)
    def _on_update_download_failed(self, message: str) -> None:
        self._update_busy = False
        self.update_button.setEnabled(True)
        self.update_later.setVisible(True)
        self.update_text.setText(
            f"<b>The update didn't work:</b> {html.escape(message)} Nothing was changed."
        )

    def _start(self, worker) -> None:
        thread = QThread(self)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        # Tidy up on the GUI thread (a bound method of the window is always called
        # there). A lambda here ran on the background thread and could deadlock.
        thread.finished.connect(self._thread_done)
        self._threads.append((thread, worker))
        thread.start()

    @Slot()
    def _thread_done(self) -> None:
        thread = self.sender()
        for pair in list(self._threads):
            if pair[0] is thread:
                self._threads.remove(pair)
                pair[0].wait(2000)
                pair[1].deleteLater()
                pair[0].deleteLater()

    def _restart_as_admin(self) -> None:
        if relaunch_as_admin():
            self.close()
        else:
            QMessageBox.information(self, APP_NAME, "CrashLens couldn't restart as administrator.")

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        self.settings.geometry = bytes(self.saveGeometry().toBase64()).decode("ascii")
        self.settings.save(self.env.settings_path)
        if self._scan_worker:
            self._scan_worker.cancel()
        for thread, _ in list(self._threads):
            thread.quit()
            thread.wait(3000)
        super().closeEvent(event)
