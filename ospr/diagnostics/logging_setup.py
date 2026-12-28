"""Offline, bounded, privacy-redacted runtime diagnostic logging (ADR 11)."""

from __future__ import annotations

import faulthandler
import getpass
import json
import logging
import logging.handlers
import math
import os
import re
import secrets
import stat
import sys
import threading
import time
import traceback
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from io import TextIOWrapper
from pathlib import Path
from types import TracebackType
from typing import Any

from PySide6.QtCore import (
    QMessageLogContext,
    QProcessEnvironment,
    QStandardPaths,
    QtMsgType,
    qInstallMessageHandler,
)

OSPR_LOGGER_NAME: str = "ospr"
LOG_FILENAME: str = "ospr.log"
CRASH_LOG_FILENAME: str = "crash.log"
MAX_LOG_FILE_BYTES: int = 1_048_576  # 1 MiB per file
LOG_BACKUP_COUNT: int = 3  # 4 MiB steady-state cap (1 MiB x 4 files)
MAX_CRASH_LOG_BYTES: int = 262_144  # 256 KiB cap for crash.log
LOG_RETENTION_DAYS: int = 14
MAX_LOG_FIELD_CHARS: int = 4_096
_TRUNCATION_SUFFIX: str = "...[truncated]"

ALLOWED_LOG_FIELDS: frozenset[str] = frozenset(
    {
        "applied",
        "asset",
        "changed_keys",
        "channel",
        "click_through",
        "commit",
        "distribution",
        "dpr",
        "effective_percent",
        "effective_size",
        "error_code",
        "error_type",
        "file_count",
        "height",
        "mode",
        "platform",
        "previous_tool",
        "qt_category",
        "qt_line",
        "reason",
        "removed_count",
        "requested_percent",
        "requested_size",
        "scale",
        "screen_count",
        "slot",
        "tool",
        "verbose",
        "version",
        "width",
        "zoom_level",
    }
)

_STANDARD_RECORD_ATTRS: frozenset[str] = frozenset(
    logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys()
) | {"message", "asctime", "event", "ospr_fields"}

# Regex redaction rules (defense in depth)
_WIN_USER_PATH_RE: re.Pattern[str] = re.compile(
    r"""[A-Za-z]:(?:\\|/)+Users(?:\\|/)+[^\\/\s'"`<>|,;)]+""",
    re.IGNORECASE,
)
_MAC_USER_PATH_RE: re.Pattern[str] = re.compile(
    r"""(?<![A-Za-z0-9_])/Users/[^/\s'"`<>|,;)]+"""
)
_LINUX_USER_PATH_RE: re.Pattern[str] = re.compile(
    r"""(?<![A-Za-z0-9_])/home/[^/\s'"`<>|,;)]+"""
)
_URI_CRED_RE: re.Pattern[str] = re.compile(
    r"([A-Za-z][A-Za-z0-9+.-]*://)([^/\s:@]+(?::[^/\s@]*)?)@"
)
_EMAIL_RE: re.Pattern[str] = re.compile(
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
)
_BEARER_TOKEN_RE: re.Pattern[str] = re.compile(
    r"(?i)\b(Bearer|Token)\s+[A-Za-z0-9._~+/=-]{8,}"
)
_KEY_VALUE_SECRET_RE: re.Pattern[str] = re.compile(
    r"""(?i)\b(api[_-]?key|access[_-]?token|secret[_-]?key|auth[_-]?token|refresh[_-]?token|password|passwd)\s*([:=])\s*['"]?[^\s'",;}{]{4,}['"]?"""
)
_KNOWN_TOKEN_PREFIX_RE: re.Pattern[str] = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{16,})\b"
)
_EVENT_SANITIZE_RE: re.Pattern[str] = re.compile(r"[^a-zA-Z0-9_.-]+")

_ONCE_LOCK: threading.Lock = threading.Lock()
_EMITTED_ONCE_KEYS: set[str] = set()
_CONTROLLER_LOCK: threading.RLock = threading.RLock()
_ACTIVE_CONTROLLER: DiagnosticLoggingController | None = None
_QT_HANDLER_STATE = threading.local()


def _detect_home_dir() -> str | None:
    """Return the current user's home directory string, or None if unavailable."""
    try:
        raw: str = str(Path.home())
        return raw if raw else None
    except RuntimeError:
        return None


def _detect_usernames(home_dir: str | None) -> tuple[str, ...]:
    """Return candidate OS username tokens for path-segment redaction."""
    candidates: list[str] = []
    if home_dir:
        home_name: str = Path(home_dir).name.strip()
        if len(home_name) >= 2:
            candidates.append(home_name)
    try:
        user: str = getpass.getuser().strip()
    except (OSError, KeyError, ImportError, RuntimeError):
        user = ""
    if len(user) >= 2 and user not in candidates:
        candidates.append(user)
    return tuple(candidates)


def _truncate_text(text: str, max_chars: int = MAX_LOG_FIELD_CHARS) -> str:
    """Truncate ``text`` strictly to at most ``max_chars`` characters."""
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    if max_chars <= len(_TRUNCATION_SUFFIX):
        return text[:max_chars]
    return text[: max_chars - len(_TRUNCATION_SUFFIX)] + _TRUNCATION_SUFFIX


def redact_text(
    text: str,
    *,
    home_dir: str | None = None,
    username: str | None = None,
    max_chars: int = MAX_LOG_FIELD_CHARS,
) -> str:
    """Redact user paths, usernames, credentials, emails, and tokens from ``text``."""
    if not text:
        return ""

    result: str = text
    resolved_home: str | None = home_dir if home_dir is not None else _detect_home_dir()
    if resolved_home:
        normalized_fwd: str = resolved_home.replace("\\", "/").rstrip("/")
        normalized_bwd: str = resolved_home.replace("/", "\\").rstrip("\\")
        flags: int = re.IGNORECASE if sys.platform in ("win32", "darwin") else 0
        variants: list[str] = []
        for variant in (
            resolved_home,
            normalized_fwd,
            normalized_bwd,
            normalized_bwd.replace("\\", "\\\\"),
        ):
            if variant and variant not in variants:
                variants.append(variant)
        for variant in sorted(variants, key=len, reverse=True):
            result = re.sub(re.escape(variant), "<HOME>", result, flags=flags)

    result = _WIN_USER_PATH_RE.sub("<USER_PATH>", result)
    result = _MAC_USER_PATH_RE.sub("<USER_PATH>", result)
    result = _LINUX_USER_PATH_RE.sub("<USER_PATH>", result)

    usernames: tuple[str, ...] = (
        (username,)
        if username is not None and len(username) >= 2
        else _detect_usernames(resolved_home)
    )
    user_flags: int = re.IGNORECASE if sys.platform in ("win32", "darwin") else 0
    for uname in usernames:
        pattern = re.compile(
            rf"""([/\\]){re.escape(uname)}(?=[/\\\s'"`<>|,;:)]|$)""",
            flags=user_flags,
        )
        result = pattern.sub(r"\1<USER>", result)

    result = _URI_CRED_RE.sub(r"\1<REDACTED>@", result)
    result = _EMAIL_RE.sub("<REDACTED_EMAIL>", result)
    result = _BEARER_TOKEN_RE.sub(r"\1 <REDACTED_TOKEN>", result)
    result = _KEY_VALUE_SECRET_RE.sub(r"\1\2<REDACTED_TOKEN>", result)
    result = _KNOWN_TOKEN_PREFIX_RE.sub("<REDACTED_TOKEN>", result)

    return _truncate_text(result, max_chars=max_chars)


def _sanitize_field_value(
    value: Any,
    *,
    home_dir: str | None = None,
    username: str | None = None,
) -> Any:
    """Convert an allowlisted field value into a JSON-safe redacted primitive."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, str):
        return redact_text(value, home_dir=home_dir, username=username, max_chars=512)
    if isinstance(value, (list, tuple)):
        sanitized_items: list[Any] = []
        for item in value[:32]:
            if isinstance(item, (bool, int, str)) or item is None:
                sanitized_items.append(
                    _sanitize_field_value(item, home_dir=home_dir, username=username)
                )
            elif isinstance(item, float) and math.isfinite(item):
                sanitized_items.append(item)
        return sanitized_items
    return redact_text(str(value), home_dir=home_dir, username=username, max_chars=256)


class RedactingFilter(logging.Filter):
    """Defense-in-depth logging filter redacting PII/paths and enforcing field allowlist."""

    def __init__(
        self,
        *,
        home_dir: str | None = None,
        username: str | None = None,
        max_chars: int = MAX_LOG_FIELD_CHARS,
    ) -> None:
        super().__init__()
        self._home_dir: str | None = home_dir
        self._username: str | None = username
        self._max_chars: int = max_chars

    def filter(self, record: logging.LogRecord) -> bool:
        """Redact message, traceback, and filter structured metadata against allowlist."""
        try:
            raw_message: str = record.getMessage()
        except Exception:  # noqa: BLE001
            raw_message = str(record.msg)

        record.msg = redact_text(
            raw_message,
            home_dir=self._home_dir,
            username=self._username,
            max_chars=self._max_chars,
        )
        record.args = ()

        # Collect candidate fields from record.ospr_fields, record.fields, or extra attrs.
        collected: dict[str, Any] = {}
        for attr_name in ("ospr_fields", "fields"):
            maybe_map: object = record.__dict__.get(attr_name)
            if isinstance(maybe_map, Mapping):
                for key, val in maybe_map.items():
                    if isinstance(key, str) and key in ALLOWED_LOG_FIELDS:
                        collected[key] = _sanitize_field_value(
                            val,
                            home_dir=self._home_dir,
                            username=self._username,
                        )

        extra_keys: list[str] = [
            key for key in record.__dict__ if key not in _STANDARD_RECORD_ATTRS
        ]
        for key in extra_keys:
            val = record.__dict__.pop(key)
            if key == "fields":
                continue
            if key in ALLOWED_LOG_FIELDS and key not in collected:
                collected[key] = _sanitize_field_value(
                    val,
                    home_dir=self._home_dir,
                    username=self._username,
                )

        record.ospr_fields = collected

        raw_event: object = record.__dict__.get("event", "log")
        if isinstance(raw_event, str) and raw_event.strip():
            clean_event = _EVENT_SANITIZE_RE.sub("_", raw_event.strip())[:64]
            record.event = clean_event or "log"
        else:
            record.event = "log"

        if record.exc_info:
            formatted_exc = "".join(traceback.format_exception(*record.exc_info))
            record.exc_text = redact_text(
                formatted_exc,
                home_dir=self._home_dir,
                username=self._username,
                max_chars=self._max_chars,
            )
            record.exc_info = None
        elif isinstance(record.exc_text, str) and record.exc_text:
            record.exc_text = redact_text(
                record.exc_text,
                home_dir=self._home_dir,
                username=self._username,
                max_chars=self._max_chars,
            )

        return True


class JsonLinesFormatter(logging.Formatter):
    """Formats every OSPR log record as a strictly single-line UTF-8 JSON object."""

    def __init__(self, session_id: str) -> None:
        super().__init__()
        self._session_id: str = session_id

    def format(self, record: logging.LogRecord) -> str:
        """Render ``record`` as a single-line JSON Lines string with zero raw newlines."""
        ts: str = (
            datetime.fromtimestamp(record.created, tz=timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%S.%f"
            )[:-3]
            + "Z"
        )
        raw_event: object = getattr(record, "event", "log")
        event_name: str = str(raw_event) if isinstance(raw_event, str) else "log"

        message: str = record.getMessage()
        fields: object = getattr(record, "ospr_fields", None)

        payload: dict[str, Any] = {
            "ts": ts,
            "session": self._session_id,
            "level": record.levelname,
            "logger": record.name,
            "event": event_name,
            "msg": message,
        }
        if isinstance(fields, dict) and fields:
            payload["fields"] = fields

        exc_text: str | None = record.exc_text
        if not exc_text and record.exc_info:
            exc_text = "".join(traceback.format_exception(*record.exc_info))
        if exc_text:
            payload["exc"] = exc_text

        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


class _StderrHumanFormatter(logging.Formatter):
    """Compact single-line stderr formatter for unfrozen development sessions."""

    def format(self, record: logging.LogRecord) -> str:
        ts: str = (
            datetime.fromtimestamp(record.created, tz=timezone.utc).strftime(
                "%H:%M:%S.%f"
            )[:-3]
            + "Z"
        )
        event_name: str = str(getattr(record, "event", "log"))
        message: str = record.getMessage().replace("\r", "\\r").replace("\n", "\\n")
        fields: object = getattr(record, "ospr_fields", None)
        suffix: str = ""
        if isinstance(fields, dict) and fields:
            suffix = " " + json.dumps(fields, ensure_ascii=False, separators=(",", ":"))
        return (
            f"[{ts}] {record.levelname} {record.name} ({event_name}): {message}{suffix}"
        )


def _ensure_secure_dir(path: Path) -> None:
    """Create ``path`` lazily and restrict permissions to ``0o700`` on POSIX."""
    path.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        try:
            path.chmod(0o700)
        except OSError:
            pass


def is_ospr_log_filename(filename: str) -> bool:
    """Return True iff ``filename`` matches OSPR's bounded log or crash filenames."""
    return (
        filename == LOG_FILENAME
        or filename == CRASH_LOG_FILENAME
        or filename.startswith(f"{LOG_FILENAME}.")
    )


def _open_secure_append(path: Path) -> TextIOWrapper:
    """Open ``path`` for UTF-8 append, rejecting symlinks and enforcing ``0o600`` on POSIX."""
    _ensure_secure_dir(path.parent)
    if sys.platform != "win32":
        open_flags: int = os.O_WRONLY | os.O_CREAT | os.O_APPEND
        if hasattr(os, "O_NOFOLLOW"):
            open_flags |= os.O_NOFOLLOW
        fd: int = os.open(
            str(path),
            open_flags,
            0o600,
        )
        try:
            os.chmod(fd, 0o600)
        except OSError:
            pass
        return os.fdopen(fd, "a", encoding="utf-8")
    if path.is_symlink():
        raise OSError(f"Refusing to append to symlinked log file: {path.name}")
    return path.open("a", encoding="utf-8")


class _SecureRotatingFileHandler(logging.handlers.RotatingFileHandler):
    """Lazy, OSError-resilient RotatingFileHandler with POSIX 0o700/0o600 modes."""

    def __init__(
        self,
        filename: Path,
        *,
        max_bytes: int = MAX_LOG_FILE_BYTES,
        backup_count: int = LOG_BACKUP_COUNT,
    ) -> None:
        super().__init__(
            filename=str(filename),
            mode="a",
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
            delay=True,
        )

    def _open(self) -> TextIOWrapper:
        return _open_secure_append(Path(self.baseFilename))

    def doRollover(self) -> None:
        try:
            super().doRollover()
            if sys.platform != "win32":
                base = Path(self.baseFilename)
                for candidate in (
                    base,
                    *(Path(f"{base}.{i}") for i in range(1, self.backupCount + 1)),
                ):
                    if candidate.is_file():
                        try:
                            candidate.chmod(0o600)
                        except OSError:
                            pass
        except OSError:
            pass

    def emit(self, record: logging.LogRecord) -> None:
        try:
            super().emit(record)
        except OSError:
            pass


def get_user_log_dir() -> Path | None:
    """Return the OS-standard per-user OSPR log directory without creating it.

    - Windows: ``%LOCALAPPDATA%\\OSPR\\logs`` (via ``AppLocalDataLocation``)
    - macOS: ``~/Library/Logs/OSPR``
    - Linux / POSIX: ``$XDG_STATE_HOME/OSPR/logs`` (when absolute) or
      ``~/.local/state/OSPR/logs``
    """
    if sys.platform == "win32":
        raw_local: str = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation
        ).strip()
        if not raw_local:
            return None
        return Path(raw_local) / "logs"

    if sys.platform == "darwin":
        try:
            return Path.home() / "Library" / "Logs" / "OSPR"
        except RuntimeError:
            return None

    xdg_state: str = (
        QProcessEnvironment.systemEnvironment().value("XDG_STATE_HOME", "").strip()
    )
    if xdg_state:
        xdg_path = Path(xdg_state)
        if xdg_path.is_absolute():
            return xdg_path / "OSPR" / "logs"

    try:
        return Path.home() / ".local" / "state" / "OSPR" / "logs"
    except RuntimeError:
        return None


def cap_crash_log(
    log_dir: Path,
    *,
    max_bytes: int = MAX_CRASH_LOG_BYTES,
) -> bool:
    """Truncate ``crash.log`` to the newest ``max_bytes`` if it exceeds the cap."""
    crash_path: Path = log_dir / CRASH_LOG_FILENAME
    try:
        st = crash_path.lstat()
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode) or st.st_size <= max_bytes:
        return False
    try:
        data: bytes = crash_path.read_bytes()
        trimmed: bytes = data[-max_bytes:]
        crash_path.write_bytes(trimmed)
        if sys.platform != "win32":
            try:
                crash_path.chmod(0o600)
            except OSError:
                pass
        return True
    except OSError:
        return False


def cleanup_old_logs(
    log_dir: Path | None,
    *,
    max_age_days: int = LOG_RETENTION_DAYS,
    now_timestamp: float | None = None,
) -> int:
    """Delete rotated backups and ``crash.log`` older than ``max_age_days``.

    Runs strictly when ``log_dir`` already exists (never creates directories)
    and never raises ``OSError`` on failure. Also enforces the 256 KiB cap on
    ``crash.log``.
    """
    if log_dir is None or not log_dir.is_dir():
        return 0

    now: float = time.time() if now_timestamp is None else now_timestamp
    cutoff: float = now - (max_age_days * 86_400)
    removed: int = 0

    try:
        entries = list(log_dir.iterdir())
    except OSError:
        return 0

    for entry in entries:
        name: str = entry.name
        is_target: bool = name == CRASH_LOG_FILENAME or name.startswith(
            f"{LOG_FILENAME}."
        )
        if not is_target:
            continue
        try:
            st = entry.lstat()
            if stat.S_ISREG(st.st_mode) and st.st_mtime < cutoff:
                entry.unlink()
                removed += 1
        except OSError:
            continue

    cap_crash_log(log_dir)
    return removed


def reset_log_once_cache() -> None:
    """Clear the per-session ``log_once`` deduplication keys."""
    with _ONCE_LOCK:
        _EMITTED_ONCE_KEYS.clear()


def log_event(
    logger: logging.Logger,
    level: int,
    event: str,
    msg: str,
    *,
    fields: Mapping[str, Any] | None = None,
    exc_info: Any = None,
) -> None:
    """Emit a structured OSPR log record with ``event`` and allowlisted ``fields``."""
    extra: dict[str, Any] = {"event": event}
    if fields:
        extra["ospr_fields"] = dict(fields)
    logger.log(level, msg, extra=extra, exc_info=exc_info)


def log_once(
    logger: logging.Logger,
    level: int,
    key: str,
    msg: str,
    *,
    event: str = "log",
    fields: Mapping[str, Any] | None = None,
    exc_info: Any = None,
) -> bool:
    """Emit a structured log record at most once per session for ``key``."""
    with _ONCE_LOCK:
        if key in _EMITTED_ONCE_KEYS:
            return False
        _EMITTED_ONCE_KEYS.add(key)
    log_event(logger, level, event, msg, fields=fields, exc_info=exc_info)
    return True


def _map_qt_msg_level(msg_type: QtMsgType) -> int:
    """Map Qt message severity to Python logging levels (ADR 11)."""
    if msg_type == QtMsgType.QtWarningMsg:
        return logging.WARNING
    if msg_type == QtMsgType.QtCriticalMsg:
        return logging.ERROR
    if msg_type == QtMsgType.QtFatalMsg:
        return logging.CRITICAL
    return logging.DEBUG


class DiagnosticLoggingController:
    """Manages OSPR's ``ospr`` logger hierarchy, lazy rotating file handler, and hooks."""

    def __init__(
        self,
        *,
        log_dir: Path | None,
        enable_file_logging: bool,
        verbose: bool,
        debug_log_override: bool,
        install_hooks: bool,
        max_bytes: int = MAX_LOG_FILE_BYTES,
        backup_count: int = LOG_BACKUP_COUNT,
    ) -> None:
        self._session_id: str = secrets.token_hex(4)
        self._log_dir: Path | None = log_dir
        self._enable_file_logging: bool = enable_file_logging
        self._persisted_verbose: bool = bool(verbose)
        self._debug_log_override: bool = bool(debug_log_override)
        self._max_bytes: int = max_bytes
        self._backup_count: int = backup_count

        self._logger: logging.Logger = logging.getLogger(OSPR_LOGGER_NAME)
        self._logger.propagate = False

        self._redacting_filter: RedactingFilter = RedactingFilter()
        self._json_formatter: JsonLinesFormatter = JsonLinesFormatter(self._session_id)

        self._file_handler: _SecureRotatingFileHandler | None = None
        self._stderr_handler: logging.Handler | None = None
        self._null_handler: logging.NullHandler | None = None
        self._crash_log_file: TextIOWrapper | None = None
        self._faulthandler_active: bool = False
        self._is_shut_down: bool = False

        self._hooks_installed: bool = False
        self._previous_sys_excepthook: (
            Callable[[type[BaseException], BaseException, TracebackType | None], Any]
            | None
        ) = None
        self._previous_threading_excepthook: (
            Callable[[threading.ExceptHookArgs], Any] | None
        ) = None
        self._previous_qt_handler: Any = None

        self._initialize_handlers()
        if install_hooks:
            self._install_hooks()
        self.set_verbose(self._persisted_verbose)

    @property
    def session_id(self) -> str:
        """Return the random 8-hex-char per-launch session token."""
        return self._session_id

    @property
    def log_dir(self) -> Path | None:
        """Return the configured per-user log directory, or None if unavailable."""
        return self._log_dir

    @property
    def logger(self) -> logging.Logger:
        """Return the root ``ospr`` logger managed by this controller."""
        return self._logger

    @property
    def verbose_enabled(self) -> bool:
        """Return True when verbose ``DEBUG`` logging is active (persisted or CLI)."""
        return self._persisted_verbose or self._debug_log_override

    @property
    def debug_log_override(self) -> bool:
        """Return True when ``--debug-log`` forced verbose logging for this session."""
        return self._debug_log_override

    @property
    def is_file_logging_active(self) -> bool:
        """Return True when a rotating file handler is attached."""
        return self._file_handler is not None

    @property
    def is_faulthandler_active(self) -> bool:
        """Return True when ``faulthandler`` is actively bound to ``crash.log``."""
        return self._faulthandler_active

    def _effective_level(self) -> int:
        return logging.DEBUG if self.verbose_enabled else logging.WARNING

    def _attach_file_handler(self) -> None:
        """Attach a fresh lazy rotating file handler, falling back cleanly on OSError."""
        if not self._enable_file_logging or self._log_dir is None:
            return
        try:
            handler = _SecureRotatingFileHandler(
                self._log_dir / LOG_FILENAME,
                max_bytes=self._max_bytes,
                backup_count=self._backup_count,
            )
            handler.setLevel(self._effective_level())
            handler.addFilter(self._redacting_filter)
            handler.setFormatter(self._json_formatter)
            self._logger.addHandler(handler)
            self._file_handler = handler
        except OSError:
            self._file_handler = None

    def _initialize_handlers(self) -> None:
        """Clear stale handlers and attach lazy file, dev stderr, or NullHandler."""
        for existing in list(self._logger.handlers):
            self._logger.removeHandler(existing)
            try:
                existing.close()
            except OSError:
                pass

        if self._enable_file_logging and self._log_dir is not None:
            if self._log_dir.is_dir():
                cleanup_old_logs(self._log_dir)
            self._attach_file_handler()

        is_frozen: bool = bool(getattr(sys, "frozen", False))
        if (not is_frozen and sys.stderr is not None) or (
            self._debug_log_override and sys.stderr is not None
        ):
            stderr_handler: logging.StreamHandler[Any] = logging.StreamHandler(
                sys.stderr
            )
            stderr_handler.setLevel(self._effective_level())
            stderr_handler.addFilter(self._redacting_filter)
            stderr_handler.setFormatter(_StderrHumanFormatter())
            self._logger.addHandler(stderr_handler)
            self._stderr_handler = stderr_handler

        if self._file_handler is None and self._stderr_handler is None:
            null_handler = logging.NullHandler()
            self._logger.addHandler(null_handler)
            self._null_handler = null_handler

        self._logger.setLevel(self._effective_level())

    def _enable_faulthandler(self) -> None:
        """Enable ``faulthandler`` targeting ``crash.log`` when verbose file logging runs."""
        if self._faulthandler_active or not self._enable_file_logging:
            return
        if self._log_dir is None:
            return
        crash_handle: TextIOWrapper | None = None
        try:
            cap_crash_log(self._log_dir)
            crash_handle = _open_secure_append(self._log_dir / CRASH_LOG_FILENAME)
            faulthandler.enable(file=crash_handle, all_threads=True)
            self._crash_log_file = crash_handle
            self._faulthandler_active = True
        except (OSError, RuntimeError, ValueError):
            if crash_handle is not None:
                try:
                    crash_handle.close()
                except OSError:
                    pass
            self._crash_log_file = None
            self._faulthandler_active = False

    def _disable_faulthandler(self) -> None:
        """Disable ``faulthandler`` and close ``crash.log`` cleanly."""
        if self._faulthandler_active:
            try:
                faulthandler.disable()
            except (OSError, RuntimeError, ValueError):
                pass
            self._faulthandler_active = False
        if self._crash_log_file is not None:
            try:
                self._crash_log_file.flush()
                self._crash_log_file.close()
            except OSError:
                pass
            self._crash_log_file = None

    def set_verbose(self, enabled: bool) -> None:
        """Switch runtime verbosity between ``WARNING`` and ``DEBUG`` live."""
        if self._is_shut_down:
            return
        self._persisted_verbose = bool(enabled)
        level: int = self._effective_level()
        self._logger.setLevel(level)
        if self._file_handler is not None:
            self._file_handler.setLevel(level)
        if self._stderr_handler is not None:
            self._stderr_handler.setLevel(level)

        if self.verbose_enabled:
            self._enable_faulthandler()
        else:
            self._disable_faulthandler()

    def _install_hooks(self) -> None:
        """Install sys, threading, and Qt message capture hooks."""
        if self._hooks_installed:
            return

        self._previous_sys_excepthook = sys.excepthook
        self._previous_threading_excepthook = threading.excepthook

        def _sys_hook(
            exc_type: type[BaseException],
            exc_value: BaseException,
            exc_tb: TracebackType | None,
        ) -> None:
            if not issubclass(exc_type, KeyboardInterrupt):
                log_event(
                    self._logger,
                    logging.CRITICAL,
                    "unhandled_exception",
                    f"Unhandled exception: {exc_type.__name__}",
                    fields={"error_type": exc_type.__name__},
                    exc_info=(exc_type, exc_value, exc_tb),
                )
                self.flush()
            if self._previous_sys_excepthook is not None:
                self._previous_sys_excepthook(exc_type, exc_value, exc_tb)

        def _threading_hook(args: threading.ExceptHookArgs) -> None:
            exc_type = args.exc_type
            if not issubclass(exc_type, SystemExit):
                log_event(
                    self._logger,
                    logging.CRITICAL,
                    "unhandled_thread_exception",
                    f"Unhandled thread exception: {exc_type.__name__}",
                    fields={"error_type": exc_type.__name__},
                    exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
                )
                self.flush()
            if self._previous_threading_excepthook is not None:
                self._previous_threading_excepthook(args)

        qt_logger = logging.getLogger(f"{OSPR_LOGGER_NAME}.qt")

        def _qt_message_handler(
            msg_type: QtMsgType,
            context: QMessageLogContext,
            message: str,
        ) -> None:
            if getattr(_QT_HANDLER_STATE, "in_handler", False):
                return
            _QT_HANDLER_STATE.in_handler = True
            try:
                py_level: int = _map_qt_msg_level(msg_type)
                if not qt_logger.isEnabledFor(py_level):
                    return
                category: str = (
                    str(context.category)
                    if context is not None and context.category
                    else "default"
                )
                fields: dict[str, Any] = {"qt_category": category}
                if (
                    context is not None
                    and isinstance(context.line, int)
                    and context.line > 0
                ):
                    fields["qt_line"] = context.line
                log_event(
                    qt_logger,
                    py_level,
                    "qt_message",
                    str(message),
                    fields=fields,
                )
            finally:
                _QT_HANDLER_STATE.in_handler = False

        sys.excepthook = _sys_hook
        threading.excepthook = _threading_hook
        self._previous_qt_handler = qInstallMessageHandler(_qt_message_handler)
        self._hooks_installed = True

    def _restore_hooks(self) -> None:
        """Restore prior sys, threading, and Qt message hooks."""
        if not self._hooks_installed:
            return
        if self._previous_sys_excepthook is not None:
            sys.excepthook = self._previous_sys_excepthook
            self._previous_sys_excepthook = None
        if self._previous_threading_excepthook is not None:
            threading.excepthook = self._previous_threading_excepthook
            self._previous_threading_excepthook = None
        qInstallMessageHandler(self._previous_qt_handler)
        self._previous_qt_handler = None
        self._hooks_installed = False

    def flush(self) -> None:
        """Flush all active handlers and ``crash.log`` without raising OSError."""
        for handler in (self._file_handler, self._stderr_handler):
            if handler is not None:
                try:
                    handler.flush()
                except OSError:
                    pass
        if self._crash_log_file is not None:
            try:
                self._crash_log_file.flush()
            except OSError:
                pass

    def clear_logs(self) -> int:
        """Flush/close active log handles, remove log files, and reset lazy handler."""
        self.flush()
        self._disable_faulthandler()

        if self._file_handler is not None:
            self._logger.removeHandler(self._file_handler)
            try:
                self._file_handler.close()
            except OSError:
                pass
            self._file_handler = None

        removed: int = 0
        if self._log_dir is not None and self._log_dir.is_dir():
            try:
                entries = list(self._log_dir.iterdir())
            except OSError:
                entries = []
            for entry in entries:
                if not is_ospr_log_filename(entry.name):
                    continue
                try:
                    st = entry.lstat()
                    if stat.S_ISREG(st.st_mode):
                        entry.unlink()
                        removed += 1
                except OSError:
                    continue

        if not self._is_shut_down:
            self._attach_file_handler()
            if self._file_handler is None and self._stderr_handler is None:
                if self._null_handler is None:
                    self._null_handler = logging.NullHandler()
                    self._logger.addHandler(self._null_handler)

        return removed

    def shutdown(self) -> None:
        """Restore hooks, disable faulthandler, flush, and detach all handlers."""
        if self._is_shut_down:
            return
        self._is_shut_down = True
        self.flush()
        self._restore_hooks()
        self._disable_faulthandler()

        for handler in (self._file_handler, self._stderr_handler, self._null_handler):
            if handler is not None:
                if handler in self._logger.handlers:
                    self._logger.removeHandler(handler)
                try:
                    handler.close()
                except OSError:
                    pass

        self._file_handler = None
        self._stderr_handler = None
        self._null_handler = None
        reset_log_once_cache()

        global _ACTIVE_CONTROLLER
        with _CONTROLLER_LOCK:
            if _ACTIVE_CONTROLLER is self:
                _ACTIVE_CONTROLLER = None


def setup_diagnostic_logging(
    *,
    log_dir: Path | None = None,
    enable_file_logging: bool = True,
    verbose: bool = False,
    debug_log_override: bool = False,
    install_hooks: bool = True,
    max_bytes: int = MAX_LOG_FILE_BYTES,
    backup_count: int = LOG_BACKUP_COUNT,
) -> DiagnosticLoggingController:
    """Configure OSPR's offline diagnostic logging subsystem and return its controller."""
    global _ACTIVE_CONTROLLER
    with _CONTROLLER_LOCK:
        previous = _ACTIVE_CONTROLLER
        _ACTIVE_CONTROLLER = None
    if previous is not None:
        previous.shutdown()

    resolved_dir: Path | None = (
        Path(log_dir)
        if log_dir is not None
        else (get_user_log_dir() if enable_file_logging else None)
    )
    controller = DiagnosticLoggingController(
        log_dir=resolved_dir,
        enable_file_logging=enable_file_logging,
        verbose=verbose,
        debug_log_override=debug_log_override,
        install_hooks=install_hooks,
        max_bytes=max_bytes,
        backup_count=backup_count,
    )
    with _CONTROLLER_LOCK:
        _ACTIVE_CONTROLLER = controller
    return controller


def get_active_logging_controller() -> DiagnosticLoggingController | None:
    """Return the currently active ``DiagnosticLoggingController``, or None."""
    with _CONTROLLER_LOCK:
        return _ACTIVE_CONTROLLER


__all__: list[str] = [
    "ALLOWED_LOG_FIELDS",
    "CRASH_LOG_FILENAME",
    "LOG_BACKUP_COUNT",
    "LOG_FILENAME",
    "LOG_RETENTION_DAYS",
    "MAX_CRASH_LOG_BYTES",
    "MAX_LOG_FIELD_CHARS",
    "MAX_LOG_FILE_BYTES",
    "OSPR_LOGGER_NAME",
    "DiagnosticLoggingController",
    "JsonLinesFormatter",
    "RedactingFilter",
    "cap_crash_log",
    "cleanup_old_logs",
    "get_active_logging_controller",
    "get_user_log_dir",
    "is_ospr_log_filename",
    "log_event",
    "log_once",
    "redact_text",
    "reset_log_once_cache",
    "setup_diagnostic_logging",
]
