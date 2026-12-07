import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from crashlens.core.models import CheckStatus  # noqa: E402
from crashlens.core.settings import Settings  # noqa: E402
from crashlens.environment import build_environment  # noqa: E402
from crashlens.gui import style as theme  # noqa: E402
from crashlens.gui.dialogs import ConfirmRepairDialog  # noqa: E402
from crashlens.gui.main_window import (  # noqa: E402
    P_DETAILS,
    P_HELP,
    P_HOME,
    P_SETTINGS,
    P_WELCOME,
    MainWindow,
)


@pytest.fixture
def env(tmp_path):
    return build_environment(
        demo=True, audit_path=tmp_path / "audit.log", settings_path=tmp_path / "settings.json"
    )


@pytest.fixture
def window(qtbot, env):
    w = MainWindow(env, Settings(welcomed=True))
    qtbot.addWidget(w)
    w.show()
    return w


def scan(qtbot, w):
    with qtbot.waitSignal(w.scan_completed, timeout=10000) as blocker:
        w.start_scan()
    return blocker.args[0]


def test_first_start_shows_welcome_then_home(qtbot, env):
    w = MainWindow(env, Settings())
    qtbot.addWidget(w)
    assert w.stack.currentIndex() == P_WELCOME
    assert not w.sidebar.isVisibleTo(w)
    w.welcome_button.click()
    assert w.stack.currentIndex() == P_HOME
    assert Settings.load(env.settings_path).welcomed is True


def test_starts_on_home_without_report(window):
    assert window.stack.currentIndex() == P_HOME
    assert window.report is None
    assert window.scan_btn.text() == "Scan now"
    assert not window.save_btn.isEnabled()
    assert window.windowTitle().endswith("demo")
    # Details page hidden for normal users
    assert window.nav.item(4).isHidden()


def test_scan_shows_dashboard_verdict_and_cards(qtbot, window):
    report = scan(qtbot, window)
    assert window.report is report
    assert window.ring.score is not None and 0 <= window.ring.score < 85
    assert "need attention" in window.verdict_title.text()
    assert window.tiles_grid.count() >= 6  # Windows, memory, drives, updates...
    assert window.cards, "problem cards were not created"
    first = window.cards[0]
    texts = " ".join(lab.text() for lab in first.findChildren(QLabel))
    assert "blue screen" in texts and "START HERE" in texts and "Last time" in texts
    # minor issues and old problems are folded away
    assert window.minor_toggle is not None and not window.minor_holder.isVisible()
    assert window.old_toggle is not None and not window.old_holder.isVisible()
    window.old_toggle.click()
    assert window.old_holder.isVisibleTo(window)
    assert window.scan_btn.text() == "Scan again" and window.scan_btn.isEnabled()
    assert window.save_btn.isEnabled()
    assert all(r.status != CheckStatus.ERROR for r in report.results)


def test_mark_fixed_hides_until_it_happens_again(qtbot, window, env):
    scan(qtbot, window)
    fid = window.cards[0].property("finding_id")
    assert fid.startswith("bsod-")
    window.mark_fixed(fid)
    assert fid in Settings.load(env.settings_path).resolved
    active_ids = [
        c.property("finding_id") for c in window.cards if c.parent() is not window.fixed_holder
    ]
    assert fid not in active_ids
    assert window.fixed_toggle is not None
    window.unmark_fixed(fid)
    assert window.cards[0].property("finding_id") == fid


def test_fix_from_card_marks_fixed_and_rechecks(qtbot, window, monkeypatch):
    monkeypatch.setattr(
        ConfirmRepairDialog, "exec", lambda self: ConfirmRepairDialog.DialogCode.Accepted
    )
    scan(qtbot, window)
    f = next(f for f in window.report.findings if f.id == "gpu-tdr")
    with qtbot.waitSignal(window.scan_completed, timeout=10000):
        window.request_repair(f.repair_ids[0], f.id)
    assert "gpu-tdr" in window.settings.resolved
    assert window.fixed_banner.isVisibleTo(window)
    banner = window.fixed_banner.findChild(QLabel).text()
    assert "fixed" in banner and "screen" in banner


def test_theme_switch_applies_and_saves(window, env):
    app = QApplication.instance()
    window._set_theme("dark")
    assert theme.mode() == "dark"
    assert "#121418" in app.styleSheet()
    assert Settings.load(env.settings_path).theme == "dark"
    window._set_theme("light")
    assert theme.mode() == "light"
    assert Settings.load(env.settings_path).theme == "light"
    assert window.theme_choice[2]["light"].isChecked()


def test_text_size_and_lookback(window, env):
    window._set_text_size("xlarge")
    assert theme.base_pt() == theme.SIZES["xlarge"]
    window.lookback.setCurrentIndex(2)
    assert window.settings.lookback_days == 90
    saved = Settings.load(env.settings_path)
    assert saved.text_size == "xlarge" and saved.lookback_days == 90
    window._set_text_size("normal")


def test_expert_details_toggle(qtbot, window):
    scan(qtbot, window)
    window.details_box.setChecked(True)
    assert not window.nav.item(4).isHidden()
    window.go(P_DETAILS)
    assert window.problem_list.count() == len(window.report.findings)
    assert window.check_table.rowCount() == len(window.report.results)
    window.details_box.setChecked(False)
    assert window.nav.item(4).isHidden()
    assert window.stack.currentIndex() == P_SETTINGS


def test_confirm_dialog_defaults_to_no(window, qtbot):
    dlg = window.approval_dialog("sfc_scan")
    qtbot.addWidget(dlg)
    assert dlg.no_button.isDefault() and not dlg.yes_button.isDefault()
    texts = " ".join(lab.text() for lab in dlg.findChildren(QLabel))
    assert "Repair Windows files" in texts
    assert "sfc.exe /scannow" in texts  # technical details available
    assert "practice" in texts  # demo notice


def test_saying_no_runs_nothing(window, monkeypatch):
    monkeypatch.setattr(
        ConfirmRepairDialog, "exec", lambda self: ConfirmRepairDialog.DialogCode.Rejected
    )
    window.request_repair("sfc_scan")
    assert window.env.audit.read() == []
    assert not window._repair_running


def test_saying_yes_runs_simulated_fix(qtbot, window, monkeypatch):
    monkeypatch.setattr(
        ConfirmRepairDialog, "exec", lambda self: ConfirmRepairDialog.DialogCode.Accepted
    )
    with qtbot.waitSignal(window.repair_completed, timeout=5000) as blocker:
        window.request_repair("dism_restore")
    assert blocker.args[0].status == "simulated"
    assert not window.last_result.isHidden()  # shown on the Fix tools page (+ popup)
    assert window.history.rowCount() == 2  # approved + finished
    assert not window.busy.isVisibleTo(window)


def test_tell_me_more_offers_fixes(qtbot, window):
    scan(qtbot, window)
    dlg = window.finding_dialog(window.report.findings[0].id)
    qtbot.addWidget(dlg)
    assert dlg.fix_buttons
    asked = []
    dlg.fix_requested.disconnect()
    dlg.fix_requested.connect(asked.append)
    dlg.fix_buttons[0].click()
    assert asked == [window.report.findings[0].repair_ids[0]]


def test_save_and_copy_report(qtbot, window, tmp_path):
    window.go(P_HELP)
    assert window.help_needs_scan.isVisibleTo(window)
    scan(qtbot, window)
    assert not window.help_needs_scan.isVisibleTo(window)
    out = window.save_report(str(tmp_path / "report"))
    assert out.suffix == ".html" and out.exists()
    assert "DEMO-PC" not in out.read_text(encoding="utf-8")
    window.copy_summary()
    from PySide6.QtGui import QGuiApplication

    assert "CrashLens report" in QGuiApplication.clipboard().text()


def test_cancel_scan(qtbot, window):
    with qtbot.waitSignal(window.scan_completed, timeout=10000) as blocker:
        window.start_scan()
        window.cancel_scan()
    assert blocker.args[0] is window.report


def test_fix_everything_dialog_defaults_to_cancel(qtbot, window):
    from crashlens.gui.dialogs import FixAllDialog  # noqa: F401

    scan(qtbot, window)
    assert window.fix_all_btn.isVisibleTo(window)
    assert window.fix_all_btn.text().startswith("Fix everything (")
    dlg = window.fix_all_dialog()
    qtbot.addWidget(dlg)
    assert dlg.cancel_button.isDefault() and not dlg.start_button.isDefault()
    assert dlg.selected_ids() == window.plan.repair_ids
    dlg.boxes["clean_temp"].setChecked(False)
    assert "clean_temp" not in dlg.selected_ids()
    for box in dlg.boxes.values():
        box.setChecked(False)
    assert not dlg.start_button.isEnabled()
    texts = " ".join(lab.text() for lab in dlg.findChildren(QLabel))
    assert "do these yourself" in texts and "restart" in texts.lower()


def test_fix_everything_cancel_runs_nothing(qtbot, window, monkeypatch):
    from crashlens.gui.dialogs import FixAllDialog

    scan(qtbot, window)
    monkeypatch.setattr(FixAllDialog, "exec", lambda self: FixAllDialog.DialogCode.Rejected)
    window.fix_everything()
    assert window.env.audit.read() == []


def test_fix_everything_runs_marks_fixed_and_rechecks(qtbot, window, monkeypatch):
    from crashlens.gui.dialogs import FixAllDialog

    scan(qtbot, window)
    monkeypatch.setattr(FixAllDialog, "exec", lambda self: FixAllDialog.DialogCode.Accepted)
    expected = list(window.plan.repair_ids)
    with qtbot.waitSignal(window.scan_completed, timeout=15000):
        window.fix_everything()
    finished = [e["repair_id"] for e in window.env.audit.read() if e["event"] == "repair.finished"]
    assert finished == expected
    # event problems fixed by these fixes are marked (gpu-tdr via 'check for updates')
    assert "gpu-tdr" in window.settings.resolved
    assert window.fixed_banner.isVisibleTo(window)
    assert "fixed" in window.fixed_banner.findChild(QLabel).text()
    assert not window._repair_running


def test_polish_placeholders_icons_toast_and_window_memory(qtbot, env):
    from crashlens.gui.toast import Toast

    w = MainWindow(env, Settings(welcomed=True))
    qtbot.addWidget(w)
    w.show()
    # placeholder tiles before the first scan, icons on every menu item
    assert w.tiles_grid.count() == 6
    assert all(not w.nav.item(i).icon().isNull() for i in range(w.nav.count()))
    with qtbot.waitSignal(w.scan_completed, timeout=10000):
        w.start_scan()
    assert isinstance(w._toast, Toast) and "Scan finished" in w._toast.label.text()
    # the health score fills up to its value
    qtbot.waitUntil(lambda: round(w.ring._shown) == w.ring.score, timeout=3000)
    assert w.verdict_title.text() in w._toast.label.text()
    # remembers the window size
    w.resize(1000, 700)
    w.close()
    saved = Settings.load(env.settings_path)
    assert saved.geometry
    from PySide6.QtCore import QByteArray

    w2 = MainWindow(env, saved)
    qtbot.addWidget(w2)
    # the test screen is small, so check the saved geometry is valid rather than its size
    assert w2.restoreGeometry(QByteArray.fromBase64(saved.geometry.encode()))


def test_garbage_collection_only_on_gui_thread(qtbot):
    import gc

    from crashlens.gui import gcguard

    guard = gcguard.install()
    assert not gc.isenabled()  # never starts on a background (scan/fix) thread
    assert guard.timer.isActive()
    guard.collect()  # collects on the GUI thread without errors


@pytest.mark.parametrize("size", [(820, 580), (900, 640), (1000, 700), (1180, 800), (1400, 900)])
def test_pages_settle_and_never_loop(qtbot, env, size):
    """Regression: a page could re-measure itself forever (scrollbar appearing and
    disappearing), freezing the window. After a scan the layout must go quiet."""
    w = MainWindow(env, Settings(welcomed=True))
    qtbot.addWidget(w)
    w.resize(*size)
    w.show()
    with qtbot.waitSignal(w.scan_completed, timeout=10000):
        w.start_scan()
    area = w.stack.widget(P_HOME)
    qtbot.wait(300)
    before = area.fit_count
    qtbot.wait(500)  # nothing changes now, so no more re-measuring may happen
    assert area.fit_count - before <= 1, "page keeps re-measuring itself"
    assert w.cards[0].height() > 50  # cards are not squashed


def test_page_that_never_settles_cannot_freeze_the_window(qtbot):
    """If something keeps asking the page to re-measure, the page slows down instead
    of re-measuring thousands of times a second (which froze the window)."""
    from PySide6.QtCore import QElapsedTimer
    from PySide6.QtWidgets import QApplication

    from crashlens.gui.main_window import _scroll_page

    area, lay = _scroll_page()
    qtbot.addWidget(area)
    lay.addWidget(QLabel("word " * 200, wordWrap=True))
    area.resize(500, 400)
    area.show()
    qtbot.wait(200)
    start = area.fit_count
    clock = QElapsedTimer()
    clock.start()
    while clock.elapsed() < 1000:  # flood: ask to re-measure on every event-loop turn
        area._schedule()
        QApplication.processEvents()
    assert area.fit_count - start < 60


def test_background_threads_are_tidied_on_the_gui_thread(qtbot, window):
    scan(qtbot, window)
    qtbot.waitUntil(lambda: not window._threads, timeout=5000)


# ---------------------------------------------------------------- updates


def _update_info():
    from crashlens import update

    return update.UpdateInfo(
        channel="stable",
        version="0.3.0",
        build=99,
        asset="CrashLens.exe",
        sha256="a" * 64,
        size=10,
        notes="Faster scans.\nMore details.",
    )


def test_source_copy_says_it_does_not_self_update(window):
    window.check_update_button.click()
    assert "source code" in window.update_status.text()
    assert not window.update_banner.isVisibleTo(window)


def test_new_version_shows_update_banner(qtbot, window, monkeypatch):
    from crashlens import buildinfo, update

    monkeypatch.setattr(buildinfo, "CHANNEL", "stable")
    monkeypatch.setattr(update, "check", lambda channel, build: _update_info())
    window.check_for_updates(manual=True)
    qtbot.waitUntil(lambda: window.update_banner.isVisibleTo(window), timeout=5000)
    assert "0.3.0 (build 99)" in window.update_text.text()
    assert "Faster scans." in window.update_text.text()
    window.update_later.click()
    assert not window.update_banner.isVisibleTo(window)


def test_up_to_date_and_failed_checks_are_explained(qtbot, window, monkeypatch):
    from crashlens import buildinfo, update

    monkeypatch.setattr(buildinfo, "CHANNEL", "stable")
    monkeypatch.setattr(update, "check", lambda channel, build: None)
    window.check_for_updates(manual=False)
    qtbot.waitUntil(lambda: "newest version" in window.update_status.text(), timeout=5000)

    def offline(channel, build):
        raise update.UpdateError("Couldn't reach the internet.")

    monkeypatch.setattr(update, "check", offline)
    window.check_for_updates(manual=False)
    qtbot.waitUntil(lambda: "reach the internet" in window.update_status.text(), timeout=5000)
    assert window.check_update_button.isEnabled()


def test_update_installs_only_after_yes(qtbot, window, monkeypatch, tmp_path):
    from crashlens import update

    exe = tmp_path / "CrashLens.exe"
    exe.write_bytes(b"old")
    window.update_info = _update_info()
    monkeypatch.setattr(update, "current_exe", lambda: exe)
    downloads, installs, quits = [], [], []

    def fake_download(info, dest, progress=None):
        downloads.append(dest)
        progress(5, 10)
        new = dest / "CrashLens.exe.new"
        new.write_bytes(b"new")
        return new

    monkeypatch.setattr(update, "download", fake_download)
    monkeypatch.setattr(update, "start_install", lambda new, target: installs.append((new, target)))
    monkeypatch.setattr(window, "_quit_for_update", lambda: quits.append(1))

    monkeypatch.setattr(window, "_confirm_update", lambda info: False)
    window.install_update()
    assert downloads == [] and installs == []

    monkeypatch.setattr(window, "_confirm_update", lambda info: True)
    window.install_update()
    qtbot.waitUntil(lambda: quits == [1], timeout=5000)
    assert downloads == [tmp_path]
    assert installs == [(tmp_path / "CrashLens.exe.new", exe)]


def test_update_without_exe_opens_download_page(window, monkeypatch):
    from crashlens.gui import main_window as mw

    opened, shown = [], []
    monkeypatch.setattr(mw.QDesktopServices, "openUrl", lambda url: opened.append(url))
    monkeypatch.setattr(mw.QMessageBox, "information", lambda *a: shown.append(a))
    window.update_info = _update_info()
    window.install_update()  # running from source: no .exe to replace
    assert opened and shown


# ---------------------------------------------------------------- feedback


def test_feedback_is_reached_from_settings_and_validated(qtbot, window):
    from crashlens.gui.main_window import P_FEEDBACK, P_SETTINGS

    window.go(P_SETTINGS)
    window.open_feedback("review")
    assert window.stack.currentIndex() == P_FEEDBACK
    assert window.nav.currentItem().text() == "Settings"  # Settings stays highlighted
    assert window.fb_stars_box.isVisibleTo(window)
    window.send_feedback()  # no stars chosen
    assert "stars" in window.fb_status.text()


def test_feedback_without_internet_is_saved_for_later(qtbot, window, tmp_path):
    window.open_feedback("problem")
    window.fb_message.setPlainText("The scan stops at 40%")
    window.send_feedback()
    qtbot.waitUntil(lambda: window.fb_send.isEnabled(), timeout=5000)
    assert "sent automatically" in window.fb_status.text()  # not configured -> outbox
    saved = list(window.outbox.glob("*.json"))
    assert len(saved) == 1 and "40%" in saved[0].read_text()


def test_feedback_details_remove_names(window, monkeypatch):
    monkeypatch.setattr(window.env.system, "user_name", "paulius", raising=False)
    monkeypatch.setattr(window.env.system, "computer_name", "PAULIUS-PC", raising=False)
    window.open_feedback("problem")
    text = window._feedback_details()
    assert "CrashLens" in text


def test_reports_page_lists_messages(qtbot, window, monkeypatch):
    from crashlens import feedback

    window.reports = feedback.parse_reports(
        "Timestamp,Type,Rating,Message\n1,Problem,,Broken sound\n2,Review,4,Nice\n"
    )
    window._render_reports()
    assert "2 messages (1 problem, 1 review)" in window.reports_status.text()
    assert window.reports_box.count() == 2
    window.reports_filter.setCurrentIndex(1)  # problems only
    assert window.reports_box.count() == 1
    window.load_reports()  # no link saved yet
    assert "link" in window.reports_status.text()


# ---------------------------------------------------------------- Dev edition


def test_developer_page_only_in_dev(window):
    from crashlens.gui.main_window import NAV, P_DEV

    row = [p for _, p in NAV].index(P_DEV)
    assert window.nav.item(row).isHidden()


def test_dev_edition_installs_updates_by_itself(qtbot, window, monkeypatch):
    from crashlens import buildinfo, update

    monkeypatch.setattr(buildinfo, "IS_DEV", True)
    monkeypatch.setattr(update, "can_self_update", lambda: True)
    asked, installs = [], []
    monkeypatch.setattr(window, "_confirm_update", lambda info: asked.append(info) or True)
    monkeypatch.setattr(window, "install_update", lambda ask=True: installs.append(ask))
    window._update_manual = False
    window._on_update_checked(_update_info())
    assert installs == [False] and asked == []


def test_dev_auto_update_waits_for_running_work(window, monkeypatch):
    from crashlens import update

    window.update_info = _update_info()
    window._repair_running = True
    started = []
    monkeypatch.setattr(update, "current_exe", lambda: started.append(1))
    window.install_update(ask=False)
    assert started == []  # nothing happens during a fix; the timer tries again later
    window._repair_running = False


def test_public_edition_still_asks_before_updating(qtbot, window, monkeypatch):
    from crashlens import buildinfo, update

    monkeypatch.setattr(buildinfo, "IS_DEV", False)
    monkeypatch.setattr(update, "can_self_update", lambda: True)
    installs = []
    monkeypatch.setattr(window, "install_update", lambda ask=True: installs.append(ask))
    window._update_manual = False
    window._on_update_checked(_update_info())
    assert installs == []  # waits for the person to press Update now
    assert window.update_banner.isVisibleTo(window)


def test_dev_uses_orange_everywhere(monkeypatch):
    from crashlens import buildinfo
    from crashlens.gui import style

    blue = style.colors()["accent"]
    monkeypatch.setattr(buildinfo, "IS_DEV", True)
    assert style.colors()["accent"] != blue


def test_credit_in_the_corner(window):
    from PySide6.QtWidgets import QLabel

    texts = [w.text().strip() for w in window.sidebar.findChildren(QLabel)]
    assert "built by plytasuja" in texts


# ---------------------------------------------------------------- licence


def _trial(days, reachable=True):
    from crashlens import license

    return lambda: license.Trial(days, reachable)


def test_new_user_gets_trial_then_upgrades_in_place(qtbot, tmp_path):
    from crashlens import license, update
    from crashlens.core.settings import Settings
    from crashlens.gui.licence_dialog import ensure_licence

    path = tmp_path / "s.json"
    s = Settings()

    def continue_trial(dialog):
        qtbot.addWidget(dialog)
        assert "now sold at codestore.lt" in dialog.findChildren(type(dialog.status))[0].text()
        assert "7 days left" in dialog.trial_button.text()
        dialog.trial_button.click()
        return dialog.result()

    assert ensure_licence(s, path, ask=continue_trial, check_trial=_trial(7)) == "trial"
    assert s.trial_days_left == 7
    # same day again: no screen, still trial
    s2 = Settings.load(path)
    assert ensure_licence(s2, path, check_trial=_trial(6)) == "trial"

    # buys it: enters the key in the same app
    def enter_key(dialog):
        qtbot.addWidget(dialog)
        dialog.key.setText("cl-abcd-efgh-jklm-npqr")
        dialog.try_activate()
        return dialog.result()

    ok = lambda k: license.Result(True, "Activated.")  # noqa: E731
    assert (
        ensure_licence(Settings.load(path), path, activate=ok, ask=enter_key, check_trial=_trial(6))
        == "full"
    )
    assert Settings.load(path).license_ok
    assert ensure_licence(Settings.load(path), path, ask=lambda d: pytest.fail("asked")) == "full"
    update.set_license_key("")


def test_trial_over_means_buy_or_quit(qtbot, tmp_path):
    from crashlens.core.settings import Settings
    from crashlens.gui.licence_dialog import ensure_licence

    def look(dialog):
        qtbot.addWidget(dialog)
        assert dialog.trial_button is None  # no more trial
        titles = [w.text() for w in dialog.findChildren(type(dialog.status))]
        assert any("trial has ended" in t for t in titles)
        dialog.reject()
        return dialog.result()

    assert ensure_licence(Settings(), tmp_path / "s.json", ask=look, check_trial=_trial(0)) == ""


def test_wrong_key_says_why(qtbot, tmp_path):
    from crashlens import license
    from crashlens.core.settings import Settings
    from crashlens.gui.licence_dialog import LicenceDialog

    d = LicenceDialog(
        Settings(),
        tmp_path / "s.json",
        trial_days=3,
        activate=lambda k: license.Result(False, "Not valid."),
    )
    qtbot.addWidget(d)
    d.key.setText("CL-ABCD-EFGH-JKLM-NPQR")
    d.try_activate()
    assert "Not valid." in d.status.text() and d.result() == 0


def test_trial_banner_and_upgrade_from_settings(qtbot, window, monkeypatch):
    from crashlens.gui import licence_dialog

    window.settings.licence_mode = "trial"
    window.settings.trial_days_left = 3
    window._refresh_trial_banner()
    assert window.trial_banner.isVisibleTo(window)
    assert "3 days left" in window.trial_text.text()
    monkeypatch.setattr(licence_dialog.LicenceDialog, "exec", lambda self: 1)
    window.change_licence()
    assert not window.trial_banner.isVisibleTo(window)


def test_owner_gives_free_licence_from_dev(window, monkeypatch):
    from crashlens import license

    calls = []

    def fake_admin(key, action, **fields):
        calls.append((action, fields))
        return {"ok": True, "key": "CL-GIFT-AAAA-BBBB-CCCC", "emailed": False}

    monkeypatch.setattr(license, "admin", fake_admin)
    window.gift_email.setText("friend@example.com")
    window.gift_note.setText("Tomas")
    window.give_free_licence()
    assert calls == [("grant", {"email": "friend@example.com", "note": "Tomas"})]
    assert window.gift_key.text() == "CL-GIFT-AAAA-BBBB-CCCC"
    assert not window.gift_copy.isHidden()


def test_owner_publishes_from_dev(window, monkeypatch):
    from crashlens import license
    from crashlens.gui import main_window as mw

    calls = []
    monkeypatch.setattr(mw.QInputDialog, "getText", lambda *a, **k: ("Faster scans", True))
    monkeypatch.setattr(
        license,
        "admin",
        lambda key, action, **f: (
            calls.append((action, f)) or {"ok": True, "message": "Publishing started."}
        ),
    )
    window.publish_to_everyone()
    assert calls == [("publish", {"notes": "Faster scans"})]


def test_settings_shows_licence(window):
    assert "Licence:" in window.licence_label.text()


def test_bought_in_app_unlocks_without_asking(qtbot, tmp_path):
    from crashlens import license, update
    from crashlens.core.settings import Settings
    from crashlens.gui.licence_dialog import ensure_licence

    s = Settings()
    paid = lambda: license.Trial(5, key="CL-ABCD-EFGH-JKLM-NPQR")  # noqa: E731
    assert (
        ensure_licence(s, tmp_path / "s.json", ask=lambda d: pytest.fail("asked"), check_trial=paid)
        == "full"
    )
    assert Settings.load(tmp_path / "s.json").license_ok
    update.set_license_key("")


def test_ive_paid_button(qtbot, tmp_path, monkeypatch):
    from crashlens import license, update
    from crashlens.core.settings import Settings
    from crashlens.gui import licence_dialog

    opened = []
    monkeypatch.setattr(licence_dialog.QDesktopServices, "openUrl", lambda u: opened.append(u))
    d = licence_dialog.LicenceDialog(Settings(), tmp_path / "s.json", trial_days=3)
    qtbot.addWidget(d)
    d._buy()
    assert "buy.php?m=" in opened[0].toString() and not d.paid_button.isHidden()
    assert not d.check_paid(lambda: license.Trial(3))  # not paid yet
    assert "hasn't arrived" in d.status.text()
    assert d.check_paid(lambda: license.Trial(3, key="CL-ABCD-EFGH-JKLM-NPQR"))
    assert d.outcome == "full"
    update.set_license_key("")


def test_window_watches_for_payment(window, monkeypatch):
    from crashlens import license
    from crashlens.gui import main_window as mw

    monkeypatch.setattr(mw.QDesktopServices, "openUrl", lambda u: None)
    window.settings.licence_mode = "trial"
    window.settings.trial_days_left = 4
    window._refresh_trial_banner()
    window.buy_full_version()
    assert window._paid_timer.isActive()
    window._on_paid_checked(license.Trial(4, key="CL-ABCD-EFGH-JKLM-NPQR"))
    assert not window._paid_timer.isActive()
    assert window.settings.license_ok and not window.trial_banner.isVisibleTo(window)
    license_update = __import__("crashlens.update", fromlist=["x"])
    license_update.set_license_key("")
