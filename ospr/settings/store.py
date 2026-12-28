"""Per-user config root helper and atomic JSON settings store (ADR 5)."""

from __future__ import annotations

import json
import logging
import os
import stat
import tempfile
from pathlib import Path

from PySide6.QtCore import QStandardPaths

from ospr.diagnostics.logging_setup import log_event
from ospr.settings.models import MAX_SETTINGS_FILE_BYTES, AppSettings

_LOGGER: logging.Logger = logging.getLogger(__name__)
SETTINGS_FILENAME: str = "settings.json"
SETTINGS_BACKUP_SUFFIX: str = ".bak"


def get_user_config_dir() -> Path | None:
    """Return the per-user OSPR configuration directory, or None if unavailable.

    Uses ``QStandardPaths.writableLocation(AppConfigLocation)`` with
    ``QApplication.organizationName`` left unset so Qt resolves directly to
    ``<config_root>/OSPR/``. Does **not** create the directory on disk.
    """
    raw_location: str = QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppConfigLocation
    ).strip()
    if not raw_location:
        return None
    return Path(raw_location)


class SettingsStore:
    """Bounded, atomic UTF-8 JSON persistence store for ``AppSettings``.

    Security & Reliability Guarantees (ADR 5):
    - Uses strictly UTF-8 JSON (never ``QSettings``, ``winreg``, ``pickle``,
      ``marshal``, ``yaml``, ``eval``, or ``exec``).
    - Enforces a strict ``256 KiB`` read cap before parsing.
    - Creates the config directory lazily on explicit ``save()`` only.
    - Writes atomically via a same-directory temp file + ``os.fsync`` + ``Path.replace``.
    - Falls back cleanly to ``AppSettings()`` on missing, unreadable, oversized,
      or corrupt files (preserving a single ``settings.json.bak`` copy on parse
      failure).
    - Operates safely in memory-only mode when ``AppConfigLocation`` is empty.
    """

    def __init__(self, config_path: Path | None = None) -> None:
        """Initialize the store with an optional explicit ``settings.json`` path.

        Args:
            config_path: Explicit file path for test isolation or custom storage.
                When ``None``, resolves ``get_user_config_dir() / "settings.json"``.
        """
        if config_path is not None:
            self._config_path: Path | None = Path(config_path)
        else:
            config_dir: Path | None = get_user_config_dir()
            self._config_path = (
                config_dir / SETTINGS_FILENAME if config_dir is not None else None
            )

    @property
    def config_path(self) -> Path | None:
        """Return the resolved ``settings.json`` path, or None in memory-only mode."""
        return self._config_path

    @property
    def config_dir(self) -> Path | None:
        """Return the parent configuration directory, or None in memory-only mode."""
        return self._config_path.parent if self._config_path is not None else None

    @property
    def is_memory_only(self) -> bool:
        """Return True when no writable configuration path is available."""
        return self._config_path is None

    def _preserve_corrupt_backup(self, raw_bytes: bytes) -> None:
        """Best-effort write of a single ``settings.json.bak`` copy on parse failure."""
        if self._config_path is None:
            return
        backup_path: Path = Path(f"{self._config_path}{SETTINGS_BACKUP_SUFFIX}")
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=self._config_path.parent,
                prefix=".settings-bak.",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                temp_path = Path(tmp_file.name)
                tmp_file.write(raw_bytes)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            temp_path.replace(backup_path)
        except OSError:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass

    def load(self) -> AppSettings:
        """Load and validate ``AppSettings`` from disk, falling back cleanly on error.

        Never creates directories or files unless backing up an existing corrupt
        JSON file as ``settings.json.bak``.
        """
        if self._config_path is None:
            return AppSettings()

        try:
            stat_result = self._config_path.stat()
        except FileNotFoundError:
            return AppSettings()
        except OSError as exc:
            log_event(
                _LOGGER,
                logging.WARNING,
                "settings_load_failed",
                "Failed to stat settings.json; falling back to defaults.",
                fields={"reason": "stat_error", "error_type": type(exc).__name__},
            )
            return AppSettings()

        if not stat.S_ISREG(stat_result.st_mode):
            log_event(
                _LOGGER,
                logging.WARNING,
                "settings_load_failed",
                "settings.json is not a regular file; falling back to defaults.",
                fields={"reason": "not_regular_file"},
            )
            return AppSettings()
        if stat_result.st_size > MAX_SETTINGS_FILE_BYTES:
            log_event(
                _LOGGER,
                logging.WARNING,
                "settings_load_failed",
                "settings.json exceeds size cap; falling back to defaults.",
                fields={"reason": "oversized"},
            )
            return AppSettings()

        try:
            with self._config_path.open("rb") as handle:
                raw_bytes: bytes = handle.read(MAX_SETTINGS_FILE_BYTES + 1)
        except OSError as exc:
            log_event(
                _LOGGER,
                logging.WARNING,
                "settings_load_failed",
                "Failed to read settings.json; falling back to defaults.",
                fields={"reason": "read_error", "error_type": type(exc).__name__},
            )
            return AppSettings()

        if len(raw_bytes) > MAX_SETTINGS_FILE_BYTES:
            log_event(
                _LOGGER,
                logging.WARNING,
                "settings_load_failed",
                "settings.json exceeded read cap; falling back to defaults.",
                fields={"reason": "oversized"},
            )
            return AppSettings()

        try:
            decoded_text: str = raw_bytes.decode("utf-8")
            parsed: object = json.loads(decoded_text)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            log_event(
                _LOGGER,
                logging.WARNING,
                "settings_load_failed",
                "Corrupt settings.json rejected; preserving backup and using defaults.",
                fields={"reason": "parse_error", "error_type": type(exc).__name__},
            )
            self._preserve_corrupt_backup(raw_bytes)
            return AppSettings()

        if not isinstance(parsed, dict):
            log_event(
                _LOGGER,
                logging.WARNING,
                "settings_load_failed",
                "Non-object settings.json rejected; preserving backup and using defaults.",
                fields={"reason": "non_dict"},
            )
            self._preserve_corrupt_backup(raw_bytes)
            return AppSettings()

        return AppSettings.from_dict(parsed)

    def save(self, settings: AppSettings) -> bool:
        """Persist ``settings`` atomically as formatted UTF-8 JSON.

        Returns:
            True when written to disk successfully, False in memory-only mode or
            when an I/O error prevented saving.
        """
        if self._config_path is None:
            return False

        serialized: str = (
            json.dumps(settings.to_dict(), indent=2, sort_keys=True) + "\n"
        )
        encoded: bytes = serialized.encode("utf-8")
        if len(encoded) > MAX_SETTINGS_FILE_BYTES:
            return False

        temp_path: Path | None = None
        try:
            self._config_path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=self._config_path.parent,
                prefix=".settings.",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                temp_path = Path(tmp_file.name)
                tmp_file.write(encoded)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            temp_path.replace(self._config_path)
            return True
        except OSError as exc:
            log_event(
                _LOGGER,
                logging.WARNING,
                "settings_save_failed",
                "Failed to persist settings.json.",
                fields={"error_type": type(exc).__name__},
            )
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            return False
