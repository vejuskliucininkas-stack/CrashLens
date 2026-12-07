"""The licence key: CrashLens is paid, so the app needs a key bought at codestore.lt.

* The key is activated once at codestore.lt/api/license.php (up to 3 PCs per key).
* If codestore.lt can't be reached, the app still runs for a short grace period,
  so a buyer is never locked out by a network problem. Only an explicit "this key
  is not valid" from the shop stops it.
* The PC is identified by a hash of Windows' machine id, never by anything personal.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime

from crashlens import buildinfo

KEY_RE = re.compile(r"^CL-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}$")
GRACE_DAYS = 7
TRIAL_DAYS = 7
TIMEOUT = 15
BUY_URL = f"{buildinfo.SHOP}/buy.php"
RECOVER_URL = f"{buildinfo.SHOP}/recover.php"
ADMIN_URL = f"{buildinfo.SHOP}/admin/"
OFFLINE = "Couldn't reach codestore.lt. Check your internet connection."


def normalize(key: str) -> str:
    """'cl-abcd efgh ijkl mnop' -> 'CL-ABCD-EFGH-IJKL-MNOP' ('' if it can't be a key)."""
    raw = re.sub(r"[^A-Za-z0-9]", "", key or "").upper()
    if raw.startswith("CL"):
        raw = raw[2:]
    if len(raw) != 16:
        return ""
    k = "CL-" + "-".join(raw[i : i + 4] for i in range(0, 16, 4))
    return k if KEY_RE.match(k) else ""


def masked(key: str) -> str:
    """For showing in the app: CL-ABCD-••••-••••-MNOP."""
    k = normalize(key)
    return f"{k[:7]}-••••-••••-{k[-4:]}" if k else ""


def machine_id() -> str:
    """A stable, anonymous id for this PC (hash of Windows' MachineGuid)."""
    raw = ""
    if sys.platform == "win32":  # pragma: no cover - Windows only
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Cryptography",
                0,
                winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
            ) as k:
                raw = str(winreg.QueryValueEx(k, "MachineGuid")[0])
        except OSError:
            raw = ""
    if not raw:
        raw = f"node-{uuid.getnode():x}"
    return hashlib.sha256(("crashlens:" + raw).encode()).hexdigest()[:32]


@dataclass(frozen=True)
class Result:
    ok: bool
    message: str
    reachable: bool = True  # False: couldn't ask the shop (network problem)
    token: str = ""  # signed by codestore.lt; proves the licence on this PC


# ------------------------------------------------------------------ signed answers


def _b64url(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def read_token(
    token: str, kind: str, machine: str, public_key: str | None = None, now: float | None = None
) -> dict | None:
    """The payload of a token signed by codestore.lt, or None if it is fake,
    for another PC, of another kind or expired."""
    key_b64 = buildinfo.SIGNING_KEY if public_key is None else public_key
    if not key_b64 or not token or token.count(".") != 1:
        return None
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        body, sig = token.split(".")
        payload = _b64url(body)
        Ed25519PublicKey.from_public_bytes(base64.b64decode(key_b64)).verify(_b64url(sig), payload)
        data = json.loads(payload.decode("utf-8"))
    except (ImportError, InvalidSignature, ValueError, TypeError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or data.get("t") != kind or data.get("machine") != machine:
        return None
    if float(data.get("exp", 0)) < (now if now is not None else time.time()):
        return None
    return data


def signing_enabled() -> bool:
    return bool(buildinfo.SIGNING_KEY)


Poster = Callable[[str, bytes], tuple[int, bytes]]


def _post(url: str, body: bytes, key: str = "") -> tuple[int, bytes]:
    headers = {"Content-Type": "application/json", "User-Agent": "CrashLens-licence"}
    if key:
        headers["X-License-Key"] = key
    req = urllib.request.Request(url, data=body, headers=headers)  # noqa: S310 - fixed https URL
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310
            return resp.status, resp.read(65536)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(65536)


def activate(key: str, machine: str | None = None, post: Poster | None = None) -> Result:
    k = normalize(key)
    if not k:
        return Result(
            False, "That doesn't look like a licence key. It looks like CL-XXXX-XXXX-XXXX-XXXX."
        )
    body = json.dumps({"key": k, "machine": machine or machine_id()}).encode()
    try:
        code, raw = (post or _post)(f"{buildinfo.SHOP}/api/license.php", body)
    except (OSError, urllib.error.URLError):
        return Result(False, OFFLINE, False)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        data = {}
    if code >= 500 or not isinstance(data, dict):
        return Result(False, "The licence server is busy. Try again in a minute.", False)
    message = str(data.get("message") or ("Activated." if code == 200 else "Not accepted."))[:300]
    ok = bool(data.get("ok")) and code == 200
    token = str(data.get("token", ""))
    if ok and signing_enabled() and not read_token(token, "licence", machine or machine_id()):
        return Result(False, "The licence answer couldn't be verified. Try again later.", False)
    return Result(ok, message, token=token)


def needs_licence(frozen_edition: bool, demo: bool) -> bool:
    """Only the real .exe editions need a key; source copies and demo mode don't."""
    return frozen_edition and not demo


def grace_left(first_start: str, today: date | None = None) -> int:
    """Days left to use CrashLens while codestore.lt can't be reached."""
    today = today or date.today()
    try:
        start = datetime.strptime(first_start, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return GRACE_DAYS
    return max(0, GRACE_DAYS - (today - start).days)


@dataclass(frozen=True)
class Trial:
    days_left: int
    reachable: bool = True
    key: str = ""  # set when this PC already bought the full version (from inside the app)
    token: str = ""  # signed trial answer (kept for offline use)
    licence_token: str = ""  # signed licence answer when key is set


def buy_url(machine: str | None = None) -> str:
    """The buy page, carrying this PC's anonymous id so the purchase unlocks it by itself."""
    return f"{BUY_URL}?m={machine or machine_id()}"


def days_until(until: str, today: date) -> int:
    try:
        end = datetime.strptime(until, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return 0
    return max(0, min(TRIAL_DAYS, (end - today).days))


def trial(
    machine: str | None = None,
    post: Poster | None = None,
    first_start: str = "",
    today: date | None = None,
    saved_token: str = "",
) -> Trial:
    """Free trial days left on this PC. Counted by codestore.lt, so reinstalling
    doesn't restart it. Offline, a trial answer saved earlier (signed by the
    server) is used; without one the trial needs the internet to start."""
    machine = machine or machine_id()
    today = today or date.today()
    body = json.dumps({"machine": machine}).encode()
    try:
        code, raw = (post or _post)(f"{buildinfo.SHOP}/api/trial.php", body)
        data = json.loads(raw.decode("utf-8"))
        if code == 200 and isinstance(data, dict) and "days_left" in data:
            token = str(data.get("token", ""))
            key = normalize(str(data.get("key", "")))
            lic_token = str(data.get("licence_token", ""))
            if signing_enabled():
                signed = read_token(token, "trial", machine)
                if not signed:
                    raise ValueError("unsigned trial answer")
                days = days_until(str(signed.get("until", "")), today)
                if key and not read_token(lic_token, "licence", machine):
                    key, lic_token = "", ""
            else:
                days = max(0, min(TRIAL_DAYS, int(data["days_left"])))
            return Trial(days, key=key, token=token, licence_token=lic_token)
    except (OSError, urllib.error.URLError, ValueError, UnicodeDecodeError, TypeError):
        pass
    if signing_enabled():
        signed = read_token(saved_token, "trial", machine)
        days = days_until(str(signed.get("until", "")), today) if signed else 0
        return Trial(days, reachable=False, token=saved_token if signed else "")
    return Trial(grace_left(first_start, today), reachable=False)


def licence_valid(key: str, token: str, machine: str | None = None) -> bool:
    """True when this copy may run as the full version. With signing on, only a
    token signed by codestore.lt for this PC counts - editing settings won't do."""
    if not normalize(key):
        return False
    if not signing_enabled():
        return True
    data = read_token(token, "licence", machine or machine_id())
    return bool(data) and normalize(str(data.get("key", ""))) == normalize(key)


def safe_today(last_seen: str, today: date | None = None) -> date:
    """Today, but never earlier than a day already seen (turning the clock back
    doesn't bring back trial days)."""
    today = today or date.today()
    try:
        seen = datetime.strptime(last_seen, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return today
    return max(today, seen)


def admin(owner_key: str, action: str, post=None, **fields) -> dict:
    """Owner tools at codestore.lt (needs the owner licence key)."""
    body = json.dumps({"action": action, **fields}).encode()
    try:
        if post:
            code, raw = post(f"{buildinfo.SHOP}/api/admin.php", body)
        else:
            code, raw = _post(f"{buildinfo.SHOP}/api/admin.php", body, normalize(owner_key))
        data = json.loads(raw.decode("utf-8"))
    except (OSError, urllib.error.URLError, ValueError, UnicodeDecodeError):
        return {
            "ok": False,
            "message": "Couldn't reach codestore.lt. Check your internet connection.",
        }
    if not isinstance(data, dict):
        return {"ok": False, "message": "Unexpected answer from codestore.lt."}
    if code == 403:
        data.setdefault("message", "This needs your owner licence key.")
    data.setdefault("ok", code == 200)
    return data
