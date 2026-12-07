"""Self-update from GitHub Releases.

There are two editions, each with its own release:

* **CrashLens** (channel ``stable``) - release ``latest``. It only changes when the
  owner runs the "Publish to everyone" workflow.
* **CrashLens Dev** (channel ``dev``) - release ``dev``. Every change pushed to the
  main branch lands here first, for testing.

Each release carries a small ``version.json`` next to the .exe::

    {"channel": "stable", "version": "0.3.0", "build": 57, "commit": "abc1234",
     "asset": "CrashLens.exe", "sha256": "<64 hex>", "size": 52345678,
     "notes": "What's new ...", "date": "2026-11-28"}

Safety: updates are only fetched over HTTPS from GitHub, the downloaded file must
match the size and SHA-256 published in version.json, nothing is installed until
the person clicks "Update now", and the old .exe is kept until the new one has
replaced it (and put back if replacing fails).
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from crashlens import buildinfo

ALLOWED_HOSTS = (
    "codestore.lt",
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
)
MAX_FEED_BYTES = 64 * 1024
MAX_EXE_BYTES = 400 * 1024 * 1024
TIMEOUT = 20
CHUNK = 256 * 1024

Progress = Callable[[int, int], None]  # (bytes done, bytes total)


class UpdateError(Exception):
    """Something went wrong; the message is written for people, not programmers."""


@dataclass(frozen=True)
class UpdateInfo:
    channel: str
    version: str
    build: int
    asset: str
    sha256: str
    size: int
    commit: str = ""
    notes: str = ""
    date: str = ""

    @property
    def url(self) -> str:
        # Downloads go through codestore.lt, which checks the licence key first.
        return f"{buildinfo.SHOP}/download.php?channel={self.channel}"

    @property
    def label(self) -> str:
        return f"{self.version} (build {self.build})"


def feed_url(channel: str) -> str:
    return f"{buildinfo.SHOP}/api/update.php?channel={channel}"


def page_url(channel: str) -> str:  # noqa: ARG001 - one shop page for both editions
    return buildinfo.SHOP


_license_key = ""


def set_license_key(key: str) -> None:
    """The licence key sent with update checks and downloads (never in the URL)."""
    global _license_key
    _license_key = key or ""


def parse(data: object, channel: str) -> UpdateInfo:
    """Check a version.json strictly; anything odd is refused."""
    if not isinstance(data, dict):
        raise UpdateError("The update information was not readable.")
    try:
        info = UpdateInfo(
            channel=str(data["channel"]),
            version=str(data["version"])[:40],
            build=int(data["build"]),
            asset=str(data["asset"]),
            sha256=str(data["sha256"]).lower(),
            size=int(data["size"]),
            commit=str(data.get("commit", ""))[:40],
            notes=str(data.get("notes", ""))[:4000],
            date=str(data.get("date", ""))[:40],
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise UpdateError("The update information was incomplete.") from exc
    if info.channel != channel:
        raise UpdateError("The update is for a different edition of CrashLens.")
    if info.asset != buildinfo.EXE_NAME[channel]:
        raise UpdateError("The update file has an unexpected name.")
    if not re.fullmatch(r"[0-9a-f]{64}", info.sha256):
        raise UpdateError("The update has no valid checksum.")
    if not 0 < info.size <= MAX_EXE_BYTES or info.build <= 0:
        raise UpdateError("The update information was not valid.")
    return info


# ----------------------------------------------------------------- network


def _check_url(url: str) -> None:
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or host not in ALLOWED_HOSTS:
        raise UpdateError("Updates are only downloaded from GitHub.")


class _SafeRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401 - urllib API
        _check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url: str):
    _check_url(url)
    opener = urllib.request.build_opener(_SafeRedirects())
    headers = {"User-Agent": "CrashLens-updater"}
    if _license_key:
        headers["X-License-Key"] = _license_key
    req = urllib.request.Request(url, headers=headers)  # noqa: S310
    try:
        return opener.open(req, timeout=TIMEOUT)  # noqa: S310 - https + host checked above
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateError("No published version was found yet.") from exc
        if exc.code == 403:
            raise UpdateError(
                "Your licence key wasn't accepted for updates. Check it in Settings."
            ) from exc
        raise UpdateError(f"The update server answered with an error ({exc.code}).") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise UpdateError("Couldn't reach the internet. Check your connection.") from exc


def fetch_bytes(url: str, limit: int = MAX_FEED_BYTES) -> bytes:
    with _open(url) as resp:
        data = resp.read(limit + 1)
    if len(data) > limit:
        raise UpdateError("The update information was too large.")
    return data


def stream(url: str) -> Iterator[bytes]:
    with _open(url) as resp:
        while chunk := resp.read(CHUNK):
            yield chunk


# ----------------------------------------------------------------- check / download


def latest(channel: str, fetch: Callable[[str], bytes] = fetch_bytes) -> UpdateInfo:
    try:
        data = json.loads(fetch(feed_url(channel)).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise UpdateError("The update information was not readable.") from exc
    return parse(data, channel)


def check(
    channel: str = buildinfo.CHANNEL,
    current_build: int = buildinfo.BUILD,
    fetch: Callable[[str], bytes] = fetch_bytes,
) -> UpdateInfo | None:
    """The newer version for this edition, or None when this copy is up to date."""
    if channel not in buildinfo.RELEASE_TAG:
        return None  # running from source: updated with git instead
    info = latest(channel, fetch)
    return info if info.build > current_build else None


def download(
    info: UpdateInfo,
    dest_dir: Path,
    progress: Progress | None = None,
    chunks: Callable[[str], Iterator[bytes]] = stream,
) -> Path:
    """Download and verify the new .exe; returns its path (``<name>.new``)."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    part = dest_dir / (info.asset + ".download")
    done = 0
    digest = hashlib.sha256()
    try:
        with part.open("wb") as fh:
            for chunk in chunks(info.url):
                done += len(chunk)
                if done > info.size:
                    raise UpdateError("The download was bigger than expected.")
                digest.update(chunk)
                fh.write(chunk)
                if progress:
                    progress(done, info.size)
        if done != info.size:
            raise UpdateError("The download was cut short. Please try again.")
        if digest.hexdigest() != info.sha256:
            raise UpdateError("The downloaded file didn't pass the safety check.")
        final = dest_dir / (info.asset + ".new")
        part.replace(final)
        return final
    except BaseException:
        part.unlink(missing_ok=True)
        raise


# ----------------------------------------------------------------- install


def current_exe() -> Path | None:
    """The running .exe, or None when running from source."""
    if getattr(sys, "frozen", False) and sys.platform == "win32":
        return Path(sys.executable).resolve()
    return None


def can_self_update() -> bool:
    return buildinfo.CHANNEL in buildinfo.RELEASE_TAG and current_exe() is not None


def folder_is_writable(folder: Path) -> bool:
    try:
        fd, name = tempfile.mkstemp(prefix=".crashlens-write-test-", dir=folder)
    except OSError:
        return False
    os.close(fd)
    Path(name).unlink(missing_ok=True)
    return True


def _ps_quote(path: Path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def install_script(pid: int, new_exe: Path, target: Path) -> str:
    """PowerShell that waits for CrashLens to close, swaps in the new .exe and starts it.

    The old .exe is renamed to ``.old`` first and put back if the swap fails; the
    new CrashLens deletes ``.old`` when it starts (see cleanup_old)."""
    new, cur, old = _ps_quote(new_exe), _ps_quote(target), _ps_quote(Path(str(target) + ".old"))
    return f"""
$ErrorActionPreference = 'Stop'
try {{ Wait-Process -Id {int(pid)} -Timeout 60 }} catch {{ }}
$ok = $false
for ($i = 0; $i -lt 20 -and -not $ok; $i++) {{
  try {{
    if (Test-Path -LiteralPath {old}) {{ Remove-Item -LiteralPath {old} -Force }}
    Move-Item -LiteralPath {cur} -Destination {old} -Force
    try {{ Move-Item -LiteralPath {new} -Destination {cur} -Force; $ok = $true }}
    catch {{ Move-Item -LiteralPath {old} -Destination {cur} -Force; throw }}
  }} catch {{ Start-Sleep -Milliseconds 500 }}
}}
Start-Process -FilePath {cur}
""".strip()


def encoded(script: str) -> str:
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def start_install(
    new_exe: Path,
    target: Path,
    pid: int | None = None,
    spawn: Callable[[list[str]], object] | None = None,
) -> list[str]:
    """Start the hidden helper that finishes the update after CrashLens closes.

    The caller must quit the app right after this returns."""
    argv = [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-WindowStyle",
        "Hidden",
        "-EncodedCommand",
        encoded(install_script(os.getpid() if pid is None else pid, new_exe, target)),
    ]
    (spawn or _spawn_detached)(argv)
    return argv


def _spawn_detached(argv: list[str]) -> None:  # pragma: no cover - Windows only
    flags = 0
    for name in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP", "CREATE_NO_WINDOW"):
        flags |= getattr(subprocess, name, 0)
    subprocess.Popen(argv, creationflags=flags, close_fds=True)  # noqa: S603 - fixed argv


def cleanup_old(target: Path | None = None) -> None:
    """Remove the previous .exe left behind by an update (our own file only)."""
    target = target or current_exe()
    if target is None:
        return
    leftovers = {Path(str(target) + ".old"), target.with_name(target.name + ".new")}
    if buildinfo.CHANNEL in buildinfo.EXE_NAME:
        leftovers.add(target.with_name(buildinfo.EXE_NAME[buildinfo.CHANNEL] + ".new"))
    for leftover in leftovers:
        with contextlib.suppress(OSError):
            leftover.unlink(missing_ok=True)
