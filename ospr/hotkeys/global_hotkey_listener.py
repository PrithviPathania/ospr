"""Global keyboard hotkey listener for OSPR using pynput and PySide6 signals."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pynput import keyboard
from PySide6.QtCore import QObject, Signal


@dataclass(frozen=True, slots=True)
class HotkeyBindings:
    """Configurable global key bindings for OSPR actions.

    Strictly covers only the eight configured function keys:
    Toggle Drawing (F1), Toggle Ruler (F2), Clear All (F3), Toggle Crosshair (F4),
    Toggle Hide All Markings (F5), Toggle Hide Pen (F6), Toggle Hide Rulers (F7),
    and Toggle Hide Crosshairs (F8). Undo and Redo are intentionally never bound.
    """

    toggle_drawing: keyboard.Key = keyboard.Key.f1
    toggle_ruler: keyboard.Key = keyboard.Key.f2
    clear_all: keyboard.Key = keyboard.Key.f3
    toggle_crosshair: keyboard.Key = keyboard.Key.f4
    toggle_hide_all: keyboard.Key = keyboard.Key.f5
    toggle_hide_pen: keyboard.Key = keyboard.Key.f6
    toggle_hide_ruler: keyboard.Key = keyboard.Key.f7
    toggle_hide_crosshair: keyboard.Key = keyboard.Key.f8

    def __post_init__(self) -> None:
        """Validate that all eight configured hotkeys are distinct."""
        configured_keys: tuple[keyboard.Key, ...] = (
            self.toggle_drawing,
            self.toggle_ruler,
            self.clear_all,
            self.toggle_crosshair,
            self.toggle_hide_all,
            self.toggle_hide_pen,
            self.toggle_hide_ruler,
            self.toggle_hide_crosshair,
        )
        if len(set(configured_keys)) != len(configured_keys):
            raise ValueError("All configured HotkeyBindings keys must be distinct.")


class GlobalHotkeyListener(QObject):
    """Listens for system-wide OSPR hotkeys on a daemon thread and emits Qt signals.

    Security & Privacy Contract:
        - Communicates with the Qt UI strictly through typed Qt signals.
        - Matches ONLY the eight configured keys in ``HotkeyBindings``.
        - Immediately ignores and NEVER stores, caches, logs, or forwards any other key.
        - Never registers Undo or Redo hotkeys.
    """

    toggle_drawing_mode_requested: Signal = Signal()
    toggle_ruler_mode_requested: Signal = Signal()
    clear_canvas_requested: Signal = Signal()
    toggle_crosshair_mode_requested: Signal = Signal()
    toggle_hide_all_requested: Signal = Signal()
    toggle_hide_pen_requested: Signal = Signal()
    toggle_hide_ruler_requested: Signal = Signal()
    toggle_hide_crosshair_requested: Signal = Signal()

    def __init__(
        self,
        bindings: HotkeyBindings | None = None,
        parent_object: QObject | None = None,
        listener_factory: Callable[..., Any] | None = None,
    ) -> None:
        """Initialize the global hotkey listener.

        Args:
            bindings: Optional configurable HotkeyBindings (defaults to F1–F8).
            parent_object: Optional parent QObject.
            listener_factory: Optional factory for creating the pynput keyboard
                listener (defaults to ``pynput.keyboard.Listener``).
        """
        super().__init__(parent_object)
        self._bindings: HotkeyBindings = (
            bindings if bindings is not None else HotkeyBindings()
        )
        self._listener_factory: Callable[..., Any] = (
            listener_factory if listener_factory is not None else keyboard.Listener
        )
        self._listener: Any | None = None
        self._is_listening: bool = False
        self._lock: threading.Lock = threading.Lock()

    @property
    def bindings(self) -> HotkeyBindings:
        """Return the active immutable HotkeyBindings configuration."""
        return self._bindings

    @property
    def is_listening(self) -> bool:
        """Return True when the background daemon listener thread is active."""
        return self._is_listening

    @property
    def listener_thread(self) -> Any | None:
        """Return the underlying pynput listener thread while active, or None."""
        return self._listener

    def _handle_key_press(self, key: keyboard.Key | keyboard.KeyCode | None) -> None:
        """Dispatch Qt signals exclusively for the eight configured hotkeys.

        Any key not matching ``HotkeyBindings`` is ignored immediately and is
        never stored or inspected.
        """
        if key == self._bindings.toggle_drawing:
            self.toggle_drawing_mode_requested.emit()
        elif key == self._bindings.toggle_ruler:
            self.toggle_ruler_mode_requested.emit()
        elif key == self._bindings.clear_all:
            self.clear_canvas_requested.emit()
        elif key == self._bindings.toggle_crosshair:
            self.toggle_crosshair_mode_requested.emit()
        elif key == self._bindings.toggle_hide_all:
            self.toggle_hide_all_requested.emit()
        elif key == self._bindings.toggle_hide_pen:
            self.toggle_hide_pen_requested.emit()
        elif key == self._bindings.toggle_hide_ruler:
            self.toggle_hide_ruler_requested.emit()
        elif key == self._bindings.toggle_hide_crosshair:
            self.toggle_hide_crosshair_requested.emit()

    def start(self) -> None:
        """Start the pynput keyboard listener on a daemon thread."""
        with self._lock:
            if self._is_listening:
                return
            listener: Any = self._listener_factory(on_press=self._handle_key_press)
            listener.daemon = True
            listener.start()
            self._listener = listener
            self._is_listening = True

    def stop(self) -> None:
        """Stop the background pynput listener thread cleanly."""
        with self._lock:
            if not self._is_listening:
                return
            listener: Any | None = self._listener
            self._listener = None
            self._is_listening = False

        if listener is not None:
            listener.stop()
            if (
                isinstance(listener, threading.Thread)
                and listener is not threading.current_thread()
                and listener.is_alive()
            ):
                listener.join(timeout=1.0)
