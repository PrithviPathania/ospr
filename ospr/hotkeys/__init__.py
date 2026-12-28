"""Global hotkey listener components for OSPR."""

from __future__ import annotations

from ospr.hotkeys.global_hotkey_listener import (
    MOD_ALT,
    MOD_CTRL,
    MOD_META,
    MOD_NONE,
    MOD_SHIFT,
    GlobalHotkeyListener,
    HotkeyBindings,
    HotkeyChord,
    HotkeyValue,
    normalize_pynput_base_key,
)

__all__: list[str] = [
    "MOD_ALT",
    "MOD_CTRL",
    "MOD_META",
    "MOD_NONE",
    "MOD_SHIFT",
    "GlobalHotkeyListener",
    "HotkeyBindings",
    "HotkeyChord",
    "HotkeyValue",
    "normalize_pynput_base_key",
]
