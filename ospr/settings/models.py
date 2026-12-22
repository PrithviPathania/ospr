"""Typed immutable application settings models for OSPR (ADR 5)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any

SETTINGS_SCHEMA_VERSION: int = 1
MAX_SETTINGS_FILE_BYTES: int = 256 * 1024  # 256 KiB strict UTF-8 JSON cap


class ThemeMode(Enum):
    """Persisted UI chrome color theme (ADR 5 / ADR 7)."""

    DARK = "dark"
    LIGHT = "light"


class ToolbarSize(Enum):
    """Persisted floating toolbar scale preset (ADR 5 / ADR 8)."""

    SMALL = "small"
    MEDIUM = "medium"
    LARGE = "large"
    EXTRA_LARGE = "extra_large"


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


@dataclass(frozen=True, slots=True)
class AppSettings:
    """Immutable, validated application configuration persisted in ``settings.json``."""

    schema_version: int = SETTINGS_SCHEMA_VERSION
    theme: ThemeMode = ThemeMode.DARK
    toolbar_size: ToolbarSize = ToolbarSize.MEDIUM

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

    def to_dict(self) -> dict[str, Any]:
        """Serialize settings into a JSON-compatible dictionary."""
        return {
            "schema_version": self.schema_version,
            "theme": self.theme.value,
            "toolbar_size": self.toolbar_size.value,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> AppSettings:
        """Construct validated ``AppSettings`` from parsed JSON, ignoring unknown keys."""
        return cls(
            schema_version=_parse_schema_version(data.get("schema_version")),
            theme=_parse_theme_mode(data.get("theme")),
            toolbar_size=_parse_toolbar_size(data.get("toolbar_size")),
        )
