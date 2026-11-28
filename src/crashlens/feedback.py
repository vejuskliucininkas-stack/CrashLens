"""Reviews and problem reports, sent from the app to the owner's Google Form.

* Nothing is sent unless the person presses Send.
* Technical details are optional and have personal details removed first.
* If the PC is offline the report waits in an outbox and is sent next time.
* Only HTTPS to docs.google.com is used.
"""

from __future__ import annotations

import csv
import io
import json
import platform
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from crashlens import __version__, buildinfo, feedback_config

KINDS = ("problem", "review")
MAX_MESSAGE = 5000
MAX_DETAILS = 25000
TIMEOUT = 20
FORM_HOST = "docs.google.com"

Poster = Callable[[str, dict[str, str]], None]


class FeedbackError(Exception):
    """Explained in plain words."""


@dataclass
class Feedback:
    kind: str  # "problem" or "review"
    message: str
    rating: int = 0  # 1-5 stars for reviews, 0 = none
    email: str = ""  # optional, only if they want an answer
    details: str = ""  # optional, already redacted
    version: str = field(default_factory=lambda: _version_line())
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    created: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def validated(self) -> Feedback:
        if self.kind not in KINDS:
            raise FeedbackError("Choose 'Report a problem' or 'Leave a review'.")
        message = (self.message or "").strip()
        if self.kind == "problem" and len(message) < 3:
            raise FeedbackError("Please write a few words about the problem.")
        rating = int(self.rating or 0)
        if self.kind == "review" and not 1 <= rating <= 5:
            raise FeedbackError("Please choose how many stars to give.")
        email = (self.email or "").strip()
        if email and ("@" not in email or " " in email or len(email) > 200):
            raise FeedbackError("That email address doesn't look right.")
        return Feedback(
            kind=self.kind,
            message=message[:MAX_MESSAGE],
            rating=max(0, min(rating, 5)),
            email=email,
            details=(self.details or "")[:MAX_DETAILS],
            version=self.version[:200],
            id=self.id,
            created=self.created,
        )

    def form_fields(self) -> dict[str, str]:
        entries = feedback_config.ENTRIES
        values = {
            "kind": "Problem" if self.kind == "problem" else "Review",
            "rating": str(self.rating) if self.rating else "",
            "message": self.message,
            "email": self.email,
            "version": f"{self.version} | id {self.id}",
            "details": self.details,
        }
        return {entries[k]: v for k, v in values.items() if entries.get(k)}


def _version_line() -> str:
    edition = {"dev": "Dev", "stable": "public"}.get(buildinfo.CHANNEL, "source")
    return (
        f"CrashLens {buildinfo.version_text(__version__)} {edition} | "
        f"{platform.system()} {platform.release()} {platform.version()}".strip()
    )


def is_configured() -> bool:
    return bool(feedback_config.FORM_URL) and all(feedback_config.ENTRIES.values())


def _check_url(url: str) -> None:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or (parts.hostname or "").lower() != FORM_HOST:
        raise FeedbackError("Reports can only be sent to Google Forms.")


def post_form(url: str, fields: dict[str, str]) -> None:
    _check_url(url)
    body = urllib.parse.urlencode(fields).encode("utf-8")
    req = urllib.request.Request(  # noqa: S310 - https + host checked above
        url,
        data=body,
        headers={
            "User-Agent": "CrashLens-feedback",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310
            if resp.status >= 400:
                raise FeedbackError(f"The report service answered with an error ({resp.status}).")
    except urllib.error.HTTPError as exc:
        raise FeedbackError(f"The report service answered with an error ({exc.code}).") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise FeedbackError("Couldn't reach the internet.") from exc


def send(fb: Feedback, poster: Poster | None = None) -> None:
    if not is_configured():
        raise FeedbackError("Sending reports isn't set up in this version yet.")
    (poster or post_form)(feedback_config.FORM_URL, fb.validated().form_fields())


# ------------------------------------------------------------------ outbox (offline)


def save_to_outbox(fb: Feedback, outbox: Path) -> Path:
    outbox.mkdir(parents=True, exist_ok=True)
    path = outbox / f"{fb.id}.json"
    path.write_text(json.dumps(asdict(fb), indent=2), encoding="utf-8")
    return path


def pending(outbox: Path) -> list[Path]:
    return sorted(outbox.glob("*.json")) if outbox.is_dir() else []


def send_pending(outbox: Path, poster: Poster | None = None) -> int:
    """Try to send reports saved while offline. Returns how many were sent."""
    sent = 0
    for path in pending(outbox):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            fb = Feedback(**{k: raw[k] for k in Feedback.__dataclass_fields__ if k in raw})
            send(fb, poster)
        except FeedbackError:
            break  # still offline (or not set up): keep the rest for later
        except (OSError, ValueError, TypeError):
            path.unlink(missing_ok=True)  # damaged file - drop it
            continue
        path.unlink(missing_ok=True)
        sent += 1
    return sent


# ------------------------------------------------------------------ reading (Dev edition)


@dataclass
class Report:
    when: str
    kind: str
    rating: str
    message: str
    email: str
    version: str
    details: str


def fetch_csv(url: str) -> str:
    _check_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": "CrashLens-reports"})  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310
            return resp.read(5_000_000).decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise FeedbackError(f"Google answered with an error ({exc.code}).") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise FeedbackError("Couldn't reach the internet.") from exc


def parse_reports(text: str) -> list[Report]:
    """Rows of the answers sheet (exported as CSV), newest first.

    Columns are matched by their question titles, so their order doesn't matter."""
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return []
    head = [h.strip().lower() for h in rows[0]]

    def col(row: list[str], *names: str) -> str:
        for name in names:
            for i, h in enumerate(head):
                if h.startswith(name) and i < len(row):
                    return row[i].strip()
        return ""

    out = [
        Report(
            when=col(r, "timestamp", "time", "laiko"),
            kind=col(r, "type", "kind"),
            rating=col(r, "rating", "stars"),
            message=col(r, "message"),
            email=col(r, "email", "reply"),
            version=col(r, "app version", "version"),
            details=col(r, "details", "technical"),
        )
        for r in rows[1:]
        if any(c.strip() for c in r)
    ]
    out.reverse()
    return out


def fetch_reports(url: str, fetch: Callable[[str], str] | None = None) -> list[Report]:
    return parse_reports((fetch or fetch_csv)(url))
