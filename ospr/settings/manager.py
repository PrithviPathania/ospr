"""Reactive Qt SettingsManager coordinating live preference updates (ADR 5)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from ospr.settings.models import AppSettings
from ospr.settings.store import SettingsStore


class SettingsManager(QObject):
    """Coordinates loaded ``AppSettings``, atomic persistence, and live change signals.

    Settings mutations are completely isolated from ``UndoRedoHistory`` and
    ``reset_to_defaults()`` never modifies or removes preset files.
    """

    settings_changed: Signal = Signal(object)

    def __init__(
        self,
        store: SettingsStore | None = None,
        parent: QObject | None = None,
    ) -> None:
        """Initialize the settings manager and load persisted settings from ``store``.

        Args:
            store: Optional ``SettingsStore`` (inject a ``tmp_path`` store in tests).
            parent: Optional parent ``QObject``.
        """
        super().__init__(parent)
        self._store: SettingsStore = store if store is not None else SettingsStore()
        self._settings: AppSettings = self._store.load()

    @property
    def settings(self) -> AppSettings:
        """Return the current immutable ``AppSettings`` snapshot."""
        return self._settings

    @property
    def store(self) -> SettingsStore:
        """Return the underlying ``SettingsStore`` instance."""
        return self._store

    @property
    def config_path(self) -> Path | None:
        """Return the active ``settings.json`` path, or None in memory-only mode."""
        return self._store.config_path

    @property
    def config_dir(self) -> Path | None:
        """Return the active per-user config directory, or None in memory-only mode."""
        return self._store.config_dir

    @property
    def is_memory_only(self) -> bool:
        """Return True when operating in memory-only mode without a writable config path."""
        return self._store.is_memory_only

    def update(self, **changes: Any) -> AppSettings:
        """Apply validated field updates, persisting and emitting only on actual change.

        Args:
            **changes: Field names and replacement values for ``AppSettings``.

        Returns:
            The active ``AppSettings`` after applying ``changes``.
        """
        if not changes:
            return self._settings

        updated: AppSettings = replace(self._settings, **changes)
        if updated == self._settings:
            return self._settings

        self._settings = updated
        self._store.save(updated)
        self.settings_changed.emit(updated)
        return updated

    def reset_to_defaults(self) -> AppSettings:
        """Restore ``AppSettings()`` defaults without deleting any preset slot files."""
        defaults: AppSettings = AppSettings()
        if self._settings == defaults:
            return self._settings

        self._settings = defaults
        self._store.save(defaults)
        self.settings_changed.emit(defaults)
        return defaults
