"""Deterministic native launcher icon generator for OSPR (ADR 10).

Renders ``ospr/assets/OSPR LOGO.svg`` onto a high-contrast rounded badge using
``PySide6.QtSvg`` and packages multi-resolution ``ospr.ico`` (Windows),
``ospr.icns`` (macOS), and ``ospr-256.png`` (Linux) using only Python stdlib.
"""

from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen
from PySide6.QtSvg import QSvgRenderer

_REPO_ROOT: Path = Path(__file__).resolve().parent.parent
_SVG_SOURCE: Path = _REPO_ROOT / "ospr" / "assets" / "OSPR LOGO.svg"
_OUTPUT_DIR: Path = _REPO_ROOT / "packaging" / "icons"

_ICO_SIZES: tuple[int, ...] = (16, 24, 32, 48, 64, 128, 256)
_ICNS_ENTRIES: tuple[tuple[bytes, int], ...] = (
    (b"ic11", 32),  # 16x16@2x
    (b"ic12", 64),  # 32x32@2x
    (b"ic07", 128),  # 128x128
    (b"ic08", 256),  # 256x256
    (b"ic13", 256),  # 128x128@2x
    (b"ic09", 512),  # 512x512
    (b"ic14", 512),  # 256x256@2x
    (b"ic10", 1024),  # 512x512@2x
)


def render_icon_png(renderer: QSvgRenderer, size: int) -> bytes:
    """Render ``OSPR LOGO.svg`` on a crisp rounded icon badge as PNG bytes."""
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)

    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        inset: float = max(1.0, size * 0.05)
        badge_rect = QRectF(inset, inset, size - 2.0 * inset, size - 2.0 * inset)
        radius: float = badge_rect.width() * 0.22

        badge_path = QPainterPath()
        badge_path.addRoundedRect(badge_rect, radius, radius)

        painter.fillPath(badge_path, QColor("#f8fafc"))

        border_width: float = max(1.0, size * 0.03)
        pen = QPen(QColor("#1b365d"), border_width)
        painter.setPen(pen)
        painter.drawPath(badge_path)

        logo_pad: float = size * 0.14
        logo_rect = QRectF(
            logo_pad,
            logo_pad,
            size - 2.0 * logo_pad,
            size - 2.0 * logo_pad,
        )
        renderer.render(painter, logo_rect)
    finally:
        painter.end()

    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise RuntimeError(f"Failed to encode {size}x{size} icon PNG.")
    return bytes(buffer.data().data())


def build_ico_bytes(png_by_size: dict[int, bytes]) -> bytes:
    """Pack PNG-compressed frames into a standard multi-resolution Windows ICO."""
    sizes: list[int] = sorted(png_by_size.keys())
    header = struct.pack("<HHH", 0, 1, len(sizes))
    entries: list[bytes] = []
    payloads: list[bytes] = []
    offset: int = 6 + 16 * len(sizes)

    for size in sizes:
        png_bytes = png_by_size[size]
        dim_byte = 0 if size >= 256 else size
        entries.append(
            struct.pack(
                "<BBBBHHII",
                dim_byte,
                dim_byte,
                0,
                0,
                1,
                32,
                len(png_bytes),
                offset,
            )
        )
        payloads.append(png_bytes)
        offset += len(png_bytes)

    return header + b"".join(entries) + b"".join(payloads)


def build_icns_bytes(png_by_size: dict[int, bytes]) -> bytes:
    """Pack PNG chunks into an Apple ICNS container."""
    chunks: list[bytes] = []
    for chunk_type, size in _ICNS_ENTRIES:
        png_bytes = png_by_size[size]
        chunks.append(chunk_type + struct.pack(">I", 8 + len(png_bytes)) + png_bytes)
    body = b"".join(chunks)
    return b"icns" + struct.pack(">I", 8 + len(body)) + body


def main() -> int:
    """Generate ``ospr.ico``, ``ospr.icns``, and ``ospr-256.png``."""
    if not _SVG_SOURCE.is_file():
        print(f"Missing SVG logo source: {_SVG_SOURCE}", file=sys.stderr)
        return 1

    app = QGuiApplication.instance() or QGuiApplication([])
    _ = app

    renderer = QSvgRenderer(str(_SVG_SOURCE))
    if not renderer.isValid():
        print(f"Invalid SVG logo source: {_SVG_SOURCE}", file=sys.stderr)
        return 1

    all_sizes: set[int] = set(_ICO_SIZES) | {size for _, size in _ICNS_ENTRIES}
    png_by_size: dict[int, bytes] = {
        size: render_icon_png(renderer, size) for size in sorted(all_sizes)
    }

    _OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (_OUTPUT_DIR / "ospr.ico").write_bytes(
        build_ico_bytes({size: png_by_size[size] for size in _ICO_SIZES})
    )
    (_OUTPUT_DIR / "ospr.icns").write_bytes(build_icns_bytes(png_by_size))
    (_OUTPUT_DIR / "ospr-256.png").write_bytes(png_by_size[256])

    print(
        f"Generated icons in {_OUTPUT_DIR}: ospr.ico, ospr.icns, ospr-256.png",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
