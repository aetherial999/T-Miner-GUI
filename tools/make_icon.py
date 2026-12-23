"""Генерация assets/icon.ico и icon.png без внешних библиотек."""

from __future__ import annotations

import os
import struct
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"


def main() -> int:
    sys.path.insert(0, str(ROOT))
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication, QImage

    from gui.icons import app_icon

    app = QGuiApplication([])  # noqa: F841 - нужен для QPixmap/QImage
    icon = app_icon()
    ASSETS.mkdir(parents=True, exist_ok=True)

    sizes = [16, 24, 32, 48, 64, 128, 256]
    png_data: dict[int, bytes] = {}
    with tempfile.TemporaryDirectory() as temp_dir:
        temp = Path(temp_dir)
        for size in sizes:
            pixmap = icon.pixmap(size, size)
            image: QImage = pixmap.toImage().scaled(
                size,
                size,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            file_path = temp / f"{size}.png"
            image.save(str(file_path), "PNG")
            png_data[size] = file_path.read_bytes()
            if size == 256:
                (ASSETS / "icon.png").write_bytes(png_data[size])

    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries = bytearray()
    for size in sizes:
        data = png_data[size]
        width = 0 if size >= 256 else size
        height = width
        entries += struct.pack("<BBBBHHII", width, height, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    ico = bytes(header) + bytes(entries) + b"".join(png_data[size] for size in sizes)
    (ASSETS / "icon.ico").write_bytes(ico)
    print(f"Готово: {ASSETS / 'icon.ico'} ({len(ico)} байт)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
