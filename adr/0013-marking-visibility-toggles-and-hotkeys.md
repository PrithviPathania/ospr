# ADR 13: Non-destructive marking visibility toggles, right-click menus, eye toolbar button, and hotkeys

**Project-local forces.** `ScreenDrawingOverlayWindow` (`ospr/overlay/screen_drawing_overlay_window.py`) renders every stroke stored in `UndoRedoHistory` (`FreehandStroke`, `StraightLineStroke`, `AxisAlignedRulerStroke`, and `FullscreenCrosshairStroke`) unconditionally inside `paintEvent()`. Today, the only way to temporarily declutter the screen—for example, hiding placed crosshairs while inspecting underlying UI, hiding pen annotations while measuring with the ruler, or briefly hiding every marking on screen without losing work—is to click **Clear All** (`F3`) and later rely on **Undo** (which immediately breaks if the user draws anything else, because new actions clear the redo stack and erase-all recovery is fragile). Meanwhile, [ADR 12](0012-crosshair-opacity-slider-menu.md) introduces a left-anchored right-click flyout menu on `FloatingToolbarWindow.crosshair_button` for crosshair opacity, providing a natural shared UI home for per-tool visibility checkboxes on `crosshair_button`, `ruler_button`, and `draw_button`. On `FloatingToolbarWindow` (`ospr/toolbar/floating_toolbar_window.py`), there is currently no global visibility toggle button, and `GlobalHotkeyListener` / `HotkeyBindings` (`ospr/hotkeys/global_hotkey_listener.py`) currently binds only four keys (`F1`–`F4`).

**Technological and security forces.**
- **Non-destructive visibility vs. `UndoRedoHistory`:** Toggling visibility on or off must hide/unhide strokes strictly at render (and hit-test) time without mutating `UndoRedoHistory`, pushing undo commands, or clearing the redo stack.
- **Accidental erasure of hidden strokes:** `EraserTool` (`ospr/tools/eraser_tool.py`) iterates over `self._history.strokes` and removes any stroke whose `hit_test()` returns `True`. If a user hides crosshairs (or rulers/pen) and sweeps the eraser across the canvas, `EraserTool` must skip hidden strokes so invisible annotations are never deleted unintentionally.
- **Global hotkey choice (`F5`–`F8` vs. printable keys like `H`, `+`, `-`, `=`):** `GlobalHotkeyListener` listens system-wide on a background daemon thread via `pynput` without suppressing keys or tracking modifier chord state. Binding bare printable characters (`h`, `+`, `-`, `=`) globally would fire constantly while the user types normal prose, code, or math in other applications. Extending the existing stateless single-key `HotkeyBindings` pattern to four additional distinct function keys (`F5`–`F8`) avoids text-input collisions, preserves the stateless zero-keylogging security contract in `SECURITY_REVIEW.md`, and keeps `HotkeyBindings` configurable if a caller wants alternate keys.
- **Icon rendering & theme compatibility:** `FloatingToolbarWindow` loads `32×32` transparent SVG icons via `importlib.resources` (`_load_svg_icon()` in `ospr/toolbar/floating_toolbar_window.py`), tested by `TestFloatingToolbarSvgIcons` in `tests/test_ospr.py`. A global Hide All toggle with an open-eye / closed-eye icon must ship matching `32×32` transparent SVGs (`eye.svg` and `eyeClosed.svg`) compatible with [ADR 7](0007-dark-and-light-mode-toggle.md) tinting and [ADR 8](0008-configurable-toolbar-size.md) button metrics.

**Cost and maintenance forces.** Extending the left-anchored tool flyout menu from [ADR 12](0012-crosshair-opacity-slider-menu.md) into a reusable `ToolContextPopup` (hosting a `"Hide ..."` checkbox on `draw_button`, `ruler_button`, and `crosshair_button`, plus the `0`–`100%` opacity slider on `crosshair_button`), adding one `hide_all_button` with two SVG icons on `FloatingToolbarWindow`, and adding four fields/signals to `HotkeyBindings` / `GlobalHotkeyListener` requires zero new third-party dependencies (`PySide6==6.12.0`, `pynput==1.8.2`).

## Decision

We will introduce **non-destructive visibility toggles** for all markings (global Hide All with an eye/closed-eye toolbar button) and per-category markings (**Pen**, **Rulers**, **Crosshairs**) via left-anchored right-click flyout menus and distinct global hotkeys.

1. **Model visibility state cleanly in `MarkingVisibilityState` on `ScreenDrawingOverlayWindow`.**
   - Define a small immutable `@dataclass(frozen=True, slots=True)` `MarkingVisibilityState` (in `ospr/overlay/screen_drawing_overlay_window.py` or a sibling helper):
     - `hide_all: bool = False`
     - `hide_pen: bool = False` *(covers both `FreehandStroke` and `StraightLineStroke`)*
     - `hide_rulers: bool = False` *(covers `AxisAlignedRulerStroke`)*
     - `hide_crosshairs: bool = False` *(covers `FullscreenCrosshairStroke`)*
   - Provide a pure helper `is_stroke_visible(self, stroke: Stroke) -> bool`:
     - Returns `False` immediately if `hide_all` is `True`.
     - Otherwise returns `not hide_pen` for `FreehandStroke | StraightLineStroke`, `not hide_rulers` for `AxisAlignedRulerStroke`, and `not hide_crosshairs` for `FullscreenCrosshairStroke`.
   - In `ScreenDrawingOverlayWindow.paintEvent()`, skip rendering any committed stroke where `not self._visibility.is_stroke_visible(stroke)`.
   - Inject `is_stroke_visible=self._visibility.is_stroke_visible` into `EraserTool` (optional predicate defaulting to `lambda _stroke: True` for backwards compatibility) so `EraserTool` never erases hidden markings.
   - **Auto-unhide on new stroke commit:** If the user explicitly draws or stamps a new stroke whose category is currently hidden (or while `hide_all` is `True`), clear `hide_all` (if set) and clear that category's hidden flag before repainting so newly created annotations are immediately visible instead of vanishing silently.
   - **Dirty-rect repaints & zero history mutation:** Toggling any visibility flag emits `visibility_changed = Signal(object)` (keeping toolbar checkboxes and the eye icon synchronized), repaints only the affected strokes via `self._repaint_strokes(...)` (respecting [ADR 2](0002-crosshair-ctrl-scroll-zoom.md)'s scaled crosshair strip padding), and never mutates `UndoRedoHistory` or clears the redo stack.

2. **Share the left-anchored right-click flyout menu across `crosshair_button`, `ruler_button`, and `draw_button`.**
   - Generalize the frameless left-anchored popup from [ADR 12](0012-crosshair-opacity-slider-menu.md) (`Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint`, anchored to the **left** of the clicked toolbar button with automatic right-side flip and multi-monitor clamping) for three tool buttons using `Qt.ContextMenuPolicy.CustomContextMenu`:
     - **Crosshair (`crosshair_button` right-click):** On the **same** flyout menu as [ADR 12](0012-crosshair-opacity-slider-menu.md)'s `0`–`100%` opacity slider, add a `"Hide Crosshairs"` `QCheckBox` (with hotkey hint e.g. `"Hide Crosshairs (F8)"`) controlling `hide_crosshairs`.
     - **Ruler (`ruler_button` right-click):** Opens a matching left-anchored flyout menu with a `"Hide Rulers (F7)"` `QCheckBox` controlling `hide_rulers`.
     - **Draw / Pen (`draw_button` right-click):** Opens a matching left-anchored flyout menu with a `"Hide Pen (F6)"` `QCheckBox` controlling `hide_pen`.
   - Right-clicking any tool button never toggles its active/checked drawing state, so users can hide or unhide any category in either `OverlayMode.STANDBY` or `OverlayMode.INTERACTIVE`.
   - If `hide_all` is `True` and the user unchecks a category's `"Hide ..."` checkbox (or toggles a category hotkey to unhide it), preserve independent category flags while showing a subtle muted note in the popup (e.g., `"All markings hidden (F5)"`)—or uncheck `hide_all` only via the eye button / `F5`—so toggling **Hide All** on and back off reliably restores every individual category's previous hidden/visible state.

3. **Add a global "Hide All Markings" eye toggle button to `FloatingToolbarWindow`.**
   - Add two `32×32` transparent SVG assets matching OSPR's existing icon style:
     - `ospr/assets/eye.svg` — open eye displayed when markings are visible (`hide_all is False`).
     - `ospr/assets/eyeClosed.svg` — closed/slashed eye displayed when all markings are hidden (`hide_all is True`).
   - Add a checkable `hide_all_button` (`@property` on `FloatingToolbarWindow`, kept **outside** `self._tool_buttons` so toggling it never deselects the active drawing tool or alters `OverlayMode`, placed in the canvas-actions section alongside Undo/Redo/Clear All):
     - Unchecked (`hide_all == False`): displays `eye.svg`, accessible name `"Hide All Markings"`, tooltip `"Hide All Markings (F5)"`.
     - Checked (`hide_all == True`): displays `eyeClosed.svg`, accessible name `"Show All Markings"`, tooltip `"Show All Markings (F5) — Markings hidden"`.
   - Expose `set_visibility_state(state: MarkingVisibilityState)` on `FloatingToolbarWindow` so toolbar button icon/checked state and all three right-click checkboxes stay synchronized whether triggered by mouse click or global hotkey.

4. **Extend `HotkeyBindings` and `GlobalHotkeyListener` with four distinct visibility hotkeys (`F5`–`F8`).**
   - Extend frozen `HotkeyBindings` (`ospr/hotkeys/global_hotkey_listener.py`) with four backwards-compatible default fields (preserving the existing uniqueness check across all 8 bindings):
     - `toggle_hide_all: keyboard.Key = keyboard.Key.f5` — Toggle **Hide All Markings** (`F5`)
     - `toggle_hide_pen: keyboard.Key = keyboard.Key.f6` — Toggle **Hide Pen** (`F6`)
     - `toggle_hide_ruler: keyboard.Key = keyboard.Key.f7` — Toggle **Hide Rulers** (`F7`)
     - `toggle_hide_crosshair: keyboard.Key = keyboard.Key.f8` — Toggle **Hide Crosshairs** (`F8`)
   - Add four corresponding typed Qt signals on `GlobalHotkeyListener`:
     - `toggle_hide_all_requested: Signal = Signal()`
     - `toggle_hide_pen_requested: Signal = Signal()`
     - `toggle_hide_ruler_requested: Signal = Signal()`
     - `toggle_hide_crosshair_requested: Signal = Signal()`
   - Update `_handle_key_press()` with stateless equality checks against the 8 configured keys only—preserving the strict security invariant that all other keystrokes are discarded immediately and never stored, buffered, cached, or logged, and that **Undo (`Ctrl+Z`) and Redo (`Ctrl+Y`) remain strictly unbound**.
   - Wire all four signals in `OsprApplication._connect_hotkeys()` to `ScreenDrawingOverlayWindow`'s toggle methods, and connect `ScreenDrawingOverlayWindow.visibility_changed` to `FloatingToolbarWindow.set_visibility_state()`.

## Rationale

- **Function keys (`F5`–`F8`) vs. printable keys (`H`, `+`, `-`, `=`) as global hotkey defaults (rejected as bare defaults).** Because `GlobalHotkeyListener` hooks keystrokes globally across every application on a daemon thread without modifier tracking or key suppression, binding bare `h`, `+`, `-`, or `=` would trigger visibility flips every time the user types text, writes code, or uses a calculator. Continuing the consecutive function-key sequence (`F1`–`F4` for tools/clear, `F5`–`F8` for visibility) is zero-collision for text entry, keeps `GlobalHotkeyListener` stateless (zero modifier-key tracking, zero keylogging risk), and leaves `HotkeyBindings` configurable if custom key bindings are exposed later in [ADR 5](0005-settings-dialog-and-persistence.md).
- **Non-destructive master `hide_all` mask + independent per-category flags vs. overwriting category flags on Hide All (rejected).** Overwriting `hide_pen`, `hide_rulers`, and `hide_crosshairs` when toggling Hide All would destroy the user's carefully chosen per-category visibility setup as soon as they toggle Hide All back off. Keeping `hide_all` as an independent master switch means toggling Hide All (`F5` or eye button) off restores the exact prior state of Pen, Rulers, and Crosshairs.
- **Sharing ADR 12's left-anchored flyout pattern across Draw, Ruler, and Crosshair vs. putting 4 visibility toggles directly on the toolbar (rejected).** Adding three extra per-category hide buttons directly to `FloatingToolbarWindow` would bloat toolbar height (compounding [ADR 8](0008-configurable-toolbar-size.md) layout pressure). Putting only the high-frequency **Hide All** eye button on the toolbar and placing per-category hide checkboxes inside each tool's left-anchored right-click menu keeps the toolbar clean and spatially intuitive.
- **Skipping hidden strokes in `EraserTool` vs. erasing invisible strokes (rejected).** Erasing invisible strokes causes silent data loss when the user hides one layer specifically to clean up another. Passing an optional `is_stroke_visible` predicate into `EraserTool` prevents accidental deletion while remaining 100% backwards-compatible with existing headless tests.
- **Assumptions, constraints, and requirements.**
  - Assumes `SECURITY_REVIEW.md` and `README.md` are updated to reflect the expanded 8-key stateless `HotkeyBindings` scope (`F1`–`F8`, still strictly zero keylogging and zero `Ctrl+Z`/`Ctrl+Y` bindings) and the two new SVG assets (`eye.svg`, `eyeClosed.svg`).
  - Assumes [ADR 6](0006-about-license-deployment-and-pipa.md)'s Privacy & PIPA disclosure updates its hotkey list from `F1`–`F4` to `F1`–`F8` when both ADRs ship.
  - Assumes existing tests in `tests/test_ospr.py` (`TestGlobalHotkeyListener.test_bindings_dataclass_defaults_and_validation` and `TestFloatingToolbarSvgIcons`) are updated for the new `HotkeyBindings` fields and SVG assets.
  - Headless tests (`tests/test_headless.py`) must verify `MarkingVisibilityState.is_stroke_visible()` across all 4 stroke types and `hide_all` combinations, `EraserTool` skipping hidden strokes, and `HotkeyBindings` uniqueness validation across all 8 keys.
  - Qt widget/integration tests (`tests/test_ospr.py`) must verify: right-clicking `crosshair_button`, `ruler_button`, and `draw_button` opens each left-anchored menu without changing `active_tool`; checking/unchecking each checkbox hides/unhides only that category's rendered strokes; clicking `hide_all_button` switches between `eye.svg` and `eyeClosed.svg` and hides/restores all markings while preserving individual category flags and `UndoRedoHistory`; pressing `F5`–`F8` from the background hotkey thread toggles each visibility flag and keeps the toolbar/menus synchronized; and committing a new stroke auto-unhides its category.

## Status

Implemented

## Consequences

- **Positive:**
  - Users can toggle visibility of **all** markings (`F5` or toolbar eye button) or individually hide/unhide **Pen** (`F6`), **Rulers** (`F7`), and **Crosshairs** (`F8`) non-destructively without losing strokes or disrupting Undo/Redo history.
  - Unifies right-click tool options (`Crosshair` opacity + hide checkbox, `Ruler` hide checkbox, `Draw` hide checkbox) into one consistent left-anchored flyout UX.
  - Clear open-eye / closed-eye toolbar feedback prevents confusion when markings are globally hidden.
- **Negative / Trade-offs:**
  - **Function-key overlap with host apps (`F5` refresh, `F7` caret browsing):** Because `pynput` observes global key presses without suppressing them, pressing `F5` while a browser has focus may also trigger a page refresh (the same trade-off OSPR already accepts for `F1`–`F4`; mitigated by keeping `HotkeyBindings` configurable and optionally rebindable in a future Settings tab).
  - **One extra toolbar button:** Adding `hide_all_button` increases `FloatingToolbarWindow` height by one button (`46 px` at default scale; managed by [ADR 8](0008-configurable-toolbar-size.md)).
  - **Expanded hotkey audit scope:** `GlobalHotkeyListener` moves from 4 to 8 configured keys (`F1`–`F8`), requiring updates to `SECURITY_REVIEW.md` and `TestGlobalHotkeyListener`.
- **Neutral / Follow-up:**
  - Update `README.md` (Hotkeys table, Toolbar Usage table, and Features list), `SECURITY_REVIEW.md`, and `TestFloatingToolbarSvgIcons` (`eye.svg`, `eyeClosed.svg`).
  - Wire the shared `ToolContextPopup` styling into [ADR 7](0007-dark-and-light-mode-toggle.md)'s `ThemePalette` (including monochrome SVG re-tinting for `eye.svg` / `eyeClosed.svg`).
