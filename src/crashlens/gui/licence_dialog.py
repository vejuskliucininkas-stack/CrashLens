"""Asks for the licence key the first time CrashLens opens (it's a paid app)."""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLineEdit, QVBoxLayout

from crashlens import APP_NAME, license, update
from crashlens.gui.dialogs import button, label


class LicenceDialog(QDialog):
    def __init__(self, settings, settings_path, parent=None, activate=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.settings_path = settings_path
        self._activate = activate or license.activate
        self.continued_offline = False
        self.setWindowTitle(f"{APP_NAME} – licence")
        self.setModal(True)
        self.setMinimumWidth(520)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 26, 28, 24)
        lay.setSpacing(12)
        lay.addWidget(label("Enter your licence key", "H2"))
        lay.addWidget(
            label(
                "CrashLens is a paid app. After buying it at <b>codestore.lt</b> you get a "
                "licence key by email. Paste it here once - it works on up to 3 PCs.",
                "Muted",
            )
        )
        self.key = QLineEdit(settings.license_key)
        self.key.setPlaceholderText("CL-XXXX-XXXX-XXXX-XXXX")
        self.key.setMaxLength(40)
        self.key.returnPressed.connect(self.try_activate)
        lay.addWidget(self.key)
        self.status = label("", "Small")
        self.status.setVisible(False)
        lay.addWidget(self.status)

        row = QHBoxLayout()
        self.activate_button = button("Activate", "Primary")
        self.activate_button.setDefault(True)
        self.activate_button.clicked.connect(self.try_activate)
        row.addWidget(self.activate_button)
        buy = button("Buy CrashLens – 3,99 €")
        buy.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(license.BUY_URL)))
        row.addWidget(buy)
        row.addStretch(1)
        lay.addLayout(row)

        row = QHBoxLayout()
        lost = button("Lost your key?", "Link")
        lost.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(license.RECOVER_URL)))
        row.addWidget(lost)
        row.addStretch(1)
        self.offline_button = button("Continue for now")
        self.offline_button.setVisible(False)
        self.offline_button.clicked.connect(self._continue_offline)
        row.addWidget(self.offline_button)
        quit_button = button("Quit")
        quit_button.clicked.connect(self.reject)
        row.addWidget(quit_button)
        lay.addLayout(row)

    def _say(self, text: str, error: bool = True) -> None:
        self.status.setText(text)
        self.status.setStyleSheet("color: #dc2626;" if error else "")
        self.status.setVisible(True)

    def try_activate(self) -> None:
        self.activate_button.setEnabled(False)
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = self._activate(self.key.text())
        finally:
            QGuiApplication.restoreOverrideCursor()
            self.activate_button.setEnabled(True)
        if result.ok:
            self.settings.license_key = license.normalize(self.key.text())
            self.settings.license_ok = True
            self.settings.save(self.settings_path)
            update.set_license_key(self.settings.license_key)
            self.accept()
            return
        self._say(result.message)
        if not result.reachable:
            left = license.grace_left(self.settings.first_start)
            if left > 0:
                self.offline_button.setText(f"Continue for now ({left} days left)")
                self.offline_button.setVisible(True)

    def _continue_offline(self) -> None:
        self.continued_offline = True
        self.accept()


def ensure_licence(settings, settings_path, activate=None, ask=None) -> bool:
    """True when CrashLens may open: the key is active, or the person activates it now."""
    if not settings.first_start:
        settings.first_start = date.today().isoformat()
        settings.save(settings_path)
    update.set_license_key(settings.license_key)
    if settings.license_ok and license.normalize(settings.license_key):
        return True
    dialog = LicenceDialog(settings, settings_path, activate=activate)
    return (ask or (lambda d: d.exec()))(dialog) == QDialog.DialogCode.Accepted
