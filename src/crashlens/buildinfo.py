"""Which edition of CrashLens this is: the public app or the Dev (test) app.

The .exe build writes ``crashlens/_build.py`` with the real values. Running from
source has no such file, so it counts as a "source" copy that never self-updates.
"""

from __future__ import annotations

import contextlib

CHANNEL = "source"  # "stable" (CrashLens), "dev" (CrashLens Dev) or "source"
BUILD = 0  # build number - higher is newer; compared when looking for updates
COMMIT = ""
NOTES = ""  # what changed in this build (the change description)
SIGNING_KEY = ""  # codestore.lt public key (base64), built in so fake answers are refused

# Written by packaging/build.py for each .exe; missing when running from source.
with contextlib.suppress(ImportError):
    from crashlens._build import (  # noqa: F401  # type: ignore
        BUILD,
        CHANNEL,
        COMMIT,
        NOTES,  # noqa: F401  # type: ignore
    )

IS_DEV = CHANNEL == "dev"
APP_NAME = "CrashLens Dev" if IS_DEV else "CrashLens"

# The shop: buying, licence checks, updates and downloads.
SHOP = "https://codestore.lt"
REPO = "vejuskliucininkas-stack/CrashLens"
RELEASE_TAG = {"stable": "latest", "dev": "dev"}
EXE_NAME = {"stable": "CrashLens.exe", "dev": "CrashLens-Dev.exe"}


def version_text(version: str) -> str:
    """'0.3.0 (build 42)' - what the app shows people."""
    return f"{version} (build {BUILD})" if BUILD else version
