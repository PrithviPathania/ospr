"""Offline legal, license, deployment, and PIPA metadata for OSPR (ADRs 6, 9, 10 & 11)."""

from __future__ import annotations

import logging
from importlib.resources import files
from pathlib import Path

from ospr.diagnostics.logging_setup import log_once
from ospr.version import BuildInfo, get_build_info

_LOGGER: logging.Logger = logging.getLogger(__name__)

APP_NAME: str = "OSPR"
APP_DISPLAY_TITLE: str = "OSPR — On Screen Pen Ruler"
APP_DESCRIPTION: str = (
    "Minimal, offline desktop screen-drawing and pixel-measurement overlay "
    "built with PySide6 and pynput."
)

COPYRIGHT_NOTICE: str = "Copyright (C) 2026 Prithvi Pathania and OSPR contributors."
HOME_PAGE_URL: str = "https://ospr-web.vercel.app/"
SOURCE_REPOSITORY_URL: str = "https://github.com/PrithviPathania/ospr"
PRIVACY_CONTACT: str = (
    "https://github.com/PrithviPathania/ospr/issues (OSPR Maintainer)"
)

LICENSE_SPDX_ID: str = "GPL-3.0-only"
LICENSE_NAME: str = "GNU General Public License v3.0"

MEMORY_ONLY_CONFIG_LABEL: str = "Unavailable (memory-only mode)"
MEMORY_ONLY_LOG_LABEL: str = "Unavailable (memory-only mode)"

_LEGAL_ASSET_DIR: tuple[str, str] = ("assets", "legal")
_LICENSE_FILENAME: str = "LICENSE.txt"
_THIRD_PARTY_FILENAME: str = "THIRD_PARTY_NOTICES.txt"

GPL_LEGAL_NOTICE: str = (
    f"{COPYRIGHT_NOTICE}\n"
    f"Licensed under the {LICENSE_NAME} ({LICENSE_SPDX_ID}).\n"
    "This program comes with ABSOLUTELY NO WARRANTY; for details see Sections 15 "
    "and 16 of the GNU General Public License v3.0 below.\n"
    "This is free software, and you are welcome to redistribute and/or modify it "
    "under the terms of the GNU General Public License v3.0.\n"
    f"Home Page: {HOME_PAGE_URL}\n"
    f"Source Code: {SOURCE_REPOSITORY_URL}"
)

DEPLOYMENT_AND_PLATFORM_TEXT: str = f"""Runtime Prerequisites (Source / Package)
----------------------------------------
• Python 3.11 or newer
• Pinned runtime dependencies (requirements.txt / pyproject.toml):
  - PySide6-Essentials==6.12.0 (excludes PySide6-Addons, QtPdf, and QtWebEngine)
  - pynput==1.8.2

Platform Deployment Notes
-------------------------
• Windows:
  - Uses native user32.dll (WS_EX_TRANSPARENT / WS_EX_LAYERED) click-through
    toggling without focus stealing or window flicker.
  - Per-user installer installs to %LOCALAPPDATA%\\Programs\\OSPR without UAC
    elevation and preserves %LOCALAPPDATA%\\OSPR across upgrades.
  - UIPI caveat: global hotkeys (defaults: F1–F8) will not trigger while an elevated
    (Run as Administrator) window has focus unless OSPR is launched with
    matching privileges.

• macOS:
  - Requires Accessibility permission under System Settings -> Privacy &
    Security -> Accessibility for the terminal, Python binary, or OSPR.app so
    pynput global hotkeys (defaults: F1–F8) can be received. Toolbar buttons
    remain usable without this permission.
  - Both Cmd + Scroll and physical Ctrl + Scroll scale crosshair line size.
  - No Screen Recording permission is required (OSPR performs zero screen
    capture).

• Linux (X11 vs. Wayland):
  - Requires an X11 session for pynput global hotkeys (defaults: F1–F8) and
    reliable frameless always-on-top overlay positioning.
  - Wayland is not supported by pynput for system-wide keyboard hooks.

Updates & Verification
----------------------
• OSPR is strictly offline with no auto-updater or background version checks.
• Download updates manually from GitHub Releases and verify SHA256SUMS.txt
  (and GitHub build provenance attestations) before running.

Binary Redistribution Checklist (GPLv3 Section 6)
-------------------------------------------------
When redistributing OSPR in non-source or binary form (such as compiled
executables, installers, or wheels), accompany the distribution with (or
provide equivalent access to):
1. The Source Code ({SOURCE_REPOSITORY_URL})
2. A verbatim copy of the GNU General Public License v3.0 (LICENSE)
3. Third-party attribution notices (THIRD_PARTY_NOTICES.txt)
"""


def _read_bundled_legal_file(filename: str, fallback: str) -> str:
    """Read a fixed package-internal legal text resource via ``importlib.resources``."""
    try:
        resource = files("ospr").joinpath(*_LEGAL_ASSET_DIR, filename)
        if not resource.is_file():
            log_once(
                _LOGGER,
                logging.WARNING,
                f"missing_legal_asset:{filename}",
                f"Bundled legal asset not found: {filename}",
                event="asset_load_failed",
                fields={"asset": filename, "reason": "not_found"},
            )
            return fallback
        return resource.read_text(encoding="utf-8")
    except OSError as exc:
        log_once(
            _LOGGER,
            logging.WARNING,
            f"read_legal_asset_failed:{filename}",
            f"Failed to read bundled legal asset: {filename}",
            event="asset_load_failed",
            fields={"asset": filename, "error_type": type(exc).__name__},
        )
        return fallback


def load_license_text() -> str:
    """Load the bundled verbatim GPLv3 ``LICENSE.txt`` resource."""
    fallback: str = (
        f"Bundled {LICENSE_NAME} text ({_LICENSE_FILENAME}) is unavailable in this "
        f"build.\nPlease see the root LICENSE file or {SOURCE_REPOSITORY_URL}."
    )
    return _read_bundled_legal_file(_LICENSE_FILENAME, fallback)


def load_third_party_notices_text() -> str:
    """Load the bundled ``THIRD_PARTY_NOTICES.txt`` resource."""
    fallback: str = (
        f"Bundled third-party notices ({_THIRD_PARTY_FILENAME}) are unavailable in "
        f"this build.\nPlease refer to requirements.txt and {SOURCE_REPOSITORY_URL}."
    )
    return _read_bundled_legal_file(_THIRD_PARTY_FILENAME, fallback)


def format_version_label(build_info: BuildInfo | None = None) -> str:
    """Return a concise build label for the Settings footer and About header."""
    info: BuildInfo = build_info if build_info is not None else get_build_info()
    return info.short_label()


def format_runtime_summary(build_info: BuildInfo | None = None) -> str:
    """Return a privacy-safe multi-line version and runtime summary for bug reports.

    Strictly excludes personally identifiable fields such as hostnames,
    usernames, or machine identifiers.
    """
    info: BuildInfo = build_info if build_info is not None else get_build_info()
    return f"{info.detailed_text()}\nLicense: {LICENSE_SPDX_ID}"


def build_deployment_and_platform_text(build_info: BuildInfo | None = None) -> str:
    """Build the Deployment & Platform text prefixed with active distribution info."""
    info: BuildInfo = build_info if build_info is not None else get_build_info()
    header: str = (
        "Current Build & Distribution\n"
        "----------------------------\n"
        f"• Version: {info.short_label()}\n"
        f"• Distribution Mode: {info.distribution}\n"
        f"• Build Channel: {info.build_channel}\n"
        f"• Build Metadata: build {info.build_number} "
        f"(commit: {info.git_commit}, date: {info.build_date})\n\n"
    )
    return header + DEPLOYMENT_AND_PLATFORM_TEXT


def format_config_dir_display(config_dir: Path | None) -> str:
    """Format the resolved user configuration directory for display in About."""
    if config_dir is None:
        return MEMORY_ONLY_CONFIG_LABEL
    return str(config_dir)


def format_log_dir_display(log_dir: Path | None) -> str:
    """Format the resolved per-user diagnostic log directory for display in About."""
    if log_dir is None:
        return MEMORY_ONLY_LOG_LABEL
    return str(log_dir)


_PRIVACY_AND_PIPA_TEMPLATE: str = """1. No Personal Information Collection or Network Transmission
-------------------------------------------------------------
OSPR is strictly offline. It collects no personal information, includes zero
telemetry or analytics, performs no automatic update checks, and makes zero
background network requests. Opening external links (such as the Home Page or
Source Code) occurs only when you explicitly click a link, handing the
URL to your operating system's default browser.

2. Operating System Input & Screen Scope
----------------------------------------
• Global Hotkeys (pynput): GlobalHotkeyListener listens for keyboard events
  solely to match the eight configured global actions (defaults: F1–F8;
  user-configurable in Settings -> Keybinds strictly across F1–F20 or
  validated non-Shift modifier chords with Ctrl/Alt/Meta). Only active modifier
  flags are tracked in a bounded integer bitmask cleared on release, capture
  suspension, rebinding, and exit. All other key presses are immediately
  discarded without storing, buffering, caching, or logging them. Undo and Redo
  (Ctrl+Z / Ctrl+Y) and Settings/Presets have no global hotkeys.
• Local Keybind Recording & Presets Panel Focus: Keybind recording uses Qt's
  local QWidget.keyPressEvent only while you click a recorder button in
  Settings -> Keybinds (temporarily suspending global hotkeys). While the
  Presets panel itself has Qt focus, keys 1–9 and 0 locally hot-load slots
  without involving pynput.
• Local Canvas & Popup Controls: While the overlay is in Interactive mode,
  Qt inspects only Shift (Draw 45° snapping and Ruler vertical orientation),
  Ctrl / Meta + Scroll (Crosshair line scaling), mouse wheel scroll without
  Ctrl and Alt + Right-Click drag (Draw, Ruler, and Section Eraser sizing),
  and Escape (canceling a live resize drag or dismissing an open right-click
  flyout menu).
• Zero Screen Capture: OSPR does not capture, record, read, or store pixels
  from your desktop or underlying applications. Preset slot thumbnails are
  rendered exclusively in RAM from OSPR's own vector stroke models.

3. Local Storage, Retention & User Control
------------------------------------------
• Local Preferences & Keybinds: Application preferences and user-configured
  global keybind tokens are saved solely on your local device in UTF-8 JSON
  format (settings.json, capped at 256 KiB and written atomically) inside:
    {config_display}
  This directory is created lazily only when a preference is explicitly saved.
  OSPR never writes to the Windows Registry (winreg) or QSettings.
• Optional Canvas Preset Slots & Export/Import: When you explicitly save or
  import into a preset slot (Slots 1–10), OSPR writes bounded UTF-8 JSON files
  (5 MiB cap, max 10,000 strokes / 100,000 points, written atomically with
  fixed filenames slot_01.ospr.json–slot_10.ospr.json) inside:
    {config_display}/presets
  This subfolder is created lazily only on your first explicit save or slot
  import. Manual .ospr.json export and import occur strictly at file paths you
  choose via the file dialog.
• Local Runtime Diagnostic Logs: Technical warnings/errors (and opt-in verbose
  diagnostic events when you enable "Enable Diagnostic Logging (Verbose)" in
  Settings -> About -> Diagnostics or launch with --debug-log) are written
  locally as redacted single-line UTF-8 JSON Lines inside:
    {log_display}
  - Lazy creation: Normal warning-free sessions at default settings create zero
    log directories or files.
  - Strict caps & retention: Rotating logs are capped at 4 MiB total
    (1 MiB x 4 files: ospr.log and ospr.log.1–.3), optional verbose crash.log is
    capped at 256 KiB, and rotated backups / crash.log older than 14 days are
    cleaned automatically on startup. POSIX logs use owner-only permissions
    (0700 folder, 0600 files).
  - Privacy redaction & zero user content: Keystrokes (zero logging inside
    GlobalHotkeyListener._handle_key_press()), cursor coordinates, canvas
    strokes, desktop pixels, preset names, and other windows' titles are never
    logged. Automated redaction masks home directories, user paths, usernames,
    emails, URI credentials, and token-like patterns.
  - Manual export & clearing: You may inspect the log folder, export a manually
    inspectable redacted support ZIP ("Export Support Logs..."), or delete all
    log files with one click ("Clear Logs") under Settings -> About ->
    Diagnostics.
• Volatile Session State: Unsaved canvas strokes and per-category marking
  visibility toggles exist strictly in volatile memory for the active session
  and are discarded when OSPR exits.
• Access & Deletion: You retain complete control over all local OSPR data and
  may inspect, back up, or delete settings.json, preset slot files, diagnostic
  logs, or the OSPR config and log folders at any time.

4. Third-Party Disclosure
-------------------------
None. Zero data leaves your device unless you manually choose to share an
exported support archive or preset file yourself.

5. Privacy Inquiries
--------------------
For privacy questions or PIPA-related inquiries, contact the project maintainer:
  {privacy_contact}

6. Non-Legal-Advice Disclaimer
------------------------------
This notice accurately describes OSPR's technical privacy and data-handling
posture and is provided for transparency under PIPA-aligned principles. It does
not constitute formal legal advice. Organizations or redistributors deploying
OSPR must verify jurisdiction-specific regulatory obligations (such as Alberta
PIPA, British Columbia PIPA, federal PIPEDA, GDPR, or CCPA) with qualified
legal counsel.
"""


def build_privacy_and_pipa_text(
    config_dir: Path | None,
    log_dir: Path | None = None,
) -> str:
    """Build the plain-language Privacy & PIPA disclosure for shipped features."""
    config_display: str = format_config_dir_display(config_dir)
    if log_dir is not None:
        log_display: str = str(log_dir)
    elif config_dir is None:
        log_display = MEMORY_ONLY_LOG_LABEL
    else:
        log_display = (
            "OS-standard per-user log folder "
            "(Windows: %LOCALAPPDATA%\\OSPR\\logs; macOS: ~/Library/Logs/OSPR; "
            "Linux: $XDG_STATE_HOME/OSPR/logs or ~/.local/state/OSPR/logs)"
        )
    return _PRIVACY_AND_PIPA_TEMPLATE.format(
        config_display=config_display,
        log_display=log_display,
        privacy_contact=PRIVACY_CONTACT,
    )
