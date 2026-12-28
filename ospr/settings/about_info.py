"""Offline legal, license, deployment, and PIPA metadata for OSPR (ADR 6)."""

from __future__ import annotations

import importlib.metadata
import platform
from importlib.resources import files
from pathlib import Path

from ospr import __version__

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
  - UIPI caveat: global hotkeys (defaults: F1–F8) will not trigger while an elevated
    (Run as Administrator) window has focus unless OSPR is launched with
    matching privileges.

• macOS:
  - Requires Accessibility permission under System Settings -> Privacy &
    Security -> Accessibility for the terminal or Python binary running OSPR
    so pynput global hotkeys (defaults: F1–F8) can be received. Toolbar buttons
    remain usable without this permission.
  - Both Cmd + Scroll and physical Ctrl + Scroll scale crosshair line size.
  - No Screen Recording permission is required (OSPR performs zero screen
    capture).

• Linux (X11 vs. Wayland):
  - Requires an X11 session for pynput global hotkeys (defaults: F1–F8) and
    reliable frameless always-on-top overlay positioning.
  - Wayland is not supported by pynput for system-wide keyboard hooks.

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
            return fallback
        return resource.read_text(encoding="utf-8")
    except OSError:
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


def format_version_label() -> str:
    """Return a concise version string for the Settings footer and About header."""
    return f"v{__version__}"


def format_runtime_summary() -> str:
    """Return a privacy-safe multi-line version and runtime summary for bug reports.

    Strictly excludes personally identifiable fields such as hostnames,
    usernames, or machine identifiers.
    """
    python_version: str = platform.python_version()

    pyside6_version: str = "unknown"
    qt_version: str = "unknown"
    try:
        import PySide6
        from PySide6.QtCore import qVersion

        pyside6_version = str(getattr(PySide6, "__version__", "unknown"))
        qt_version = str(qVersion())
    except ImportError:
        pass

    try:
        pynput_version: str = importlib.metadata.version("pynput")
    except importlib.metadata.PackageNotFoundError:
        pynput_version = "unknown"

    platform_summary: str = (
        f"{platform.system()} {platform.release()} ({platform.machine()})"
    )
    return (
        f"{APP_NAME} {__version__}\n"
        f"License: {LICENSE_SPDX_ID}\n"
        f"Runtime: Python {python_version} | PySide6 {pyside6_version} "
        f"(Qt {qt_version}) | pynput {pynput_version}\n"
        f"Platform: {platform_summary}"
    )


def format_config_dir_display(config_dir: Path | None) -> str:
    """Format the resolved user configuration directory for display in About."""
    if config_dir is None:
        return MEMORY_ONLY_CONFIG_LABEL
    return str(config_dir)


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
• Volatile Session State: Unsaved canvas strokes and per-category marking
  visibility toggles exist strictly in volatile memory for the active session
  and are discarded when OSPR exits.
• Access & Deletion: You retain complete control over all local OSPR data and
  may inspect, back up, or delete settings.json, individual slot files, or
  the entire OSPR config folder at any time.

4. Third-Party Disclosure
-------------------------
None. Zero data leaves your device.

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


def build_privacy_and_pipa_text(config_dir: Path | None) -> str:
    """Build the plain-language Privacy & PIPA disclosure for currently shipped features."""
    config_display: str = format_config_dir_display(config_dir)
    return _PRIVACY_AND_PIPA_TEMPLATE.format(
        config_display=config_display,
        privacy_contact=PRIVACY_CONTACT,
    )
