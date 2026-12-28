"""Pure platform-neutral allowlist codec for configurable global hotkeys (ADR 17)."""

from __future__ import annotations

import sys
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from pynput import keyboard
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent

from ospr.hotkeys.global_hotkey_listener import (
    MOD_ALT,
    MOD_CTRL,
    MOD_META,
    MOD_NONE,
    MOD_SHIFT,
    HotkeyBindings,
    HotkeyChord,
    HotkeyValue,
)

HOTKEY_ACTIONS: tuple[str, ...] = (
    "toggle_drawing",
    "toggle_ruler",
    "clear_all",
    "toggle_crosshair",
    "toggle_hide_all",
    "toggle_hide_pen",
    "toggle_hide_ruler",
    "toggle_hide_crosshair",
)

HOTKEY_ACTION_LABELS: dict[str, str] = {
    "toggle_drawing": "Toggle Draw Mode",
    "toggle_ruler": "Toggle Ruler Mode",
    "clear_all": "Clear All Strokes",
    "toggle_crosshair": "Toggle Crosshair Mode",
    "toggle_hide_all": "Toggle Hide All Markings",
    "toggle_hide_pen": "Toggle Hide Pen",
    "toggle_hide_ruler": "Toggle Hide Rulers",
    "toggle_hide_crosshair": "Toggle Hide Crosshairs",
}

DEFAULT_KEYBIND_TOKENS: dict[str, str] = {
    "toggle_drawing": "f1",
    "toggle_ruler": "f2",
    "clear_all": "f3",
    "toggle_crosshair": "f4",
    "toggle_hide_all": "f5",
    "toggle_hide_pen": "f6",
    "toggle_hide_ruler": "f7",
    "toggle_hide_crosshair": "f8",
}

ALLOWED_FUNCTION_KEYS: frozenset[str] = frozenset(f"f{index}" for index in range(1, 21))
ALLOWED_ALPHA_KEYS: frozenset[str] = frozenset(
    chr(code) for code in range(ord("a"), ord("z") + 1)
)
ALLOWED_DIGIT_KEYS: frozenset[str] = frozenset(
    chr(code) for code in range(ord("0"), ord("9") + 1)
)
ALLOWED_CHORD_BASE_KEYS: frozenset[str] = (
    ALLOWED_FUNCTION_KEYS | ALLOWED_ALPHA_KEYS | ALLOWED_DIGIT_KEYS
)

_MODIFIER_ORDER: tuple[str, ...] = ("ctrl", "alt", "meta", "shift")
_MODIFIER_TO_FLAG: dict[str, int] = {
    "ctrl": MOD_CTRL,
    "alt": MOD_ALT,
    "meta": MOD_META,
    "shift": MOD_SHIFT,
}
_MODIFIER_ALIASES: dict[str, str] = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "alt": "alt",
    "option": "alt",
    "meta": "meta",
    "cmd": "meta",
    "command": "meta",
    "super": "meta",
    "win": "meta",
    "shift": "shift",
}
_RESERVED_KEYS_BY_NAME: frozenset[str] = frozenset(
    {
        "space",
        "tab",
        "backtab",
        "enter",
        "return",
        "backspace",
        "delete",
        "del",
        "escape",
        "esc",
    }
)
_DISALLOWED_CHORDS: dict[str, str] = {
    "alt+f4": "Alt+F4 is reserved by the operating system.",
    "meta+q": "Cmd/Meta+Q is reserved by the operating system.",
    "ctrl+alt+delete": "Ctrl+Alt+Delete is reserved by the operating system.",
    "ctrl+alt+del": "Ctrl+Alt+Delete is reserved by the operating system.",
    "alt+tab": "Alt+Tab is reserved by the operating system.",
    "meta+tab": "Cmd/Meta+Tab is reserved by the operating system.",
    "ctrl+z": "Ctrl+Z is reserved so OSPR never hijacks Undo in other apps.",
    "ctrl+y": "Ctrl+Y is reserved so OSPR never hijacks Redo in other apps.",
    "meta+z": "Cmd/Meta+Z is reserved so OSPR never hijacks Undo in other apps.",
    "meta+y": "Cmd/Meta+Y is reserved so OSPR never hijacks Redo in other apps.",
}


class KeybindValidationError(ValueError):
    """Raised when a keybind token is malformed, disallowed, or collides."""


@dataclass(frozen=True, slots=True)
class KeyCaptureResult:
    """Structured result of interpreting a local Qt ``QKeyEvent`` during recording."""

    status: Literal["token", "modifier_only", "cancel", "error"]
    token: str | None = None
    message: str = ""


def _resolve_pynput_function_key(token: str) -> keyboard.Key:
    """Resolve ``'f1'``–``'f20'`` to the matching ``pynput.keyboard.Key`` member."""
    key_obj: object = getattr(keyboard.Key, token, None)
    if isinstance(key_obj, keyboard.Key):
        return key_obj
    raise KeybindValidationError(
        f"Function key {token.upper()} is unavailable on this platform."
    )


def validate_keybind_token(raw_token: str) -> str:
    """Validate and canonicalize a portable keybind token string (ADR 17).

    Allowed forms:
    - Single function key: ``"f1"``–``"f20"``
    - Non-Shift modifier chord: one or more of ``ctrl``, ``alt``, ``meta``
      (optionally combined with ``shift``) plus ``f1``–``f20``, ``a``–``z``,
      or ``0``–``9``.

    Raises:
        KeybindValidationError: On malformed, bare printable, Shift-only,
            cancel/navigation, OS-reserved, or Undo/Redo bindings.
    """
    if not isinstance(raw_token, str):
        raise KeybindValidationError("Keybind token must be a string.")
    stripped: str = raw_token.strip().lower()
    if not stripped:
        raise KeybindValidationError("Keybind token cannot be empty.")

    parts: list[str] = [part.strip() for part in stripped.split("+")]
    if any(not part for part in parts):
        raise KeybindValidationError(f"Malformed keybind token: {raw_token!r}.")

    raw_mods: list[str] = parts[:-1]
    base_key: str = parts[-1]

    normalized_mods: set[str] = set()
    for raw_mod in raw_mods:
        canonical_mod: str | None = _MODIFIER_ALIASES.get(raw_mod)
        if canonical_mod is None:
            raise KeybindValidationError(f"Unknown modifier {raw_mod!r} in keybind.")
        if canonical_mod in normalized_mods:
            raise KeybindValidationError(f"Duplicate modifier {canonical_mod!r}.")
        normalized_mods.add(canonical_mod)

    ordered_mods: list[str] = [m for m in _MODIFIER_ORDER if m in normalized_mods]
    candidate_canonical: str = (
        "+".join((*ordered_mods, base_key)) if ordered_mods else base_key
    )

    # Explicit OS-reserved and Undo/Redo checks first for clear error messages.
    reserved_reason: str | None = _DISALLOWED_CHORDS.get(candidate_canonical)
    if reserved_reason is not None:
        raise KeybindValidationError(reserved_reason)

    if base_key in _RESERVED_KEYS_BY_NAME:
        if base_key in ("escape", "esc"):
            raise KeybindValidationError(
                "Escape is reserved for canceling capture and dismissing menus."
            )
        raise KeybindValidationError(
            f"{base_key.title()} cannot be used as a global hotkey."
        )

    if not ordered_mods:
        if base_key in ALLOWED_FUNCTION_KEYS:
            return base_key
        if base_key in ALLOWED_ALPHA_KEYS or base_key in ALLOWED_DIGIT_KEYS:
            raise KeybindValidationError(
                "Bare printable keys are not allowed. Use F1–F20 or add "
                "Ctrl, Alt, or Meta."
            )
        raise KeybindValidationError(
            f"Key {raw_token!r} is not allowed. Use F1–F20 or a Ctrl/Alt/Meta chord."
        )

    has_non_shift: bool = any(mod != "shift" for mod in ordered_mods)
    if not has_non_shift:
        raise KeybindValidationError(
            "Shift-only chords are not allowed. Include Ctrl, Alt, or Meta."
        )

    if base_key not in ALLOWED_CHORD_BASE_KEYS:
        raise KeybindValidationError(
            f"Unsupported chord key {base_key!r}. Use F1–F20, A–Z, or 0–9."
        )

    return candidate_canonical


def token_to_hotkey_value(token: str) -> HotkeyValue:
    """Convert a validated portable token string to a ``pynput`` Key or ``HotkeyChord``."""
    canonical: str = validate_keybind_token(token)
    if "+" not in canonical:
        return _resolve_pynput_function_key(canonical)

    parts: list[str] = canonical.split("+")
    base_key: str = parts[-1]
    modifiers: int = MOD_NONE
    for mod_name in parts[:-1]:
        modifiers |= _MODIFIER_TO_FLAG[mod_name]
    return HotkeyChord(modifiers=modifiers, key=base_key)


def hotkey_value_to_token(value: HotkeyValue) -> str:
    """Convert a ``pynput.keyboard.Key`` or ``HotkeyChord`` back to a canonical token."""
    if isinstance(value, HotkeyChord):
        return validate_keybind_token(value.format_token())
    if isinstance(value, keyboard.Key):
        name: str = value.name or ""
        return validate_keybind_token(name)
    raise KeybindValidationError(f"Unsupported hotkey binding value: {value!r}.")


def format_token_label(token: str) -> str:
    """Format a portable keybind token into a crisp UI label (e.g. ``'Ctrl+Alt+D'``)."""
    canonical: str = validate_keybind_token(token)
    if "+" not in canonical:
        return canonical.upper()
    parts: list[str] = canonical.split("+")
    label_map: dict[str, str] = {
        "ctrl": "Ctrl",
        "alt": "Alt",
        "meta": "Meta",
        "shift": "Shift",
    }
    formatted_mods: list[str] = [label_map[part] for part in parts[:-1]]
    return "+".join((*formatted_mods, parts[-1].upper()))


def hotkey_bindings_to_tokens(bindings: HotkeyBindings) -> dict[str, str]:
    """Serialize a ``HotkeyBindings`` dataclass into canonical action->token mappings."""
    return {
        action: hotkey_value_to_token(getattr(bindings, action))
        for action in HOTKEY_ACTIONS
    }


def tokens_to_hotkey_bindings(tokens: Mapping[str, str]) -> HotkeyBindings:
    """Construct a validated ``HotkeyBindings`` instance from action->token strings."""
    resolved: dict[str, HotkeyValue] = {}
    for action in HOTKEY_ACTIONS:
        token: str = tokens[action]
        resolved[action] = token_to_hotkey_value(token)
    return HotkeyBindings(
        toggle_drawing=resolved["toggle_drawing"],
        toggle_ruler=resolved["toggle_ruler"],
        clear_all=resolved["clear_all"],
        toggle_crosshair=resolved["toggle_crosshair"],
        toggle_hide_all=resolved["toggle_hide_all"],
        toggle_hide_pen=resolved["toggle_hide_pen"],
        toggle_hide_ruler=resolved["toggle_hide_ruler"],
        toggle_hide_crosshair=resolved["toggle_hide_crosshair"],
    )


def find_conflicting_action(
    tokens: Mapping[str, str],
    action: str,
    candidate_token: str,
) -> str | None:
    """Return the name of another action already bound to ``candidate_token``, or None."""
    canonical_candidate: str = validate_keybind_token(candidate_token)
    for other_action in HOTKEY_ACTIONS:
        if other_action == action:
            continue
        other_token: str = tokens.get(other_action, "")
        if other_token == canonical_candidate:
            return other_action
    return None


_QT_MODIFIER_ONLY_KEYS: frozenset[int] = frozenset(
    {
        int(Qt.Key.Key_Control.value),
        int(Qt.Key.Key_Shift.value),
        int(Qt.Key.Key_Alt.value),
        int(Qt.Key.Key_AltGr.value),
        int(Qt.Key.Key_Meta.value),
        int(Qt.Key.Key_Super_L.value),
        int(Qt.Key.Key_Super_R.value),
        int(Qt.Key.Key_Hyper_L.value),
        int(Qt.Key.Key_Hyper_R.value),
        int(Qt.Key.Key_Mode_switch.value),
    }
)
_QT_RESERVED_KEY_NAMES: dict[int, str] = {
    int(Qt.Key.Key_Space.value): "space",
    int(Qt.Key.Key_Tab.value): "tab",
    int(Qt.Key.Key_Backtab.value): "tab",
    int(Qt.Key.Key_Return.value): "enter",
    int(Qt.Key.Key_Enter.value): "enter",
    int(Qt.Key.Key_Backspace.value): "backspace",
    int(Qt.Key.Key_Delete.value): "delete",
}


def interpret_qt_key(
    key_code: int,
    modifiers: int,
    *,
    is_darwin: bool | None = None,
) -> KeyCaptureResult:
    """Interpret a Qt key code and modifier bitmask into a validated capture outcome.

    On macOS (``darwin``), maps Qt's ``ControlModifier`` to ``meta`` (Command) and
    ``MetaModifier`` to ``ctrl`` (physical Control) so tokens align with ``pynput``.
    """
    darwin: bool = (sys.platform == "darwin") if is_darwin is None else is_darwin
    if key_code in _QT_MODIFIER_ONLY_KEYS:
        return KeyCaptureResult(status="modifier_only")

    has_ctrl_mod: bool = bool(
        modifiers & int(Qt.KeyboardModifier.ControlModifier.value)
    )
    has_alt_mod: bool = bool(modifiers & int(Qt.KeyboardModifier.AltModifier.value))
    has_meta_mod: bool = bool(modifiers & int(Qt.KeyboardModifier.MetaModifier.value))
    has_shift_mod: bool = bool(modifiers & int(Qt.KeyboardModifier.ShiftModifier.value))

    if darwin:
        ctrl_active, meta_active = has_meta_mod, has_ctrl_mod
    else:
        ctrl_active, meta_active = has_ctrl_mod, has_meta_mod

    mod_parts: list[str] = []
    if ctrl_active:
        mod_parts.append("ctrl")
    if has_alt_mod:
        mod_parts.append("alt")
    if meta_active:
        mod_parts.append("meta")
    if has_shift_mod:
        mod_parts.append("shift")

    if key_code == int(Qt.Key.Key_Escape.value):
        if not mod_parts:
            return KeyCaptureResult(status="cancel")
        return KeyCaptureResult(
            status="error",
            message="Escape is reserved for canceling capture and dismissing menus.",
        )

    f1_val: int = int(Qt.Key.Key_F1.value)
    f20_val: int = int(Qt.Key.Key_F20.value)
    a_val: int = int(Qt.Key.Key_A.value)
    z_val: int = int(Qt.Key.Key_Z.value)
    zero_val: int = int(Qt.Key.Key_0.value)
    nine_val: int = int(Qt.Key.Key_9.value)

    base_name: str | None = None
    if f1_val <= key_code <= f20_val:
        base_name = f"f{key_code - f1_val + 1}"
    elif a_val <= key_code <= z_val:
        base_name = chr(ord("a") + (key_code - a_val))
    elif zero_val <= key_code <= nine_val:
        base_name = chr(ord("0") + (key_code - zero_val))
    elif key_code in _QT_RESERVED_KEY_NAMES:
        base_name = _QT_RESERVED_KEY_NAMES[key_code]

    if base_name is None:
        return KeyCaptureResult(
            status="error",
            message=(
                "Unsupported key. Use F1–F20 or Ctrl/Alt/Meta + "
                "letter, digit, or F1–F20."
            ),
        )

    raw_token: str = "+".join((*mod_parts, base_name)) if mod_parts else base_name
    try:
        canonical: str = validate_keybind_token(raw_token)
    except KeybindValidationError as exc:
        return KeyCaptureResult(status="error", message=str(exc))

    return KeyCaptureResult(status="token", token=canonical)


def qt_key_event_to_capture_result(event: QKeyEvent) -> KeyCaptureResult:
    """Translate a live Qt ``QKeyEvent`` into a ``KeyCaptureResult``."""
    return interpret_qt_key(int(event.key()), int(event.modifiers().value))


__all__: list[str] = [
    "ALLOWED_ALPHA_KEYS",
    "ALLOWED_CHORD_BASE_KEYS",
    "ALLOWED_DIGIT_KEYS",
    "ALLOWED_FUNCTION_KEYS",
    "DEFAULT_KEYBIND_TOKENS",
    "HOTKEY_ACTIONS",
    "HOTKEY_ACTION_LABELS",
    "KeyCaptureResult",
    "KeybindValidationError",
    "find_conflicting_action",
    "format_token_label",
    "hotkey_bindings_to_tokens",
    "hotkey_value_to_token",
    "interpret_qt_key",
    "qt_key_event_to_capture_result",
    "token_to_hotkey_value",
    "tokens_to_hotkey_bindings",
    "validate_keybind_token",
]
