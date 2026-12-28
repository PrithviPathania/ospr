"""Offline-only canvas presets, 10 quick-load slots, and export/import (ADR 1)."""

from __future__ import annotations

from ospr.presets.manager import PresetManager, build_preset_from_canvas
from ospr.presets.models import (
    MAX_ERASER_RADIUS,
    MAX_PRESET_FILE_BYTES,
    MAX_PRESET_NAME_LENGTH,
    MAX_PRESET_POINTS,
    MAX_PRESET_STROKES,
    PRESET_FILE_EXTENSION,
    PRESET_SCHEMA_VERSION,
    PRESET_SLOT_COUNT,
    CanvasReference,
    Preset,
    PresetSlotSummary,
    PresetValidationError,
    ToolConfig,
    deserialize_stroke,
    normalize_preset_name,
    serialize_stroke,
    utc_now_iso,
    validate_slot_index,
)
from ospr.presets.presets_panel_window import PresetsPanelWindow
from ospr.presets.store import (
    PRESETS_DIRNAME,
    PresetStore,
    ensure_preset_extension,
    format_slot_filename,
)
from ospr.presets.thumbnail import THUMBNAIL_DEFAULT_SIZE, render_preset_thumbnail

__all__: list[str] = [
    "MAX_ERASER_RADIUS",
    "MAX_PRESET_FILE_BYTES",
    "MAX_PRESET_NAME_LENGTH",
    "MAX_PRESET_POINTS",
    "MAX_PRESET_STROKES",
    "PRESETS_DIRNAME",
    "PRESET_FILE_EXTENSION",
    "PRESET_SCHEMA_VERSION",
    "PRESET_SLOT_COUNT",
    "THUMBNAIL_DEFAULT_SIZE",
    "CanvasReference",
    "Preset",
    "PresetManager",
    "PresetSlotSummary",
    "PresetStore",
    "PresetValidationError",
    "PresetsPanelWindow",
    "ToolConfig",
    "build_preset_from_canvas",
    "deserialize_stroke",
    "ensure_preset_extension",
    "format_slot_filename",
    "normalize_preset_name",
    "render_preset_thumbnail",
    "serialize_stroke",
    "utc_now_iso",
    "validate_slot_index",
]
