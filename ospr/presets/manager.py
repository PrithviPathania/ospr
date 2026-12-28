"""Reactive Qt PresetManager caching all 10 quick-load slots in RAM (ADR 1)."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Signal
from PySide6.QtGui import QPixmap

from ospr.diagnostics.logging_setup import log_event
from ospr.models.stroke import Stroke
from ospr.presets.models import (
    PRESET_SLOT_COUNT,
    CanvasReference,
    Preset,
    PresetSlotSummary,
    ToolConfig,
    normalize_preset_name,
    utc_now_iso,
    validate_slot_index,
)
from ospr.presets.store import PresetStore
from ospr.presets.thumbnail import THUMBNAIL_DEFAULT_SIZE, render_preset_thumbnail
from ospr.settings.models import ThemeMode
from ospr.settings.theme import DARK_PALETTE, ThemePalette

_LOGGER: logging.Logger = logging.getLogger(__name__)


def build_preset_from_canvas(
    name: str,
    strokes: Sequence[Stroke],
    canvas_reference: CanvasReference,
    tool_config: ToolConfig,
    *,
    created_at: str | None = None,
) -> Preset:
    """Create a validated immutable ``Preset`` snapshot from current canvas state."""
    now: str = utc_now_iso()
    return Preset(
        name=normalize_preset_name(name),
        canvas_reference=canvas_reference,
        strokes=tuple(strokes),
        tool_config=tool_config,
        created_at=created_at if created_at is not None else now,
        updated_at=now,
    )


class PresetManager(QObject):
    """Caches 10 validated preset slots and vector thumbnails in memory (ADR 1).

    Clicking Load reads strictly from RAM cache for zero-disk-latency hot-loading.
    Never creates the ``presets/`` directory on disk until an explicit save/export.
    """

    slots_changed: Signal = Signal()
    preset_loaded: Signal = Signal(object, object)

    def __init__(
        self,
        store: PresetStore | None = None,
        parent: QObject | None = None,
    ) -> None:
        """Initialize the manager and load existing slots into memory cache."""
        super().__init__(parent)
        self._store: PresetStore = store if store is not None else PresetStore()
        self._slots: dict[int, Preset | None] = self._store.load_all_slots()
        self._thumbnail_cache: dict[tuple[int, ThemeMode, int, int], QPixmap] = {}

    @property
    def store(self) -> PresetStore:
        """Return the underlying ``PresetStore`` instance."""
        return self._store

    @property
    def presets_dir(self) -> Path | None:
        """Return the resolved ``presets/`` directory, or None in memory-only mode."""
        return self._store.presets_dir

    @property
    def is_memory_only(self) -> bool:
        """Return True when operating without a writable preset directory."""
        return self._store.is_memory_only

    def get_slot(self, slot: int) -> Preset | None:
        """Return the cached ``Preset`` in ``slot`` (1–10), or None if empty."""
        return self._slots[validate_slot_index(slot)]

    def _invalidate_slot_thumbnails(self, slot: int) -> None:
        stale_keys = [key for key in self._thumbnail_cache if key[0] == slot]
        for key in stale_keys:
            del self._thumbnail_cache[key]

    def get_thumbnail(
        self,
        slot: int,
        palette: ThemePalette = DARK_PALETTE,
        size: QSize = THUMBNAIL_DEFAULT_SIZE,
    ) -> QPixmap:
        """Return an in-memory cached vector-only ``QPixmap`` thumbnail for ``slot``."""
        validated: int = validate_slot_index(slot)
        cache_key: tuple[int, ThemeMode, int, int] = (
            validated,
            palette.mode,
            size.width(),
            size.height(),
        )
        cached: QPixmap | None = self._thumbnail_cache.get(cache_key)
        if cached is not None:
            return cached
        pixmap: QPixmap = render_preset_thumbnail(
            self._slots[validated],
            size=size,
            palette=palette,
        )
        self._thumbnail_cache[cache_key] = pixmap
        return pixmap

    def list_summaries(self) -> tuple[PresetSlotSummary, ...]:
        """Return lightweight metadata summaries for all 10 slots in order."""
        summaries: list[PresetSlotSummary] = []
        for slot in range(1, PRESET_SLOT_COUNT + 1):
            preset: Preset | None = self._slots[slot]
            if preset is None:
                summaries.append(
                    PresetSlotSummary(
                        slot=slot,
                        name=f"Slot {slot}",
                        is_occupied=False,
                        stroke_count=0,
                        updated_at=None,
                    )
                )
            else:
                summaries.append(
                    PresetSlotSummary(
                        slot=slot,
                        name=preset.name,
                        is_occupied=True,
                        stroke_count=len(preset.strokes),
                        updated_at=preset.updated_at,
                    )
                )
        return tuple(summaries)

    def save_slot(self, slot: int, preset: Preset) -> Preset:
        """Save ``preset`` into ``slot`` (1–10), preserving ``created_at`` on overwrite."""
        validated: int = validate_slot_index(slot)
        existing: Preset | None = self._slots[validated]
        now: str = utc_now_iso()
        stored: Preset = replace(
            preset,
            created_at=existing.created_at
            if existing is not None
            else preset.created_at,
            updated_at=now,
        )
        self._store.save_slot(validated, stored)
        self._slots[validated] = stored
        self._invalidate_slot_thumbnails(validated)
        log_event(
            _LOGGER,
            logging.INFO,
            "preset_slot_saved",
            "Saved preset to slot.",
            fields={"slot": validated},
        )
        self.slots_changed.emit()
        return stored

    def rename_slot(self, slot: int, new_name: str) -> Preset:
        """Rename an occupied slot and persist atomically."""
        validated: int = validate_slot_index(slot)
        existing: Preset | None = self._slots[validated]
        if existing is None:
            raise ValueError(f"Slot {validated} is empty and cannot be renamed.")
        normalized: str = normalize_preset_name(new_name)
        updated: Preset = replace(existing, name=normalized, updated_at=utc_now_iso())
        self._store.save_slot(validated, updated)
        self._slots[validated] = updated
        self.slots_changed.emit()
        return updated

    def clear_slot(self, slot: int) -> bool:
        """Delete the preset stored in ``slot`` (1–10) and clear its cached thumbnail."""
        validated: int = validate_slot_index(slot)
        removed_from_disk: bool = self._store.delete_slot(validated)
        was_cached: bool = self._slots[validated] is not None
        self._slots[validated] = None
        self._invalidate_slot_thumbnails(validated)
        if removed_from_disk or was_cached:
            self.slots_changed.emit()
        return removed_from_disk or was_cached

    def load_slot(self, slot: int) -> Preset:
        """Hot-load an occupied slot strictly from memory cache with zero disk reads."""
        validated: int = validate_slot_index(slot)
        preset: Preset | None = self._slots[validated]
        if preset is None:
            raise ValueError(f"Slot {validated} is empty.")
        log_event(
            _LOGGER,
            logging.INFO,
            "preset_slot_loaded",
            "Loaded preset from slot.",
            fields={"slot": validated},
        )
        self.preset_loaded.emit(preset, validated)
        return preset

    def export_slot(self, slot: int, destination_path: Path) -> Path:
        """Export an occupied slot to a user-selected ``.ospr.json`` file path."""
        validated: int = validate_slot_index(slot)
        preset: Preset | None = self._slots[validated]
        if preset is None:
            raise ValueError(f"Slot {validated} is empty.")
        return self._store.export_preset(preset, destination_path)

    def export_preset(self, preset: Preset, destination_path: Path) -> Path:
        """Export any validated ``Preset`` to a user-selected file path."""
        return self._store.export_preset(preset, destination_path)

    def import_file(
        self,
        source_path: Path,
        *,
        target_slot: int,
    ) -> Preset:
        """Import and validate a ``.ospr.json`` file directly into ``target_slot`` (1–10).

        Stores the preset in the specified slot without auto-loading it onto the canvas.
        """
        validated_slot: int = validate_slot_index(target_slot)
        preset: Preset = self._store.import_preset(source_path)
        return self.save_slot(validated_slot, preset)


__all__: list[str] = [
    "PresetManager",
    "build_preset_from_canvas",
]
