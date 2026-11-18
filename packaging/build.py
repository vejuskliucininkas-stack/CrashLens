"""Build CrashLens.exe (single file, double-click to run) and crashlens-cli.exe.

Run from the repository root on Windows:
    pip install -e ".[gui,build]"
    python packaging/build.py
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

VERSION_TEMPLATE = """# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(filevers=({v}, 0), prodvers=({v}, 0), mask=0x3f, flags=0x0,
                    OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'CrashLens'),
      StringStruct('FileDescription', '{desc}'),
      StringStruct('FileVersion', '{dotted}'),
      StringStruct('InternalName', '{name}'),
      StringStruct('LegalCopyright', 'Copyright (c) 2026 CrashLens'),
      StringStruct('OriginalFilename', '{name}.exe'),
      StringStruct('ProductName', 'CrashLens'),
      StringStruct('ProductVersion', '{dotted}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def version_file(name: str, desc: str) -> str:
    from crashlens import __version__

    parts = [int(x) for x in re.findall(r"\d+", __version__)[:3]]
    parts += [0] * (3 - len(parts))
    out = ROOT / "build" / f"version-{name}.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        VERSION_TEMPLATE.format(
            v=", ".join(map(str, parts)),
            dotted=".".join(map(str, parts)) + ".0",
            name=name,
            desc=desc,
        ),
        encoding="utf-8",
    )
    return str(out)


COMMON = ["--noconfirm", "--clean", "--onefile", "--collect-submodules", "crashlens"]
BUILDS = [
    [
        "--windowed",
        "--name",
        "CrashLens",
        "--icon",
        "packaging/crashlens.ico",
        "--splash",
        "packaging/splash.png",
        "--version-file",
        "@version:CrashLens:CrashLens - PC doctor for Windows",
        "packaging/gui_entry.py",
    ],
    [
        "--console",
        "--name",
        "crashlens-cli",
        "--icon",
        "packaging/crashlens.ico",
        "--version-file",
        "@version:crashlens-cli:CrashLens command line",
        "--exclude-module",
        "PySide6",
        "packaging/cli_entry.py",
    ],
]


def main() -> int:
    for extra in BUILDS:
        extra = [
            version_file(*a.split(":", 2)[1:]) if a.startswith("@version:") else a for a in extra
        ]
        cmd = [sys.executable, "-m", "PyInstaller", *COMMON, *extra]
        print(">", " ".join(cmd), flush=True)
        if subprocess.run(cmd, cwd=ROOT, check=False).returncode != 0:
            return 1
    print("\nBuilt:\n  dist/CrashLens.exe\n  dist/crashlens-cli.exe")
    return 0


if __name__ == "__main__":
    sys.exit(main())
