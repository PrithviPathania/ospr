"""Global keyboard hotkey listener for OSPR using pynput and PySide6 signals."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeAlias

from pynput import keyboard
from PySide6.QtCore import QObject, Signal, SignalInstance

from ospr.diagnostics.logging_setup import log_event

_LOGGER: logging.Logger = logging.getLogger(__name__)

MOD_NONE: int = 0
MOD_CTRL: int = 1 << 0
MOD_ALT: int = 1 << 1
MOD_META: int = 1 << 2
MOD_SHIFT: int = 1 << 3
_NON_SHIFT_MOD_MASK: int = MOD_CTRL | MOD_ALT | MOD_META
_ALL_MOD_MASK: int = MOD_CTRL | MOD_ALT | MOD_META | MOD_SHIFT

# Side-specific internal tracking bits so releasing one side never drops the other.
_MASK_CTRL_L: int = 1 << 0
_MASK_CTRL_R: int = 1 << 1
_MASK_CTRL_GEN: int = 1 << 2
_MASK_ALT_L: int = 1 << 3
_MASK_ALT_R: int = 1 << 4
_MASK_ALT_GEN: int = 1 << 5
_MASK_META_L: int = 1 << 6
_MASK_META_R: int = 1 << 7
_MASK_META_GEN: int = 1 << 8
_MASK_SHIFT_L: int = 1 << 9
_MASK_SHIFT_R: int = 1 << 10
_MASK_SHIFT_GEN: int = 1 << 11

_ALLOWED_FUNCTION_KEY_NAMES: frozenset[str] = frozenset(
    f"f{index}" for index in range(1, 21)
)
_ALLOWED_CHORD_BASE_KEYS: frozenset[str] = (
    _ALLOWED_FUNCTION_KEY_NAMES
    | frozenset(chr(code) for code in range(ord("a"), ord("z") + 1))
    | frozenset(chr(code) for code in range(ord("0"), ord("9") + 1))
)


def _modifier_bit_for_pynput_key(
    key: keyboard.Key | keyboard.KeyCode | None,
) -> tuple[int, int] | None:
    """Return ``(set_mask, clear_mask)`` for a pynput modifier key, or None."""
    if not isinstance(key, keyboard.Key):
        return None
    name: str | None = key.name
    if name == "ctrl_l":
        return (_MASK_CTRL_L, _MASK_CTRL_L)
    if name == "ctrl_r":
        return (_MASK_CTRL_R, _MASK_CTRL_R)
    if name == "ctrl":
        return (
            _MASK_CTRL_GEN,
            _MASK_CTRL_L | _MASK_CTRL_R | _MASK_CTRL_GEN,
        )
    if name == "alt_l":
        return (_MASK_ALT_L, _MASK_ALT_L)
    if name in ("alt_r", "alt_gr"):
        return (_MASK_ALT_R, _MASK_ALT_R)
    if name == "alt":
        return (
            _MASK_ALT_GEN,
            _MASK_ALT_L | _MASK_ALT_R | _MASK_ALT_GEN,
        )
    if name == "cmd_l":
        return (_MASK_META_L, _MASK_META_L)
    if name == "cmd_r":
        return (_MASK_META_R, _MASK_META_R)
    if name == "cmd":
        return (
            _MASK_META_GEN,
            _MASK_META_L | _MASK_META_R | _MASK_META_GEN,
        )
    if name == "shift_l":
        return (_MASK_SHIFT_L, _MASK_SHIFT_L)
    if name == "shift_r":
        return (_MASK_SHIFT_R, _MASK_SHIFT_R)
    if name == "shift":
        return (
            _MASK_SHIFT_GEN,
            _MASK_SHIFT_L | _MASK_SHIFT_R | _MASK_SHIFT_GEN,
        )
    return None


def _modifier_mask_to_flags(mask: int) -> int:
    """Collapse side-specific tracking bits into canonical ``MOD_*`` flags."""
    flags: int = MOD_NONE
    if mask & (_MASK_CTRL_L | _MASK_CTRL_R | _MASK_CTRL_GEN):
        flags |= MOD_CTRL
    if mask & (_MASK_ALT_L | _MASK_ALT_R | _MASK_ALT_GEN):
        flags |= MOD_ALT
    if mask & (_MASK_META_L | _MASK_META_R | _MASK_META_GEN):
        flags |= MOD_META
    if mask & (_MASK_SHIFT_L | _MASK_SHIFT_R | _MASK_SHIFT_GEN):
        flags |= MOD_SHIFT
    return flags


def normalize_pynput_base_key(
    key: keyboard.Key | keyboard.KeyCode | None,
    active_modifiers: int = MOD_NONE,
) -> str | None:
    """Normalize a pynput key event to a canonical lowercase base key token or None.

    Only maps allowlisted function keys (``f1``–``f20``), ASCII letters (``a``–``z``),
    and ASCII digits (``0``–``9``). Handles Ctrl+letter ASCII control codes
    (``\\x01``–``\\x1a``) emitted by X11 and Windows backends.
    """
    if key is None:
        return None
    if isinstance(key, keyboard.Key):
        name: str | None = key.name
        if name in _ALLOWED_FUNCTION_KEY_NAMES:
            return name
        return None
    if isinstance(key, keyboard.KeyCode):
        char: str | None = key.char
        if isinstance(char, str) and len(char) == 1:
            lower_char: str = char.lower()
            if "a" <= lower_char <= "z" or "0" <= lower_char <= "9":
                return lower_char
            code_point: int = ord(char)
            if (active_modifiers & MOD_CTRL) and 1 <= code_point <= 26:
                return chr(ord("a") + code_point - 1)
        vk: int | None = key.vk
        if isinstance(vk, int) and not isinstance(vk, bool):
            if 0x41 <= vk <= 0x5A or 0x61 <= vk <= 0x7A:
                return chr(vk).lower()
            if 0x30 <= vk <= 0x39:
                return chr(vk)
    return None


@dataclass(frozen=True, slots=True)
class HotkeyChord:
    """Immutable validated modifier+key chord binding for global hotkeys (ADR 17).

    Requires at least one non-Shift modifier (``MOD_CTRL``, ``MOD_ALT``, or
    ``MOD_META``) paired with an allowlisted canonical base key (``f1``–``f20``,
    ``a``–``z``, or ``0``–``9``).
    """

    modifiers: int
    key: str

    def __post_init__(self) -> None:
        if isinstance(self.modifiers, bool) or not isinstance(self.modifiers, int):
            raise TypeError("HotkeyChord.modifiers must be an integer bitmask.")
        if self.modifiers & ~_ALL_MOD_MASK:
            raise ValueError(
                "HotkeyChord.modifiers contains unsupported modifier bits."
            )
        if not (self.modifiers & _NON_SHIFT_MOD_MASK):
            raise ValueError(
                "HotkeyChord must include at least one non-Shift modifier "
                "(Ctrl, Alt, or Meta)."
            )
        if not isinstance(self.key, str):
            raise TypeError("HotkeyChord.key must be a string token.")
        normalized_key: str = self.key.strip().lower()
        if normalized_key not in _ALLOWED_CHORD_BASE_KEYS:
            raise ValueError(
                f"Unsupported HotkeyChord base key: {self.key!r}. "
                "Use f1–f20, a–z, or 0–9."
            )
        object.__setattr__(self, "key", normalized_key)

    def matches(
        self,
        key: keyboard.Key | keyboard.KeyCode | None,
        active_modifiers: int,
    ) -> bool:
        """Return True iff active modifiers and normalized base key match exactly."""
        if active_modifiers != self.modifiers:
            return False
        return normalize_pynput_base_key(key, active_modifiers) == self.key

    def format_token(self) -> str:
        """Return the canonical lowercase JSON token (e.g. ``'ctrl+shift+f1'``)."""
        parts: list[str] = []
        if self.modifiers & MOD_CTRL:
            parts.append("ctrl")
        if self.modifiers & MOD_ALT:
            parts.append("alt")
        if self.modifiers & MOD_META:
            parts.append("meta")
        if self.modifiers & MOD_SHIFT:
            parts.append("shift")
        parts.append(self.key)
        return "+".join(parts)

    def format_label(self) -> str:
        """Return the concise human-readable chord label (e.g. ``'Ctrl+Shift+F1'``)."""
        parts: list[str] = []
        if self.modifiers & MOD_CTRL:
            parts.append("Ctrl")
        if self.modifiers & MOD_ALT:
            parts.append("Alt")
        if self.modifiers & MOD_META:
            parts.append("Meta")
        if self.modifiers & MOD_SHIFT:
            parts.append("Shift")
        parts.append(self.key.upper())
        return "+".join(parts)


HotkeyValue: TypeAlias = keyboard.Key | HotkeyChord


def _matches_binding(
    binding: HotkeyValue,
    key: keyboard.Key | keyboard.KeyCode | None,
    active_modifiers: int,
) -> bool:
    """Statelessly test whether a pynput press event matches one configured binding."""
    if isinstance(binding, HotkeyChord):
        return binding.matches(key, active_modifiers)
    return active_modifiers == MOD_NONE and key == binding


@dataclass(frozen=True, slots=True)
class HotkeyBindings:
    """Configurable global key bindings for OSPR actions (ADR 17).

    Strictly covers only the eight configured actions (defaulting to ``F1``–``F8``):
    Toggle Drawing, Toggle Ruler, Clear All, Toggle Crosshair, Toggle Hide All
    Markings, Toggle Hide Pen, Toggle Hide Rulers, and Toggle Hide Crosshairs.
    Undo and Redo are intentionally never bound.
    """

    toggle_drawing: HotkeyValue = keyboard.Key.f1
    toggle_ruler: HotkeyValue = keyboard.Key.f2
    clear_all: HotkeyValue = keyboard.Key.f3
    toggle_crosshair: HotkeyValue = keyboard.Key.f4
    toggle_hide_all: HotkeyValue = keyboard.Key.f5
    toggle_hide_pen: HotkeyValue = keyboard.Key.f6
    toggle_hide_ruler: HotkeyValue = keyboard.Key.f7
    toggle_hide_crosshair: HotkeyValue = keyboard.Key.f8

    def __post_init__(self) -> None:
        """Validate that all eight configured hotkeys are distinct."""
        configured_keys: tuple[HotkeyValue, ...] = (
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
        - Matches ONLY the eight configured bindings in ``HotkeyBindings``.
        - Immediately ignores and NEVER stores, caches, logs, or forwards any other key.
        - Tracks only active modifier flags in a bounded integer bitmask cleared on
          key release, suspension, binding updates, and listener stop.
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
        self._is_suspended: bool = False
        self._active_modifier_mask: int = 0
        self._lock: threading.Lock = threading.Lock()

    @property
    def bindings(self) -> HotkeyBindings:
        """Return the active immutable HotkeyBindings configuration."""
        with self._lock:
            return self._bindings

    @property
    def is_listening(self) -> bool:
        """Return True when the background daemon listener thread is active."""
        with self._lock:
            return self._is_listening

    @property
    def is_suspended(self) -> bool:
        """Return True while global hotkey dispatch is paused for UI key recording."""
        with self._lock:
            return self._is_suspended

    @property
    def listener_thread(self) -> Any | None:
        """Return the underlying pynput listener thread while active, or None."""
        with self._lock:
            return self._listener

    def set_suspended(self, suspended: bool) -> None:
        """Pause or resume global hotkey dispatch atomically (used during recording)."""
        with self._lock:
            self._is_suspended = bool(suspended)
            self._active_modifier_mask = 0

    def update_bindings(self, bindings: HotkeyBindings) -> None:
        """Atomically swap active ``HotkeyBindings`` without restarting the daemon thread."""
        if not isinstance(bindings, HotkeyBindings):
            raise TypeError("bindings must be a HotkeyBindings instance.")
        with self._lock:
            self._bindings = bindings
            self._active_modifier_mask = 0

    def _handle_key_release(
        self,
        key: keyboard.Key | keyboard.KeyCode | None,
    ) -> None:
        """Clear modifier flags on release; ignore and discard all non-modifier keys."""
        mod_bits: tuple[int, int] | None = _modifier_bit_for_pynput_key(key)
        if mod_bits is None:
            return
        with self._lock:
            self._active_modifier_mask &= ~mod_bits[1]

    def _handle_key_press(self, key: keyboard.Key | keyboard.KeyCode | None) -> None:
        """Dispatch Qt signals exclusively for the eight configured hotkeys.

        Any key not matching ``HotkeyBindings`` is ignored immediately and is
        never stored or buffered. Qt signals are emitted outside ``self._lock``
        so synchronous slots can safely call ``set_suspended`` or ``update_bindings``.
        """
        signal_to_emit: SignalInstance | None = None
        with self._lock:
            if self._is_suspended:
                return

            mod_bits: tuple[int, int] | None = _modifier_bit_for_pynput_key(key)
            if mod_bits is not None:
                self._active_modifier_mask |= mod_bits[0]
                return

            active_modifiers: int = _modifier_mask_to_flags(self._active_modifier_mask)
            bindings: HotkeyBindings = self._bindings
            if _matches_binding(bindings.toggle_drawing, key, active_modifiers):
                signal_to_emit = self.toggle_drawing_mode_requested
            elif _matches_binding(bindings.toggle_ruler, key, active_modifiers):
                signal_to_emit = self.toggle_ruler_mode_requested
            elif _matches_binding(bindings.clear_all, key, active_modifiers):
                signal_to_emit = self.clear_canvas_requested
            elif _matches_binding(bindings.toggle_crosshair, key, active_modifiers):
                signal_to_emit = self.toggle_crosshair_mode_requested
            elif _matches_binding(bindings.toggle_hide_all, key, active_modifiers):
                signal_to_emit = self.toggle_hide_all_requested
            elif _matches_binding(bindings.toggle_hide_pen, key, active_modifiers):
                signal_to_emit = self.toggle_hide_pen_requested
            elif _matches_binding(bindings.toggle_hide_ruler, key, active_modifiers):
                signal_to_emit = self.toggle_hide_ruler_requested
            elif _matches_binding(
                bindings.toggle_hide_crosshair, key, active_modifiers
            ):
                signal_to_emit = self.toggle_hide_crosshair_requested

        if signal_to_emit is not None:
            signal_to_emit.emit()

    def start(self) -> None:
        """Start the pynput keyboard listener on a daemon thread."""
        with self._lock:
            if self._is_listening:
                return
            self._active_modifier_mask = 0
            try:
                listener: Any = self._listener_factory(
                    on_press=self._handle_key_press,
                    on_release=self._handle_key_release,
                )
                listener.daemon = True
                listener.start()
            except Exception as exc:
                log_event(
                    _LOGGER,
                    logging.WARNING,
                    "hotkey_listener_start_failed",
                    "Global hotkey listener failed to start.",
                    fields={"error_type": type(exc).__name__},
                )
                raise
            self._listener = listener
            self._is_listening = True
        log_event(
            _LOGGER,
            logging.INFO,
            "hotkey_listener_started",
            "Global hotkey listener started.",
        )

    def stop(self) -> None:
        """Stop the background pynput listener thread cleanly."""
        with self._lock:
            if not self._is_listening:
                self._active_modifier_mask = 0
                return
            listener: Any | None = self._listener
            self._listener = None
            self._is_listening = False
            self._active_modifier_mask = 0

        if listener is not None:
            listener.stop()
            if (
                isinstance(listener, threading.Thread)
                and listener is not threading.current_thread()
                and listener.is_alive()
            ):
                listener.join(timeout=1.0)
        log_event(
            _LOGGER,
            logging.INFO,
            "hotkey_listener_stopped",
            "Global hotkey listener stopped.",
        )
