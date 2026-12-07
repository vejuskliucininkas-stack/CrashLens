"""The licence screen: free 7-day trial, or a key bought at codestore.lt.

Shown when CrashLens opens without an active key (new users, and existing users
right after they update to the paid version). Entering a key turns the same app
into the full version - nothing new to download.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLineEdit, QVBoxLayout

from crashlens import APP_NAME, license, update
from crashlens.gui.dialogs import button, label

FULL = "full"
TRIAL = "trial"


class LicenceDialog(QDialog):
    """trial_days: None = don't offer the trial (e.g. 'Change licence key')."""

    def __init__(
        self, settings, settings_path, parent=None, activate=None, trial_days=None, offline=False
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.settings_path = settings_path
        self._activate = activate or license.activate
        self.outcome = ""
        self.setWindowTitle(f"{APP_NAME} – licence")
        self.setModal(True)
        self.setMinimumWidth(540)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 26, 28, 24)
        lay.setSpacing(12)
        if trial_days is None:
            title = "Enter your licence key"
            text = "Paste the licence key from your email. It works on up to 3 PCs."
        elif trial_days > 0:
            title = "CrashLens is now sold at codestore.lt"
            days = "1 more day" if trial_days == 1 else f"{trial_days} more days"
            text = (
                f"You can use every feature <b>free for {days}</b>. If you like it, buy the "
                "full version for <b>3,99 €</b> and enter your key here - nothing new to "
                "download, this app simply becomes the full version."
            )
        elif offline and not settings.trial_token:
            title = "Connect to the internet to start"
            text = (
                "The free trial starts online, so codestore.lt can count it. Connect to the "
                "internet and open CrashLens again - or enter your key if you've bought it."
            )
        else:
            title = "Your free trial has ended"
            text = (
                "Thanks for trying CrashLens! To keep using it, buy the full version for "
                "<b>3,99 €</b> at codestore.lt and enter your key here. Nothing new to "
                "download."
            )
        lay.addWidget(label(title, "H2"))
        lay.addWidget(label(text, "Muted"))
        if offline and trial_days:
            lay.addWidget(
                label(
                    "codestore.lt couldn't be reached, so the trial is counted on this PC.", "Small"
                )
            )

        self.trial_button = None
        if trial_days:
            self.trial_button = button(
                "Continue free trial"
                + (f" ({trial_days} days left)" if trial_days > 1 else " (last day)"),
                "Primary",
            )
            self.trial_button.clicked.connect(self._continue_trial)
            lay.addWidget(self.trial_button)

        lay.addWidget(label("Already bought it? Enter your key:", "Small"))
        self.key = QLineEdit(settings.license_key)
        self.key.setPlaceholderText("CL-XXXX-XXXX-XXXX-XXXX")
        self.key.setMaxLength(40)
        self.key.returnPressed.connect(self.try_activate)
        lay.addWidget(self.key)
        self.status = label("", "Small")
        self.status.setVisible(False)
        lay.addWidget(self.status)

        row = QHBoxLayout()
        self.activate_button = button("Activate", None if trial_days else "Primary")
        self.activate_button.clicked.connect(self.try_activate)
        row.addWidget(self.activate_button)
        buy = button("Buy full version – 3,99 €")
        buy.clicked.connect(self._buy)
        row.addWidget(buy)
        self.paid_button = button("I've paid – unlock")
        self.paid_button.setVisible(False)
        self.paid_button.clicked.connect(self.check_paid)
        row.addWidget(self.paid_button)
        row.addStretch(1)
        lay.addLayout(row)

        row = QHBoxLayout()
        lost = button("Lost your key?", "Link")
        lost.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(license.RECOVER_URL)))
        row.addWidget(lost)
        row.addStretch(1)
        quit_button = button("Close" if trial_days is None else "Quit")
        quit_button.clicked.connect(self.reject)
        row.addWidget(quit_button)
        lay.addLayout(row)
        (self.trial_button or self.activate_button).setDefault(True)

    def _say(self, text: str) -> None:
        self.status.setText(text)
        self.status.setStyleSheet("color: #dc2626;")
        self.status.setVisible(True)

    def _buy(self) -> None:
        QDesktopServices.openUrl(QUrl(license.buy_url()))
        self.paid_button.setVisible(True)
        self.status.setText(
            "Pay in the browser, then come back and press \u201cI've paid\u201d. "
            "No key to type - this PC unlocks by itself."
        )
        self.status.setStyleSheet("")
        self.status.setVisible(True)

    def check_paid(self, trial_check=None) -> bool:
        t = (trial_check or (lambda: license.trial(first_start=self.settings.first_start)))()
        if t.key:
            unlock(self.settings, self.settings_path, t.key, t.licence_token)
            self.outcome = FULL
            self.accept()
            return True
        self._say(
            "The payment hasn't arrived yet. Wait a moment and try again"
            + ("." if t.reachable else " (codestore.lt couldn't be reached).")
        )
        return False

    def _continue_trial(self) -> None:
        self.outcome = TRIAL
        self.accept()

    def try_activate(self) -> None:
        self.activate_button.setEnabled(False)
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = self._activate(self.key.text())
        finally:
            QGuiApplication.restoreOverrideCursor()
            self.activate_button.setEnabled(True)
        if result.ok:
            unlock(self.settings, self.settings_path, self.key.text(), result.token)
            self.outcome = FULL
            self.accept()
            return
        self._say(result.message)


def unlock(settings, settings_path, key: str, token: str = "") -> None:
    """Make this copy the full version (same app, no download)."""
    settings.license_key = license.normalize(key)
    settings.licence_token = token
    settings.license_ok = True
    settings.licence_mode = FULL
    settings.save(settings_path)
    update.set_license_key(settings.license_key)


def ensure_licence(
    settings, settings_path, activate=None, ask=None, check_trial=None, valid=None
) -> str:
    """'full', 'trial' (with settings.trial_days_left set) or '' (don't open CrashLens)."""
    today = license.safe_today(settings.last_seen)
    settings.last_seen = today.isoformat()
    if not settings.first_start:
        settings.first_start = today.isoformat()
    settings.save(settings_path)
    update.set_license_key(settings.license_key)
    is_valid = valid or license.licence_valid
    if is_valid(settings.license_key, settings.licence_token):
        return FULL
    if license.normalize(settings.license_key) and activate is None and valid is None:
        # A key without a (fresh) signed licence: renew it quietly when online.
        result = license.activate(settings.license_key)
        if result.ok:
            unlock(settings, settings_path, settings.license_key, result.token)
            return FULL
    t = (
        check_trial
        or (
            lambda: license.trial(
                first_start=settings.first_start, today=today, saved_token=settings.trial_token
            )
        )
    )()
    if t.token:
        settings.trial_token = t.token
        settings.save(settings_path)
    if t.key:  # bought from inside the app on this PC: unlock without asking
        unlock(settings, settings_path, t.key, t.licence_token)
        return FULL
    settings.trial_days_left = t.days_left
    # During the trial the screen shows once a day; the Home page has a banner too.
    if t.days_left > 0 and settings.trial_seen == today.isoformat() and ask is None:
        return TRIAL
    dialog = LicenceDialog(
        settings, settings_path, activate=activate, trial_days=t.days_left, offline=not t.reachable
    )
    accepted = (ask or (lambda d: d.exec()))(dialog) == QDialog.DialogCode.Accepted
    if not accepted:
        return ""
    if dialog.outcome == TRIAL:
        settings.trial_seen = today.isoformat()
        settings.save(settings_path)
    return dialog.outcome
