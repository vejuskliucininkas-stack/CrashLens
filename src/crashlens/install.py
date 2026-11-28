"""Install CrashLens in one fixed place, so there is only ever one copy.

The downloaded .exe can live anywhere (Downloads, Desktop...). On first start it
copies itself to ``%LOCALAPPDATA%\\Programs\\<CrashLens | CrashLens Dev>``, adds
Start menu and Desktop shortcuts, starts the installed copy and closes. The
installed copy then removes the downloaded file it came from. Updates always
replace the installed copy in place.

If a newer (or the same) build is already installed, an old copy that is opened
just hands over to the installed one, which removes the old file.

Only CrashLens's own .exe files are ever removed: the name must look like
``CrashLens.exe`` / ``CrashLens-Dev.exe`` (optionally with " (2)" etc. added by a
browser) and the file must be a real program file of a plausible size.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from crashlens import buildinfo

BUILD_FILE = "build.txt"
OWN_EXE = re.compile(r"^crashlens(-dev)?( ?\(\d+\))?\.exe$", re.IGNORECASE)
MIN_EXE_BYTES = 5 * 1024 * 1024


def install_dir(channel: str = buildinfo.CHANNEL) -> Path | None:
    base = os.environ.get("LOCALAPPDATA")
    if not base or channel not in buildinfo.EXE_NAME:
        return None
    name = "CrashLens Dev" if channel == "dev" else "CrashLens"
    return Path(base) / "Programs" / name


def installed_exe(channel: str = buildinfo.CHANNEL) -> Path | None:
    folder = install_dir(channel)
    return folder / buildinfo.EXE_NAME[channel] if folder else None


def _same(a: Path, b: Path) -> bool:
    return os.path.normcase(str(a.resolve())) == os.path.normcase(str(b.resolve()))


def is_installed_copy(exe: Path, channel: str = buildinfo.CHANNEL) -> bool:
    target = installed_exe(channel)
    return target is not None and _same(exe.parent, target.parent)


def installed_build(channel: str = buildinfo.CHANNEL) -> int:
    folder = install_dir(channel)
    if folder is None:
        return 0
    try:
        return int((folder / BUILD_FILE).read_text(encoding="ascii").strip() or 0)
    except (OSError, ValueError):
        return 0


def record_build(channel: str = buildinfo.CHANNEL, build: int = buildinfo.BUILD) -> None:
    """The installed copy notes its build number (refreshed on every start)."""
    folder = install_dir(channel)
    if folder and build:
        with contextlib.suppress(OSError):
            (folder / BUILD_FILE).write_text(str(build), encoding="ascii")


def is_own_old_copy(path: Path, channel: str = buildinfo.CHANNEL) -> bool:  # noqa: ARG001
    """True only for a CrashLens .exe outside both editions' install folders."""
    try:
        return (
            path.is_file()
            and not path.is_symlink()
            and OWN_EXE.match(path.name) is not None
            and path.stat().st_size >= MIN_EXE_BYTES
            and path.read_bytes()[:2] == b"MZ"
            and not any(is_installed_copy(path, ch) for ch in buildinfo.EXE_NAME)
        )
    except OSError:
        return False


def remove_old_copy(path: Path, attempts: int = 20, wait: float = 0.5) -> bool:
    """Delete the downloaded copy we were installed from (it may still be closing)."""
    if not is_own_old_copy(path):
        return False
    for _ in range(attempts):
        try:
            path.unlink()
            return True
        except FileNotFoundError:
            return True
        except OSError:
            time.sleep(wait)
    return False


# ------------------------------------------------------------------ shortcuts


def _ps_quote(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def shortcut_script(target: Path, name: str) -> str:
    t = _ps_quote(str(target))
    n = _ps_quote(name + ".lnk")
    return f"""
$ws = New-Object -ComObject WScript.Shell
$places = @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop'))
foreach ($p in $places) {{
  if ($p) {{
    $s = $ws.CreateShortcut((Join-Path $p {n}))
    $s.TargetPath = {t}
    $s.WorkingDirectory = (Split-Path {t})
    $s.IconLocation = {t} + ',0'
    $s.Description = 'Finds out why your PC crashes and fixes it'
    $s.Save()
  }}
}}
""".strip()


def _run_hidden(argv: list[str]) -> None:  # pragma: no cover - Windows only
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.run(argv, creationflags=flags, timeout=30, check=False)  # noqa: S603


def make_shortcuts(target: Path, run: Callable[[list[str]], object] | None = None) -> None:
    from crashlens.update import encoded

    argv = [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-WindowStyle",
        "Hidden",
        "-EncodedCommand",
        encoded(shortcut_script(target, buildinfo.APP_NAME)),
    ]
    (run or _run_hidden)(argv)


# ------------------------------------------------------------------ install


class InstallError(Exception):
    pass


def install(
    source: Path,
    channel: str = buildinfo.CHANNEL,
    build: int = buildinfo.BUILD,
    run: Callable[[list[str]], object] | None = None,
) -> Path:
    """Copy this .exe into the install folder and add shortcuts. Returns the new path."""
    target = installed_exe(channel)
    if target is None:
        raise InstallError("There is no place to install CrashLens on this PC.")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".installing")
    try:
        shutil.copy2(source, tmp)
        tmp.replace(target)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise InstallError(
            "CrashLens couldn't be installed. If CrashLens is already open, close it and try again."
        ) from exc
    record_build(channel, build)
    # Shortcuts are a convenience; the installed copy works without them.
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        make_shortcuts(target, run)
    return target


def launch(exe: Path, *args: str, spawn: Callable[[list[str]], object] | None = None) -> None:
    argv = [str(exe), *args]
    if spawn:
        spawn(argv)
        return
    flags = 0  # pragma: no cover - Windows only
    for name in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP"):
        flags |= getattr(subprocess, name, 0)
    subprocess.Popen(argv, creationflags=flags, close_fds=True)  # noqa: S603


def decide(
    exe: Path | None,
    channel: str = buildinfo.CHANNEL,
    build: int = buildinfo.BUILD,
) -> str:
    """What to do at start-up.

    * "none"      - running from source, or this is already the installed copy
    * "handover"  - a newer or same build is installed: start it, close this one
    * "install"   - install this copy (it is newer, or nothing is installed yet)
    """
    if exe is None or channel not in buildinfo.EXE_NAME or install_dir(channel) is None:
        return "none"
    if is_installed_copy(exe, channel):
        return "none"
    target = installed_exe(channel)
    if target is not None and target.exists() and installed_build(channel) >= build:
        return "handover"
    return "install"
