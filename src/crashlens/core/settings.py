"""User settings, saved as a small JSON file. Bad or missing files fall back to defaults."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

THEMES = ("system", "light", "dark")
TEXT_SIZES = ("normal", "large", "xlarge")
LOOKBACK_CHOICES = (7, 30, 90, 365)


MAX_RESOLVED = 300


def _clean_resolved(value: object) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    items = [(str(k), str(v)) for k, v in value.items() if isinstance(k, str) and v]
    return dict(sorted(items, key=lambda kv: kv[1])[-MAX_RESOLVED:])


def _clean_reports_url(value: object) -> str:
    if isinstance(value, str) and value.startswith("https://docs.google.com/") and len(value) < 500:
        return value.strip()
    return ""


@dataclass
class Settings:
    theme: str = "system"  # "system" follows Windows' light/dark setting
    text_size: str = "normal"
    lookback_days: int = 30
    show_details: bool = False  # technical pages and details, for experts
    welcomed: bool = False  # the welcome screen was shown once
    # finding id -> ISO time it was marked as fixed (comes back if it happens again later)
    resolved: dict[str, str] = field(default_factory=dict)
    geometry: str = ""  # window size and position (Qt saveGeometry, base64)
    auto_update: bool = True  # look for a new version when CrashLens starts
    reports_url: str = ""  # Dev edition: link to the answers sheet as CSV (owner only)
    install_declined: bool = False  # said "Just run it" to installing
    license_key: str = ""  # bought at codestore.lt
    license_ok: bool = False  # the shop accepted the key on this PC
    first_start: str = ""  # YYYY-MM-DD, for the offline grace period
    trial_seen: str = ""  # YYYY-MM-DD the trial screen was last shown
    licence_token: str = ""  # signed by codestore.lt (the real proof of the licence)
    trial_token: str = ""  # signed trial answer, for offline use
    last_seen: str = ""  # latest date seen (turning the clock back doesn't help)
    trial_days_left: int = 0  # not saved meaningfully; refreshed at every start

    def validated(self) -> Settings:
        return Settings(
            welcomed=bool(self.welcomed),
            resolved=_clean_resolved(self.resolved),
            geometry=self.geometry if isinstance(self.geometry, str) else "",
            theme=self.theme if self.theme in THEMES else "system",
            text_size=self.text_size if self.text_size in TEXT_SIZES else "normal",
            lookback_days=(self.lookback_days if self.lookback_days in LOOKBACK_CHOICES else 30),
            show_details=bool(self.show_details),
            auto_update=bool(self.auto_update),
            reports_url=_clean_reports_url(self.reports_url),
            install_declined=bool(self.install_declined),
            license_key=str(self.license_key or "")[:40],
            license_ok=bool(self.license_ok),
            first_start=str(self.first_start or "")[:10],
            trial_seen=str(self.trial_seen or "")[:10],
            licence_token=str(self.licence_token or "")[:2000],
            trial_token=str(self.trial_token or "")[:2000],
            last_seen=str(self.last_seen or "")[:10],
            trial_days_left=max(0, min(int(self.trial_days_left or 0), 30)),
        )

    @classmethod
    def load(cls, path: Path | None) -> Settings:
        if path is None or not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        if not isinstance(raw, dict):
            return cls()
        known = {f.name for f in fields(cls)}
        try:
            return cls(**{k: v for k, v in raw.items() if k in known}).validated()
        except TypeError:
            return cls()

    def save(self, path: Path | None) -> bool:
        if path is None:
            return False
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps(asdict(self.validated()), indent=2), encoding="utf-8")
            tmp.replace(path)
            return True
        except OSError:
            return False
