"""Typed immutable application settings models for OSPR (ADRs 5 & 17)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from ospr.hotkeys.global_hotkey_listener import HotkeyBindings
from ospr.settings.keybind_codec import (
    DEFAULT_KEYBIND_TOKENS,
    HOTKEY_ACTIONS,
    KeybindValidationError,
    tokens_to_hotkey_bindings,
    validate_keybind_token,
)

SETTINGS_SCHEMA_VERSION: int = 1
MAX_SETTINGS_FILE_BYTES: int = 256 * 1024  # 256 KiB strict UTF-8 JSON cap

MIN_TOOLBAR_SCALE_PERCENT: int = 50
MAX_TOOLBAR_SCALE_PERCENT: int = 250
DEFAULT_TOOLBAR_SCALE_PERCENT: int = 100


class ThemeMode(Enum):
    """Persisted UI chrome color theme (ADR 5 / ADR 7)."""

    DARK = "dark"
    LIGHT = "light"


class ToolbarSize(Enum):
    """Persisted floating toolbar scale preset or custom mode (ADR 5 / ADR 8)."""

    SMALL = "small"
    MEDIUM = "medium"
    LARGE = "large"
    EXTRA_LARGE = "extra_large"
    CUSTOM = "custom"


@dataclass(frozen=True, slots=True)
class KeybindSettings:
    """Immutable, allowlist-validated global hotkey tokens persisted in settings.json."""

    toggle_drawing: str = DEFAULT_KEYBIND_TOKENS["toggle_drawing"]
    toggle_ruler: str = DEFAULT_KEYBIND_TOKENS["toggle_ruler"]
    clear_all: str = DEFAULT_KEYBIND_TOKENS["clear_all"]
    toggle_crosshair: str = DEFAULT_KEYBIND_TOKENS["toggle_crosshair"]
    toggle_hide_all: str = DEFAULT_KEYBIND_TOKENS["toggle_hide_all"]
    toggle_hide_pen: str = DEFAULT_KEYBIND_TOKENS["toggle_hide_pen"]
    toggle_hide_ruler: str = DEFAULT_KEYBIND_TOKENS["toggle_hide_ruler"]
    toggle_hide_crosshair: str = DEFAULT_KEYBIND_TOKENS["toggle_hide_crosshair"]

    def __post_init__(self) -> None:
        """Canonicalize all eight tokens and enforce allowlist + uniqueness."""
        canonical_tokens: list[str] = []
        for action in HOTKEY_ACTIONS:
            raw_value: object = getattr(self, action)
            if not isinstance(raw_value, str):
                raise KeybindValidationError(
                    f"Keybind {action!r} must be a canonical string token."
                )
            canonical: str = validate_keybind_token(raw_value)
            object.__setattr__(self, action, canonical)
            canonical_tokens.append(canonical)
        if len(set(canonical_tokens)) != len(canonical_tokens):
            raise KeybindValidationError(
                "All eight global hotkey bindings must be distinct."
            )

    def as_token_dict(self) -> dict[str, str]:
        """Return a shallow mapping of action name to canonical token string."""
        return {action: str(getattr(self, action)) for action in HOTKEY_ACTIONS}

    def to_dict(self) -> dict[str, str]:
        """Serialize keybind tokens into a sorted JSON-compatible dictionary."""
        return {action: str(getattr(self, action)) for action in sorted(HOTKEY_ACTIONS)}

    def to_hotkey_bindings(self) -> HotkeyBindings:
        """Convert validated portable string tokens into ``HotkeyBindings``."""
        return tokens_to_hotkey_bindings(self.as_token_dict())

    @classmethod
    def from_dict(cls, data: object) -> KeybindSettings:
        """Parse persisted ``"keybinds"`` with safe per-entry and duplicate fallback.

        Unknown keys are ignored. Any missing, malformed, or disallowed entry
        falls back to its default (``F1``–``F8``). If partial fallback still
        produces duplicate bindings, the complete default set is returned.
        """
        if not isinstance(data, Mapping):
            return cls()

        resolved: dict[str, str] = {}
        for action in HOTKEY_ACTIONS:
            raw_value: object = data.get(action)
            if isinstance(raw_value, str):
                try:
                    resolved[action] = validate_keybind_token(raw_value)
                    continue
                except KeybindValidationError:
                    pass
            resolved[action] = DEFAULT_KEYBIND_TOKENS[action]

        if len(set(resolved.values())) != len(HOTKEY_ACTIONS):
            return cls()

        return cls(
            toggle_drawing=resolved["toggle_drawing"],
            toggle_ruler=resolved["toggle_ruler"],
            clear_all=resolved["clear_all"],
            toggle_crosshair=resolved["toggle_crosshair"],
            toggle_hide_all=resolved["toggle_hide_all"],
            toggle_hide_pen=resolved["toggle_hide_pen"],
            toggle_hide_ruler=resolved["toggle_hide_ruler"],
            toggle_hide_crosshair=resolved["toggle_hide_crosshair"],
        )


def _parse_schema_version(raw_value: Any) -> int:
    """Validate a raw JSON schema_version value, falling back to schema v1."""
    if isinstance(raw_value, bool) or not isinstance(raw_value, int):
        return SETTINGS_SCHEMA_VERSION
    if raw_value < 1:
        return SETTINGS_SCHEMA_VERSION
    # Normalize forward/future schema versions to this build's schema when loaded
    # into AppSettings so any subsequent save accurately describes written fields.
    return SETTINGS_SCHEMA_VERSION


def _parse_theme_mode(raw_value: Any) -> ThemeMode:
    """Parse a raw JSON theme string, falling back to ThemeMode.DARK."""
    if isinstance(raw_value, str):
        try:
            return ThemeMode(raw_value)
        except ValueError:
            return ThemeMode.DARK
    return ThemeMode.DARK


def _parse_toolbar_size(raw_value: Any) -> ToolbarSize:
    """Parse a raw JSON toolbar_size string, falling back to ToolbarSize.MEDIUM."""
    if isinstance(raw_value, str):
        try:
            return ToolbarSize(raw_value)
        except ValueError:
            return ToolbarSize.MEDIUM
    return ToolbarSize.MEDIUM


def _parse_custom_toolbar_scale_percent(raw_value: Any) -> int:
    """Parse and clamp a raw JSON custom toolbar scale percentage into [50, 250]."""
    if isinstance(raw_value, bool) or not isinstance(raw_value, int):
        return DEFAULT_TOOLBAR_SCALE_PERCENT
    return max(
        MIN_TOOLBAR_SCALE_PERCENT,
        min(MAX_TOOLBAR_SCALE_PERCENT, raw_value),
    )


def _parse_diagnostic_logging_enabled(raw_value: Any) -> bool:
    """Parse a raw JSON diagnostic_logging_enabled flag, defaulting to False."""
    if isinstance(raw_value, bool):
        return raw_value
    return False


@dataclass(frozen=True, slots=True)
class AppSettings:
    """Immutable, validated application configuration persisted in ``settings.json``."""

    schema_version: int = SETTINGS_SCHEMA_VERSION
    theme: ThemeMode = ThemeMode.DARK
    toolbar_size: ToolbarSize = ToolbarSize.MEDIUM
    custom_toolbar_scale_percent: int = DEFAULT_TOOLBAR_SCALE_PERCENT
    keybinds: KeybindSettings = field(default_factory=KeybindSettings)
    diagnostic_logging_enabled: bool = False

    def __post_init__(self) -> None:
        """Validate field types and ranges on construction."""
        if isinstance(self.schema_version, bool) or not isinstance(
            self.schema_version, int
        ):
            raise TypeError("schema_version must be a positive integer.")
        if self.schema_version < 1:
            raise ValueError("schema_version must be >= 1.")
        if not isinstance(self.theme, ThemeMode):
            raise TypeError("theme must be a ThemeMode enum value.")
        if not isinstance(self.toolbar_size, ToolbarSize):
            raise TypeError("toolbar_size must be a ToolbarSize enum value.")
        if isinstance(self.custom_toolbar_scale_percent, bool) or not isinstance(
            self.custom_toolbar_scale_percent, int
        ):
            raise TypeError("custom_toolbar_scale_percent must be an integer.")
        if not (
            MIN_TOOLBAR_SCALE_PERCENT
            <= self.custom_toolbar_scale_percent
            <= MAX_TOOLBAR_SCALE_PERCENT
        ):
            raise ValueError(
                "custom_toolbar_scale_percent must be between "
                f"{MIN_TOOLBAR_SCALE_PERCENT} and {MAX_TOOLBAR_SCALE_PERCENT}."
            )
        if not isinstance(self.keybinds, KeybindSettings):
            raise TypeError("keybinds must be a KeybindSettings instance.")
        if not isinstance(self.diagnostic_logging_enabled, bool):
            raise TypeError("diagnostic_logging_enabled must be a boolean.")

    def to_dict(self) -> dict[str, Any]:
        """Serialize settings into a JSON-compatible dictionary."""
        return {
            "schema_version": self.schema_version,
            "theme": self.theme.value,
            "toolbar_size": self.toolbar_size.value,
            "custom_toolbar_scale_percent": self.custom_toolbar_scale_percent,
            "keybinds": self.keybinds.to_dict(),
            "diagnostic_logging_enabled": self.diagnostic_logging_enabled,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> AppSettings:
        """Construct validated ``AppSettings`` from parsed JSON, ignoring unknown keys."""
        return cls(
            schema_version=_parse_schema_version(data.get("schema_version")),
            theme=_parse_theme_mode(data.get("theme")),
            toolbar_size=_parse_toolbar_size(data.get("toolbar_size")),
            custom_toolbar_scale_percent=_parse_custom_toolbar_scale_percent(
                data.get("custom_toolbar_scale_percent")
            ),
            keybinds=KeybindSettings.from_dict(data.get("keybinds")),
            diagnostic_logging_enabled=_parse_diagnostic_logging_enabled(
                data.get("diagnostic_logging_enabled")
            ),
        )
