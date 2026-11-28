"""Draw the app icons from the logo code: crashlens.ico and crashlens-dev.ico.

QT_QPA_PLATFORM=offscreen python packaging/make_icons.py
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PIL import Image  # noqa: E402
from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from crashlens.gui import logo  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)


def image(size: int, dev: bool) -> Image.Image:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    logo.pixmap(size, dev).save(buf, "PNG")
    return Image.open(io.BytesIO(bytes(buf.data()))).convert("RGBA")


def main() -> None:
    _app = QGuiApplication.instance() or QGuiApplication([])
    for dev, name in ((False, "crashlens.ico"), (True, "crashlens-dev.ico")):
        frames = [image(s, dev) for s in SIZES]
        out = ROOT / "packaging" / name
        frames[-1].save(out, format="ICO", sizes=[(s, s) for s in SIZES], append_images=frames)
        print("wrote", out)


if __name__ == "__main__":
    main()
