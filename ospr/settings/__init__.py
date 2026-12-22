"""Settings persistence, reactive manager, Keybinds, and offline About UI (ADRs 5 & 6)."""

from __future__ import annotations

from ospr.settings.about_info import (
    APP_DESCRIPTION,
    APP_DISPLAY_TITLE,
    APP_NAME,
    COPYRIGHT_NOTICE,
    DEPLOYMENT_AND_PLATFORM_TEXT,
    GPL_LEGAL_NOTICE,
    HOME_PAGE_URL,
    LICENSE_NAME,
    LICENSE_SPDX_ID,
    PRIVACY_CONTACT,
    SOURCE_REPOSITORY_URL,
    build_privacy_and_pipa_text,
    format_config_dir_display,
    format_runtime_summary,
    format_version_label,
    load_license_text,
    load_third_party_notices_text,
)
from ospr.settings.about_tab import AboutTab, render_tinted_logo_pixmap
from ospr.settings.keybinds_info import (
    KEYBINDS_READ_ONLY_NOTE,
    KeybindEntry,
    KeybindGroup,
    build_keybind_groups,
    format_hotkey_key,
)
from ospr.settings.keybinds_tab import KeybindsTab
from ospr.settings.manager import SettingsManager
from ospr.settings.models import (
    MAX_SETTINGS_FILE_BYTES,
    SETTINGS_SCHEMA_VERSION,
    AppSettings,
    ThemeMode,
    ToolbarSize,
)
from ospr.settings.settings_dialog import SettingsDialog
from ospr.settings.store import (
    SETTINGS_BACKUP_SUFFIX,
    SETTINGS_FILENAME,
    SettingsStore,
    get_user_config_dir,
)

__all__: list[str] = [
    "APP_DESCRIPTION",
    "APP_DISPLAY_TITLE",
    "APP_NAME",
    "COPYRIGHT_NOTICE",
    "DEPLOYMENT_AND_PLATFORM_TEXT",
    "GPL_LEGAL_NOTICE",
    "HOME_PAGE_URL",
    "KEYBINDS_READ_ONLY_NOTE",
    "LICENSE_NAME",
    "LICENSE_SPDX_ID",
    "MAX_SETTINGS_FILE_BYTES",
    "PRIVACY_CONTACT",
    "SETTINGS_BACKUP_SUFFIX",
    "SETTINGS_FILENAME",
    "SETTINGS_SCHEMA_VERSION",
    "SOURCE_REPOSITORY_URL",
    "AboutTab",
    "AppSettings",
    "KeybindEntry",
    "KeybindGroup",
    "KeybindsTab",
    "SettingsDialog",
    "SettingsManager",
    "SettingsStore",
    "ThemeMode",
    "ToolbarSize",
    "build_keybind_groups",
    "build_privacy_and_pipa_text",
    "format_config_dir_display",
    "format_hotkey_key",
    "format_runtime_summary",
    "format_version_label",
    "get_user_config_dir",
    "load_license_text",
    "load_third_party_notices_text",
    "render_tinted_logo_pixmap",
]
