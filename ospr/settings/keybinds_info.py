"""Complete reference of OSPR global hotkeys (ADR 17) and read-only local controls."""

from __future__ import annotations

from dataclasses import dataclass

from pynput import keyboard

from ospr.hotkeys.global_hotkey_listener import HotkeyBindings, HotkeyChord, HotkeyValue


@dataclass(frozen=True, slots=True)
class KeybindEntry:
    """Single documented keybind, modifier, or mouse/wheel control."""

    shortcut: str
    scope: str
    action: str


@dataclass(frozen=True, slots=True)
class KeybindGroup:
    """Logical section grouping related keybinds and controls."""

    title: str
    description: str
    entries: tuple[KeybindEntry, ...]


KEYBINDS_CUSTOMIZABLE_NOTE: str = (
    "Click any Global Hotkey button below to record a new binding (F1–F20 or a "
    "Ctrl/Alt/Meta chord). Press Escape to cancel recording. By design, Undo and Redo "
    "have no keyboard shortcuts (Ctrl+Z / Ctrl+Y are strictly unbound) and Settings "
    "has no global hotkey so OSPR never conflicts with underlying applications."
)
KEYBINDS_READ_ONLY_NOTE: str = KEYBINDS_CUSTOMIZABLE_NOTE


def format_hotkey_key(key: HotkeyValue | keyboard.KeyCode) -> str:
    """Format a ``pynput`` key enum, ``HotkeyChord``, or keycode for UI display."""
    if isinstance(key, HotkeyChord):
        return key.format_label()
    if isinstance(key, keyboard.Key):
        name: str = key.name or str(key)
        if len(name) >= 2 and name[0] == "f" and name[1:].isdigit():
            return name.upper()
        return name.replace("_", " ").title()
    char: str | None = getattr(key, "char", None)
    if char:
        return char.upper()
    return str(key)


def build_keybind_groups(
    bindings: HotkeyBindings | None = None,
) -> tuple[KeybindGroup, ...]:
    """Return every currently implemented keybind, modifier, and mouse/wheel control.

    Global hotkey labels are derived directly from ``bindings`` (defaulting to
    ``HotkeyBindings()``: ``F1``–``F8``) so the Keybinds reference stays strictly
    synchronized with ``GlobalHotkeyListener``.
    """
    active: HotkeyBindings = bindings if bindings is not None else HotkeyBindings()

    draw_key: str = format_hotkey_key(active.toggle_drawing)
    ruler_key: str = format_hotkey_key(active.toggle_ruler)
    clear_key: str = format_hotkey_key(active.clear_all)
    crosshair_key: str = format_hotkey_key(active.toggle_crosshair)
    hide_all_key: str = format_hotkey_key(active.toggle_hide_all)
    hide_pen_key: str = format_hotkey_key(active.toggle_hide_pen)
    hide_ruler_key: str = format_hotkey_key(active.toggle_hide_ruler)
    hide_crosshair_key: str = format_hotkey_key(active.toggle_hide_crosshair)

    global_hotkeys = KeybindGroup(
        title="Global Hotkeys",
        description=(
            "System-wide function keys matched statelessly via pynput; all other "
            "keystrokes are ignored immediately."
        ),
        entries=(
            KeybindEntry(
                shortcut=draw_key,
                scope="Global",
                action="Toggle Draw mode (press again to return to click-through Standby)",
            ),
            KeybindEntry(
                shortcut=ruler_key,
                scope="Global",
                action="Toggle Ruler mode (press again to return to click-through Standby)",
            ),
            KeybindEntry(
                shortcut=clear_key,
                scope="Global",
                action="Clear All strokes on the canvas (undoable via toolbar Undo button)",
            ),
            KeybindEntry(
                shortcut=crosshair_key,
                scope="Global",
                action="Toggle Full-Screen Crosshair mode (press again to return to Standby)",
            ),
            KeybindEntry(
                shortcut=hide_all_key,
                scope="Global",
                action="Toggle Hide All Markings (non-destructive; preserves Undo/Redo history)",
            ),
            KeybindEntry(
                shortcut=hide_pen_key,
                scope="Global",
                action="Toggle Hide Pen (freehand and straight-line strokes)",
            ),
            KeybindEntry(
                shortcut=hide_ruler_key,
                scope="Global",
                action="Toggle Hide Rulers (axis-aligned ruler strokes)",
            ),
            KeybindEntry(
                shortcut=hide_crosshair_key,
                scope="Global",
                action="Toggle Hide Crosshairs (committed crosshair strokes)",
            ),
        ),
    )

    canvas_and_tool_controls = KeybindGroup(
        title="Canvas & Tool Controls",
        description=(
            "Local pointer, wheel, and modifier controls active only while the "
            "overlay is in Interactive mode."
        ),
        entries=(
            KeybindEntry(
                shortcut="Left-Click + Drag",
                scope=f"Draw ({draw_key})",
                action="Sketch smooth freehand stroke",
            ),
            KeybindEntry(
                shortcut="Shift + Left-Drag",
                scope=f"Draw ({draw_key})",
                action="Snap straight line to nearest 45° angle (supports mid-drag toggling)",
            ),
            KeybindEntry(
                shortcut="Scroll (no Ctrl)",
                scope=f"Draw ({draw_key})",
                action="Adjust Pen Size in ±1 px steps (1–100 px, default 3 px)",
            ),
            KeybindEntry(
                shortcut="Alt + Right-Drag",
                scope=f"Draw ({draw_key})",
                action="Resize Pen Size live (drag outward to enlarge, inward to shrink)",
            ),
            KeybindEntry(
                shortcut="Left-Click + Drag",
                scope=f"Ruler ({ruler_key})",
                action="Draw horizontal axis-aligned ruler with physical-pixel HUD",
            ),
            KeybindEntry(
                shortcut="Shift + Left-Drag",
                scope=f"Ruler ({ruler_key})",
                action="Switch ruler orientation to vertical (supports mid-drag toggling)",
            ),
            KeybindEntry(
                shortcut="Scroll (no Ctrl)",
                scope=f"Ruler ({ruler_key})",
                action="Adjust Ruler Size in ±1 px steps (1–100 px, default 3 px)",
            ),
            KeybindEntry(
                shortcut="Alt + Right-Drag",
                scope=f"Ruler ({ruler_key})",
                action="Resize Ruler Size live (drag outward to enlarge, inward to shrink)",
            ),
            KeybindEntry(
                shortcut="Left-Click",
                scope=f"Crosshair ({crosshair_key})",
                action="Stamp persistent horizontal and vertical lines on the clicked display",
            ),
            KeybindEntry(
                shortcut="Ctrl + Scroll",
                scope=f"Crosshair ({crosshair_key})",
                action=(
                    "Scale crosshair line size (1×–1800×, 2–3600 px; Cmd or Ctrl + Scroll "
                    "on macOS; resets to 1× when leaving Crosshair)"
                ),
            ),
            KeybindEntry(
                shortcut="Left-Click / Drag",
                scope="Whole-Stroke Eraser",
                action="Delete entire visible strokes swept within radius (skips hidden)",
            ),
            KeybindEntry(
                shortcut="Left-Click / Drag",
                scope="Section Eraser",
                action="Carve or split only visible stroke portions inside the circular radius",
            ),
            KeybindEntry(
                shortcut="Scroll (no Ctrl)",
                scope="Section Eraser",
                action="Adjust Section Eraser radius in ±2 px steps (2–200 px, default 12 px)",
            ),
            KeybindEntry(
                shortcut="Alt + Right-Drag",
                scope="Section Eraser",
                action="Resize Section Eraser radius live (outward enlarges, inward shrinks)",
            ),
            KeybindEntry(
                shortcut="Escape",
                scope="Draw / Ruler / Section Eraser",
                action="Cancel an active Alt + Right-Drag resize and restore prior size",
            ),
        ),
    )

    toolbar_and_popup_controls = KeybindGroup(
        title="Toolbar & Flyout Controls",
        description=(
            "Controls for moving the floating toolbar, switching Standby mode, "
            "and opening per-tool right-click menus."
        ),
        entries=(
            KeybindEntry(
                shortcut="Left-Click + Drag",
                scope="Toolbar Handle / Frame",
                action="Reposition the floating toolbar anywhere on screen",
            ),
            KeybindEntry(
                shortcut="Left-Click Active Tool",
                scope="Floating Toolbar",
                action="Deselect the active tool and return to click-through Standby (or click Pointer)",
            ),
            KeybindEntry(
                shortcut="Right-Click",
                scope="Draw Button",
                action=f"Open Pen Size (1–100 px) slider and Hide Pen ({hide_pen_key}) flyout",
            ),
            KeybindEntry(
                shortcut="Right-Click",
                scope="Ruler Button",
                action=f"Open Ruler Size (1–100 px) slider and Hide Rulers ({hide_ruler_key}) flyout",
            ),
            KeybindEntry(
                shortcut="Right-Click",
                scope="Crosshair Button",
                action=(
                    f"Open Crosshair Opacity (0–100%) live slider and Hide Crosshairs "
                    f"({hide_crosshair_key}) flyout"
                ),
            ),
            KeybindEntry(
                shortcut="Right-Click",
                scope="Section Eraser Button",
                action="Open Section Eraser Radius (2–200 px) slider flyout",
            ),
            KeybindEntry(
                shortcut="Escape",
                scope="Right-Click Flyout",
                action="Dismiss the currently open tool context flyout (or click outside)",
            ),
            KeybindEntry(
                shortcut="1–9 / 0",
                scope="Presets Panel (focused)",
                action="Quick-load Slot 1–9 (or Slot 10 with 0) locally without global hooks",
            ),
        ),
    )

    return (
        global_hotkeys,
        canvas_and_tool_controls,
        toolbar_and_popup_controls,
    )
