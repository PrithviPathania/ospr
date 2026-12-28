"""Deterministic, offline, zero-subprocess version and build metadata (ADR 9)."""

from __future__ import annotations

import importlib
import importlib.metadata
import platform
import sys
from dataclasses import dataclass

from ospr import __version__

DEFAULT_GIT_COMMIT: str = "dev"
DEFAULT_BUILD_NUMBER: str = "local"
DEFAULT_BUILD_DATE: str = "source"
DEFAULT_BUILD_CHANNEL: str = "dev"
VALID_BUILD_CHANNELS: frozenset[str] = frozenset({"dev", "nightly", "rc", "release"})


def _read_optional_str(module: object, attribute: str, default: str) -> str:
    """Safely read a non-empty string attribute from an optional module."""
    value: object = getattr(module, attribute, None)
    if isinstance(value, str):
        cleaned: str = value.strip()
        if cleaned:
            return cleaned
    return default


def _detect_pyside_and_qt_versions() -> tuple[str, str]:
    """Lazily query PySide6 and Qt versions without requiring a QApplication."""
    try:
        import PySide6
        from PySide6.QtCore import qVersion

        pyside6_version: str = str(getattr(PySide6, "__version__", "unknown"))
        qt_version: str = str(qVersion())
        return (pyside6_version or "unknown", qt_version or "unknown")
    except ImportError:
        return ("unknown", "unknown")


def _detect_pynput_version() -> str:
    """Query installed pynput package version cleanly, falling back to 'unknown'."""
    try:
        return importlib.metadata.version("pynput")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _build_platform_summary() -> str:
    """Return a privacy-minimal OS/architecture summary (no hostname/username/IDs)."""
    system_name: str = platform.system().strip() or "UnknownOS"
    release_name: str = platform.release().strip()
    machine_name: str = platform.machine().strip() or "unknown"
    os_label: str = f"{system_name} {release_name}".strip()
    return f"{os_label} ({machine_name})"


@dataclass(frozen=True, slots=True)
class BuildInfo:
    """Immutable snapshot of OSPR version, build-time metadata, and runtime info."""

    version: str
    git_commit: str
    build_number: str
    build_date: str
    build_channel: str
    distribution: str
    python_version: str
    pyside6_version: str
    qt_version: str
    pynput_version: str
    platform_summary: str

    def short_label(self) -> str:
        """Return a concise build label for the Settings footer and About badge."""
        if (
            self.git_commit == DEFAULT_GIT_COMMIT
            and self.build_number == DEFAULT_BUILD_NUMBER
        ):
            return f"v{self.version} ({self.build_channel})"

        parts: list[str] = []
        if self.build_channel not in ("release", "dev"):
            if not (self.build_channel == "rc" and "-rc" in self.version.lower()):
                parts.append(self.build_channel)
        if self.build_number and self.build_number != DEFAULT_BUILD_NUMBER:
            parts.append(f"build {self.build_number}")
        if self.git_commit and self.git_commit != DEFAULT_GIT_COMMIT:
            parts.append(self.git_commit)
        if not parts:
            return f"v{self.version}"
        return f"v{self.version} ({', '.join(parts)})"

    def detailed_text(self) -> str:
        """Return a privacy-safe multi-line summary for About, CLI, and bug reports."""
        return (
            f"OSPR {self.version}\n"
            f"Build: {self.build_number} (commit: {self.git_commit}, "
            f"channel: {self.build_channel}, date: {self.build_date}, "
            f"mode: {self.distribution})\n"
            f"Runtime: Python {self.python_version} | PySide6 {self.pyside6_version} "
            f"(Qt {self.qt_version}) | pynput {self.pynput_version}\n"
            f"Platform: {self.platform_summary}"
        )


def get_build_info() -> BuildInfo:
    """Collect version, optional build-time metadata, and non-identifying runtime info.

    Reads the gitignored build-time-generated ``ospr._build_info`` module when
    present, falling back cleanly to explicit development defaults when running
    directly from a source checkout. Never invokes ``subprocess`` or network I/O.
    """
    git_commit: str = DEFAULT_GIT_COMMIT
    build_number: str = DEFAULT_BUILD_NUMBER
    build_date: str = DEFAULT_BUILD_DATE
    build_channel: str = DEFAULT_BUILD_CHANNEL

    try:
        build_info_module = importlib.import_module("ospr._build_info")
    except ImportError:
        build_info_module = None

    if build_info_module is not None:
        git_commit = _read_optional_str(
            build_info_module, "GIT_COMMIT", DEFAULT_GIT_COMMIT
        )
        build_number = _read_optional_str(
            build_info_module, "BUILD_NUMBER", DEFAULT_BUILD_NUMBER
        )
        build_date = _read_optional_str(
            build_info_module, "BUILD_DATE", DEFAULT_BUILD_DATE
        )
        candidate_channel: str = _read_optional_str(
            build_info_module, "BUILD_CHANNEL", DEFAULT_BUILD_CHANNEL
        )
        build_channel = (
            candidate_channel
            if candidate_channel in VALID_BUILD_CHANNELS
            else DEFAULT_BUILD_CHANNEL
        )

    distribution: str = (
        "frozen" if bool(getattr(sys, "frozen", False)) else "source/package"
    )
    pyside6_version, qt_version = _detect_pyside_and_qt_versions()

    return BuildInfo(
        version=__version__,
        git_commit=git_commit,
        build_number=build_number,
        build_date=build_date,
        build_channel=build_channel,
        distribution=distribution,
        python_version=platform.python_version(),
        pyside6_version=pyside6_version,
        qt_version=qt_version,
        pynput_version=_detect_pynput_version(),
        platform_summary=_build_platform_summary(),
    )


__all__: list[str] = [
    "DEFAULT_BUILD_CHANNEL",
    "DEFAULT_BUILD_DATE",
    "DEFAULT_BUILD_NUMBER",
    "DEFAULT_GIT_COMMIT",
    "VALID_BUILD_CHANNELS",
    "BuildInfo",
    "get_build_info",
]
