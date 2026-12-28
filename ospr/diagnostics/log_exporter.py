"""Atomic, redacted ZIP support-bundle exporter for OSPR (ADR 11)."""

from __future__ import annotations

import os
import stat
import tempfile
import zipfile
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from ospr.diagnostics.logging_setup import (
    CRASH_LOG_FILENAME,
    LOG_BACKUP_COUNT,
    LOG_FILENAME,
    MAX_LOG_FIELD_CHARS,
    MAX_LOG_FILE_BYTES,
    redact_text,
)
from ospr.version import BuildInfo, get_build_info

if TYPE_CHECKING:
    from ospr.settings.models import AppSettings

MAX_EXPORT_LOG_FILE_BYTES: int = MAX_LOG_FILE_BYTES * 2
# Allow room for a full JSON Lines record containing both a 4,096-char msg and a
# 4,096-char redacted traceback without truncating valid JSON during export.
MAX_EXPORT_LOG_LINE_CHARS: int = (MAX_LOG_FIELD_CHARS * 3) + 1_024

SUPPORT_BUNDLE_README: str = """OSPR Diagnostic Support Bundle
==============================

Every file inside this archive is plain, human-readable UTF-8 text or single-line
JSON Lines so you can inspect all contents before sharing them publicly (for
example, when attaching this archive to a GitHub issue):

- system-info.txt : Non-identifying OSPR version/build metadata, display count
                    and logical dimensions/DPRs, and non-sensitive settings.
- ospr.log*       : Bounded local runtime diagnostic log files (if present).
- crash.log       : Native fatal-signal stack trace captured while verbose
                    diagnostic logging was enabled (if present).

Privacy & Redaction
-------------------
OSPR never logs keystrokes, mouse coordinates, canvas strokes, preset names,
screen pixels, or other windows' titles. Before writing this archive, OSPR
automatically re-redacted home directories (<HOME>), user paths (<USER_PATH>),
usernames (<USER>), emails (<REDACTED_EMAIL>), URI credentials, and token-like
strings (<REDACTED_TOKEN>).

Please review the files inside this archive before posting them publicly to
ensure nothing unexpected from an operating system error string remains.
"""


def suggest_support_bundle_filename(now: datetime | None = None) -> str:
    """Return a timestamped default filename for support-bundle exports."""
    moment: datetime = now if now is not None else datetime.now(timezone.utc)
    return f"ospr-support-logs-{moment.strftime('%Y%m%d-%H%M%S')}.zip"


def ensure_zip_extension(path: Path) -> Path:
    """Ensure a user-chosen support-bundle destination ends with ``.zip``."""
    if path.name.lower().endswith(".zip"):
        return path
    return path.with_name(f"{path.name}.zip")


def _collect_screens_info() -> tuple[tuple[int, int, float], ...]:
    """Collect non-identifying logical dimensions and DPR for each attached display."""
    try:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        if not isinstance(app, QApplication):
            return ()
        screens = app.screens()
        info: list[tuple[int, int, float]] = []
        for screen in screens:
            geom = screen.geometry()
            dpr = float(screen.devicePixelRatio())
            info.append((geom.width(), geom.height(), dpr if dpr > 0.0 else 1.0))
        return tuple(info)
    except ImportError:
        return ()


def build_system_info_text(
    settings: AppSettings,
    *,
    build_info: BuildInfo | None = None,
    screens_info: Sequence[tuple[int, int, float]] | None = None,
) -> str:
    """Build privacy-safe ``system-info.txt`` contents for a support ZIP bundle.

    Strictly excludes preset names/data, raw file paths, hostnames, usernames,
    display serials, and window titles.
    """
    info: BuildInfo = build_info if build_info is not None else get_build_info()
    resolved_screens: Sequence[tuple[int, int, float]] = (
        screens_info if screens_info is not None else _collect_screens_info()
    )

    lines: list[str] = [
        info.detailed_text(),
        "",
        "Displays:",
        f"  Count: {len(resolved_screens)}",
    ]
    for index, (width, height, dpr) in enumerate(resolved_screens, start=1):
        lines.append(f"  Display {index}: {width}x{height} logical px (DPR {dpr:.2f})")

    lines.extend(
        [
            "",
            "Settings (non-sensitive):",
            f"  schema_version: {settings.schema_version}",
            f"  theme: {settings.theme.value}",
            f"  toolbar_size: {settings.toolbar_size.value}",
            f"  custom_toolbar_scale_percent: {settings.custom_toolbar_scale_percent}",
            f"  diagnostic_logging_enabled: {settings.diagnostic_logging_enabled}",
        ]
    )
    return redact_text("\n".join(lines) + "\n", max_chars=32_768)


def _read_and_redacted_log(path: Path) -> str | None:
    """Read a non-symlink regular log file safely and re-apply redaction per line."""
    try:
        st = path.lstat()
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    try:
        with path.open("rb") as handle:
            raw: bytes = handle.read(MAX_EXPORT_LOG_FILE_BYTES)
    except OSError:
        return None
    decoded: str = raw.decode("utf-8", errors="replace")
    redacted_lines: list[str] = [
        redact_text(line, max_chars=MAX_EXPORT_LOG_LINE_CHARS)
        for line in decoded.splitlines()
    ]
    return "\n".join(redacted_lines) + ("\n" if redacted_lines else "")


def export_support_bundle(
    destination_path: Path,
    *,
    log_dir: Path | None,
    settings: AppSettings,
    build_info: BuildInfo | None = None,
    screens_info: Sequence[tuple[int, int, float]] | None = None,
    flush_callback: Callable[[], None] | None = None,
) -> Path:
    """Atomically write a redacted ``ZIP_DEFLATED`` support archive to ``destination_path``."""
    if flush_callback is not None:
        flush_callback()

    target: Path = ensure_zip_extension(Path(destination_path))
    target.parent.mkdir(parents=True, exist_ok=True)

    system_info_text: str = build_system_info_text(
        settings=settings,
        build_info=build_info,
        screens_info=screens_info,
    )

    candidate_names: list[str] = [LOG_FILENAME]
    for index in range(1, LOG_BACKUP_COUNT + 1):
        candidate_names.append(f"{LOG_FILENAME}.{index}")
    candidate_names.append(CRASH_LOG_FILENAME)

    log_payloads: list[tuple[str, str]] = []
    if log_dir is not None and log_dir.is_dir():
        for filename in candidate_names:
            content = _read_and_redacted_log(log_dir / filename)
            if content is not None:
                log_payloads.append((filename, content))

    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=target.parent,
            prefix=".ospr-support.",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            temp_path = Path(tmp_file.name)
            with zipfile.ZipFile(
                tmp_file,
                mode="w",
                compression=zipfile.ZIP_DEFLATED,
            ) as archive:
                archive.writestr("system-info.txt", system_info_text.encode("utf-8"))
                archive.writestr("README.txt", SUPPORT_BUNDLE_README.encode("utf-8"))
                for filename, content in log_payloads:
                    archive.writestr(filename, content.encode("utf-8"))
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        temp_path.replace(target)
        return target
    except OSError:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise


__all__: list[str] = [
    "MAX_EXPORT_LOG_FILE_BYTES",
    "SUPPORT_BUNDLE_README",
    "build_system_info_text",
    "ensure_zip_extension",
    "export_support_bundle",
    "suggest_support_bundle_filename",
]
