"""Bounded, atomic UTF-8 JSON preset storage and export/import (ADR 1)."""

from __future__ import annotations

import json
import logging
import os
import stat
import tempfile
from pathlib import Path

from ospr.diagnostics.logging_setup import log_event
from ospr.presets.models import (
    MAX_PRESET_FILE_BYTES,
    PRESET_FILE_EXTENSION,
    PRESET_SLOT_COUNT,
    Preset,
    PresetValidationError,
    validate_slot_index,
)
from ospr.settings.store import get_user_config_dir

_LOGGER: logging.Logger = logging.getLogger(__name__)
PRESETS_DIRNAME: str = "presets"


def _reject_non_finite_constant(token: str) -> None:
    """Reject JSON ``NaN``, ``Infinity``, and ``-Infinity`` tokens at parse time."""
    raise PresetValidationError(f"Non-finite JSON constant is not allowed: {token!r}.")


def format_slot_filename(slot: int) -> str:
    """Return the fixed slot filename (``slot_01.ospr.json``..``slot_10.ospr.json``)."""
    validated: int = validate_slot_index(slot)
    return f"slot_{validated:02d}{PRESET_FILE_EXTENSION}"


def ensure_preset_extension(path: Path) -> Path:
    """Ensure a user-chosen export path ends with ``.ospr.json``."""
    raw_name: str = path.name
    if raw_name.lower().endswith(PRESET_FILE_EXTENSION):
        return path
    return path.with_name(f"{raw_name}{PRESET_FILE_EXTENSION}")


class PresetStore:
    """Atomic, strictly bounded ``.ospr.json`` persistence store for 10 slots & files.

    Security & Privacy Guarantees (ADR 1):
    - Uses strictly stdlib UTF-8 JSON with ``parse_constant`` rejecting non-finite
      constants (never ``pickle``, ``marshal``, ``yaml``, ``eval``, ``exec``,
      ``QSettings``, or ``winreg``).
    - Slot paths are strictly fixed to ``slot_01.ospr.json``..``slot_10.ospr.json``
      from validated integer indices ``1..10`` (eliminating path traversal).
    - Enforces a strict ``5 MiB`` regular-file size cap before parsing.
    - Creates ``<user_config_dir>/presets/`` lazily on explicit save/export only.
    - Writes atomically via same-directory temp file + ``os.fsync`` + ``Path.replace``.
    """

    def __init__(self, presets_dir: Path | None = None) -> None:
        """Initialize the store with an optional explicit ``presets/`` directory.

        Args:
            presets_dir: Explicit directory for test isolation. When ``None``,
                resolves ``get_user_config_dir() / "presets"`` (or ``None`` in
                memory-only mode). Does **not** create the directory on disk.
        """
        if presets_dir is not None:
            self._presets_dir: Path | None = Path(presets_dir)
        else:
            config_dir: Path | None = get_user_config_dir()
            self._presets_dir = (
                config_dir / PRESETS_DIRNAME if config_dir is not None else None
            )

    @property
    def presets_dir(self) -> Path | None:
        """Return the resolved ``presets/`` directory, or None in memory-only mode."""
        return self._presets_dir

    @property
    def is_memory_only(self) -> bool:
        """Return True when no writable preset directory is configured."""
        return self._presets_dir is None

    def slot_path(self, slot: int) -> Path | None:
        """Return the fixed path for validated slot ``1..10``, or None if memory-only."""
        filename: str = format_slot_filename(slot)
        if self._presets_dir is None:
            return None
        return self._presets_dir / filename

    @staticmethod
    def _read_preset_file(path: Path) -> Preset:
        """Read, size-check, parse, and strictly validate a ``.ospr.json`` file."""
        stat_result = path.stat()
        if not stat.S_ISREG(stat_result.st_mode):
            raise PresetValidationError(
                f"Preset path is not a regular file: {path.name}"
            )
        if stat_result.st_size > MAX_PRESET_FILE_BYTES:
            raise PresetValidationError(
                f"Preset file exceeds the {MAX_PRESET_FILE_BYTES // (1024 * 1024)} MiB limit."
            )

        with path.open("rb") as handle:
            raw_bytes: bytes = handle.read(MAX_PRESET_FILE_BYTES + 1)
        if len(raw_bytes) > MAX_PRESET_FILE_BYTES:
            raise PresetValidationError(
                f"Preset file exceeds the {MAX_PRESET_FILE_BYTES // (1024 * 1024)} MiB limit."
            )

        try:
            decoded: str = raw_bytes.decode("utf-8")
            parsed: object = json.loads(
                decoded, parse_constant=_reject_non_finite_constant
            )
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
            raise PresetValidationError(f"Malformed JSON preset file: {exc}") from exc

        return Preset.from_dict(parsed)

    @staticmethod
    def _write_atomic_json(path: Path, preset: Preset) -> None:
        """Serialize and atomically write ``preset`` as formatted UTF-8 JSON."""
        serialized: str = json.dumps(preset.to_dict(), indent=2, sort_keys=True) + "\n"
        encoded: bytes = serialized.encode("utf-8")
        if len(encoded) > MAX_PRESET_FILE_BYTES:
            raise PresetValidationError(
                f"Serialized preset exceeds {MAX_PRESET_FILE_BYTES // (1024 * 1024)} MiB."
            )

        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=path.parent,
                prefix=".preset.",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                temp_path = Path(tmp_file.name)
                tmp_file.write(encoded)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            temp_path.replace(path)
        except OSError as exc:
            log_event(
                _LOGGER,
                logging.WARNING,
                "preset_save_failed",
                "Failed to write preset JSON file atomically.",
                fields={"error_type": type(exc).__name__},
            )
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise

    def load_slot(self, slot: int) -> Preset | None:
        """Load and validate a single slot, returning None if absent or invalid."""
        path: Path | None = self.slot_path(slot)
        if path is None:
            return None
        try:
            return self._read_preset_file(path)
        except FileNotFoundError:
            return None
        except (OSError, PresetValidationError) as exc:
            log_event(
                _LOGGER,
                logging.WARNING,
                "preset_slot_load_failed",
                "Failed to load preset slot; ignoring invalid or unreadable file.",
                fields={"slot": slot, "error_type": type(exc).__name__},
            )
            return None

    def load_all_slots(self) -> dict[int, Preset | None]:
        """Load all 10 slots safely without ever creating directories on disk."""
        return {slot: self.load_slot(slot) for slot in range(1, PRESET_SLOT_COUNT + 1)}

    def save_slot(self, slot: int, preset: Preset) -> bool:
        """Persist ``preset`` atomically to ``slot_XX.ospr.json``."""
        path: Path | None = self.slot_path(slot)
        if path is None:
            return False
        self._write_atomic_json(path, preset)
        return True

    def delete_slot(self, slot: int) -> bool:
        """Delete ``slot_XX.ospr.json`` if present, returning True if a file was removed."""
        path: Path | None = self.slot_path(slot)
        if path is None:
            return False
        try:
            path.unlink()
            return True
        except FileNotFoundError:
            return False

    def export_preset(self, preset: Preset, destination_path: Path) -> Path:
        """Write ``preset`` atomically to a user-chosen destination path."""
        target: Path = Path(destination_path)
        self._write_atomic_json(target, preset)
        return target

    def import_preset(self, source_path: Path) -> Preset:
        """Strictly validate and load a preset from a user-chosen ``.ospr.json`` file."""
        return self._read_preset_file(Path(source_path))


__all__: list[str] = [
    "PRESETS_DIRNAME",
    "PresetStore",
    "ensure_preset_extension",
    "format_slot_filename",
]
