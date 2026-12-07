"""Desktop app entry point."""

from __future__ import annotations

import argparse
import contextlib
import sys
import threading
from pathlib import Path

from PySide6.QtWidgets import QApplication, QMessageBox

from crashlens import APP_NAME, buildinfo, install, license, update
from crashlens.core.settings import Settings
from crashlens.environment import build_environment
from crashlens.gui import gcguard, logo
from crashlens.gui import style as theme
from crashlens.gui.licence_dialog import ensure_licence
from crashlens.gui.main_window import MainWindow


def close_splash() -> None:
    """Close the 'CrashLens is starting' picture shown by the .exe while it unpacks."""
    with contextlib.suppress(Exception):  # pyi_splash only exists inside the built .exe
        import pyi_splash

        pyi_splash.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="crashlens-gui")
    parser.add_argument("--demo", action="store_true", help="use sample data")
    parser.add_argument("--dry-run", action="store_true", help="never run repairs for real")
    parser.add_argument("--selftest", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--installed-from", default="", help=argparse.SUPPRESS)
    # parse_known_args: a windowed app has no console to print usage errors to.
    args, _unknown = parser.parse_known_args(sys.argv[1:] if argv is None else argv)

    if args.selftest:
        return _selftest()
    app = QApplication.instance() or QApplication([sys.argv[0]])
    gcguard.install()  # collect garbage only on the GUI thread
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(logo.icon())
    update.cleanup_old()  # remove the previous .exe left behind by an update
    try:
        env = build_environment(demo=args.demo, dry_run=args.dry_run)
        settings = Settings.load(env.settings_path)
        theme.apply(app, settings)
        if not args.demo and _install_or_handover(settings, env, args.installed_from):
            return 0  # the installed copy has been started; this one closes
        if license.needs_licence(update.can_self_update(), args.demo):
            close_splash()
            mode = ensure_licence(settings, env.settings_path)
            if not mode:
                return 0  # no licence and the trial is over (or they chose Quit)
            settings.licence_mode = mode
        window = MainWindow(env, settings)
    except Exception as exc:  # show the problem instead of closing silently
        close_splash()
        QMessageBox.critical(
            None,
            APP_NAME,
            f"CrashLens could not start.\n\n{type(exc).__name__}: {exc}\n\n"
            "Please send a screenshot of this message.",
        )
        return 1
    # Follow Windows when it switches between light and dark (Qt 6.5+).
    with contextlib.suppress(AttributeError):
        app.styleHints().colorSchemeChanged.connect(
            lambda *_: window.apply_look() if window.settings.theme == "system" else None
        )
    window.show()
    close_splash()
    return app.exec()


def _install_or_handover(settings, env, installed_from: str) -> bool:
    """Keep exactly one copy, in the install folder. True = this process should quit."""
    exe = update.current_exe()
    action = install.decide(exe)
    if action == "none":
        if exe is not None and install.is_installed_copy(exe):
            install.record_build()
            if installed_from:  # remove the downloaded copy we came from
                threading.Thread(
                    target=install.remove_old_copy, args=(Path(installed_from),), daemon=True
                ).start()
        return False
    target = install.installed_exe()
    if action == "handover":  # a newer (or the same) build is installed: use that one
        install.launch(target, "--installed-from", str(exe))
        return True
    # action == "install"
    if not buildinfo.IS_DEV and not _ask_install(settings, env):
        return False
    close_splash()
    try:
        target = install.install(exe)
    except install.InstallError as exc:
        QMessageBox.warning(None, APP_NAME, str(exc))
        return False
    install.launch(target, "--installed-from", str(exe))
    return True


def _ask_install(settings, env) -> bool:
    if settings.install_declined:
        return False
    close_splash()
    box = QMessageBox()
    box.setWindowTitle(APP_NAME)
    box.setIcon(QMessageBox.Icon.Question)
    box.setText("Install CrashLens on this PC?")
    box.setInformativeText(
        "CrashLens will be added to your Start menu and Desktop and will keep itself up "
        "to date. The file you downloaded is then removed, so there is only one copy."
    )
    yes = box.addButton("Install", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("Just run it", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(yes)
    box.exec()
    if box.clickedButton() is yes:
        return True
    settings.install_declined = True
    settings.save(env.settings_path)
    return False


def _selftest() -> int:
    """Open the window offscreen, run a demo check, close. Used by the .exe build."""
    if update.current_exe() is not None and buildinfo.CHANNEL not in buildinfo.EXE_NAME:
        return 3  # a built .exe that doesn't know its edition/build would never update
    import tempfile
    from pathlib import Path

    from PySide6.QtCore import QTimer

    app = QApplication.instance() or QApplication([sys.argv[0]])
    gcguard.install()  # collect garbage only on the GUI thread
    tmp = Path(tempfile.mkdtemp(prefix="crashlens-selftest-"))
    env = build_environment(
        demo=True, audit_path=tmp / "audit.log", settings_path=tmp / "settings.json"
    )
    settings = Settings(welcomed=True, auto_update=False)
    theme.apply(app, settings)
    window = MainWindow(env, settings)
    window.show()
    close_splash()
    result = {"code": 1}

    def done(report) -> None:
        result["code"] = 0 if report.findings and window.cards else 3
        app.quit()

    window.scan_completed.connect(done)
    QTimer.singleShot(0, window.start_scan)
    QTimer.singleShot(60000, app.quit)
    app.exec()
    return result["code"]


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
