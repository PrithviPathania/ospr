# ADR 3: Toolbar tool deselection and standby return

**Project-local forces.** Users report needing to press global hotkeys (`F1`, `F2`, `F4`) to deselect an active tool rather than returning to click-through `OverlayMode.STANDBY` directly from `FloatingToolbarWindow`. Inspecting the actual codebase reveals an important gap between **intended** behavior and **actual** usability/reliability:

1. In `ospr/toolbar/floating_toolbar_window.py`, `FloatingToolbarWindow` does **not** use `QButtonGroup`. Its four tool buttons (`draw_button`, `ruler_button`, `crosshair_button`, `eraser_button`) are `checkable=True` `QPushButton`s connected to `_on_tool_button_toggled()`, which manually unchecks sibling buttons with `blockSignals(True)` and emits `tool_changed.emit(self.active_tool)`. Clicking an already-checked button *does* uncheck it and emit `None` (and `select_tool(None)` exists, and `README.md` states "clicking the active tool button again returns the overlay to Standby").
2. **Topmost z-order occlusion:** Both `ScreenDrawingOverlayWindow` (`ospr/overlay/screen_drawing_overlay_window.py`) and `FloatingToolbarWindow` are created with `parent_widget=None` as independent top-level windows sharing the exact same flags: `FramelessWindowHint | WindowStaysOnTopHint | Tool`. `ScreenDrawingOverlayWindow` uses `Qt.FocusPolicy.StrongFocus` (to receive `Shift` key events) and paints a `QColor(0, 0, 0, 1)` alpha hit-test fill in `OverlayMode.INTERACTIVE`, whereas `FloatingToolbarWindow` buttons use `Qt.FocusPolicy.NoFocus`. However, `OsprApplication._on_overlay_mode_changed()` (`ospr/app.py`) calls `self._floating_toolbar_window.raise_()` **only** when `mode` transitions to `OverlayMode.INTERACTIVE`, and `set_mode()` returns early whenever `mode is self._mode`. Once a user clicks the overlay to draw, the window manager can activate and raise `ScreenDrawingOverlayWindow` *above* `FloatingToolbarWindow`, allowing the full-screen overlay's interactive fill to intercept clicks meant for the toolbar and forcing the user to fall back to `F1`/`F2`/`F4` (and leaving **no** mouse or hotkey escape when `ToolType.ERASER` is active, because Eraser has no hotkey).
3. **Lack of visual affordance and discoverability:** There is **no** dedicated Standby / Pointer (Deselect) button on the toolbar. Tooltips on `Draw`, `Ruler`, `Crosshair`, and `Eraser` do not mention that clicking the active button again returns to Standby, and `_TOOLBAR_BUTTON_STYLESHEET` defines no distinct `QPushButton:checked:hover` state. Users accustomed to pointer-based drawing apps (where you click an arrow cursor to stop drawing) cannot tell at a glance how to deselect a tool or whether clicking an active button works.
4. **Missing automated test coverage:** `tests/test_ospr.py` tests toggling `Draw` off via `GlobalHotkeyListener` (`F1` twice) and uses `toolbar.toggle_tool(...)`, but never clicks `draw_button`, `ruler_button`, `crosshair_button`, or `eraser_button` via `.click()` to verify deselection, nor verifies that the toolbar remains stacked above the overlay after an interactive canvas click.

**Technological forces.** On Windows, macOS, and Linux (X11), peer top-level `WindowStaysOnTopHint` windows compete for z-order whenever one receives focus/activation. Simply making `FloatingToolbarWindow` a `QWidget` child of `ScreenDrawingOverlayWindow` risks propagating widget attributes (such as `WA_TransparentForMouseEvents`), clipping, or tight lifecycle coupling between two windows that `OsprApplication` deliberately decouples. Meanwhile, `ToolType` (`ospr/tools/drawing_tool.py`) represents strictly *interactive* drawing tools (`DRAW`, `RULER`, `CROSSHAIR`, `ERASER`), and `FloatingToolbarWindow.active_tool` / `ScreenDrawingOverlayWindow.set_active_tool()` use `None` to mean `OverlayMode.STANDBY`.

**Cost and maintenance forces.** Fixing both the discoverability gap and the z-order/focus issue requires small, localized changes in `FloatingToolbarWindow`, `ScreenDrawingOverlayWindow`, `OsprApplication`, and `tests/test_ospr.py`, with zero new dependencies.

## Decision

We will make deselecting tools directly from `FloatingToolbarWindow` unmistakable, reliable across repeated canvas clicks, and covered by automated tests—without changing the `ToolType` enum or `GlobalHotkeyListener`.

1. **Add a dedicated Standby / Pointer (Deselect) button to `FloatingToolbarWindow`.** We will add a checkable `standby_button` (exposed as a `@property` on `FloatingToolbarWindow`, placed directly below the drag handle and above `draw_button`, with a pointer/cursor glyph such as `↖` or matching icon asset and tooltip `"Pointer / Standby — Click to deselect active tool and click through"`). We will keep `standby_button` **outside** `self._tool_buttons` so `ToolType` remains strictly the set of interactive tools and `FloatingToolbarWindow.active_tool` continues to return `None` when in Standby. We will synchronize `standby_button`'s checked state via a helper `_sync_standby_button()` (with `blockSignals(True)`):
   - Checked (styled with a subtle neutral/slate active border distinct from the blue `#2563eb` interactive-tool highlight, via [ADR 7](0007-dark-and-light-mode-toggle.md)) whenever `self.active_tool is None`.
   - Unchecked whenever any tool in `self._tool_buttons` is active.
   - Clicking `standby_button` while a tool is active calls `self.select_tool(None)`, returning `ScreenDrawingOverlayWindow` to `OverlayMode.STANDBY` (which runs `_cancel_active_gesture()`, clears crosshair and eraser previews, and restores `WA_TransparentForMouseEvents` / Win32 `WS_EX_TRANSPARENT`).
   - Clicking `standby_button` while already in Standby immediately re-checks it (cannot be toggled to an ambiguous "neither standby nor tool" state) and does **not** emit a redundant `tool_changed` signal.

2. **Preserve and strengthen click-again-to-deselect on every tool button.** We will retain non-exclusive toggling for all buttons in `self._tool_buttons` (`Draw`, `Ruler`, `Crosshair`, `Eraser`, and future `Section Eraser` from [ADR 4](0004-partial-stroke-section-eraser.md))—if a `QButtonGroup` is ever introduced later, it **must** keep `setExclusive(False)`. We will:
   - Append `"(click again to deselect)"` (or concise equivalent) to every tool button tooltip.
   - Add a distinct `QPushButton:checked:hover` rule in the toolbar stylesheet (composed with [ADR 7](0007-dark-and-light-mode-toggle.md)) so hovering an active tool clearly signals clickability.
   - Guard `select_tool()` so it emits `tool_changed` only when `self.active_tool` actually changes (avoiding redundant `tool_changed(None)` churn when clicking `standby_button` repeatedly).
   - Remove the unused `self._drawing_tool_types` tuple in `FloatingToolbarWindow.__init__` during the same cleanup if still unreferenced.

3. **Guarantee `FloatingToolbarWindow` remains stacked above `ScreenDrawingOverlayWindow`.** We will establish both declarative window ownership (at the `QWindow` level, without `QWidget` parenting) and reactive re-raising in `OsprApplication`:
   - Once both windows are shown (or their `windowHandle()` is created, via `winId()`/`QEvent.Type.WinIdChange`), call `toolbar_window_handle.setTransientParent(overlay_window_handle)` so the window manager keeps the floating toolbar ordered above the overlay on Windows, macOS, and X11 without inheriting `WA_TransparentForMouseEvents` or widget coordinate clipping. (We will verify on Windows that setting `transientParent` on a `WS_EX_TRANSPARENT` overlay does **not** make the toolbar click-through or block interaction when the overlay is in `STANDBY`; if a platform quirk occurs, we will skip `setTransientParent` on that platform and rely on explicit z-order hooks.)
   - Emit an `interaction_activated = Signal()` (or `overlay_activated` / `pointer_pressed`) from `ScreenDrawingOverlayWindow` on `changeEvent` (`QEvent.Type.ActivationChange` when `self.isActiveWindow()`) and inside `mousePressEvent` when `self._mode is OverlayMode.INTERACTIVE`. Connect it in `OsprApplication` to call `self._floating_toolbar_window.raise_()` without calling `activateWindow()` (so keyboard focus stays on the overlay and holding `Shift` for 45° lines or vertical rulers continues working seamlessly). Also re-raise the toolbar in `_on_overlay_mode_changed` and whenever `ScreenDrawingOverlayWindow._on_screens_changed` runs.

4. **Add automated regression tests.** We will add tests in `tests/test_ospr.py` verifying:
   - Clicking each tool button (`draw_button`, `ruler_button`, `crosshair_button`, `eraser_button`) via `.click()` activates `OverlayMode.INTERACTIVE`, unchecks `standby_button`, and clicking the same button a second time returns `active_tool` to `None`, re-checks `standby_button`, and restores `OverlayMode.STANDBY` and `WA_TransparentForMouseEvents`.
   - Clicking `standby_button` while any tool (including `Eraser`) is active returns to `OverlayMode.STANDBY`, cancels any in-progress gesture (e.g., mid-drag `Draw` or `Ruler`, and commits any already-erased `EraserTool` batch), and clears crosshair/eraser previews.
   - Clicking `standby_button` while already in Standby keeps it checked and emits no duplicate `tool_changed` signal.
   - Activating or clicking `ScreenDrawingOverlayWindow` in `INTERACTIVE` mode invokes `FloatingToolbarWindow.raise_()` and keeps `F1`/`F2`/`F4` hotkey toggles synchronized with `standby_button`.

## Rationale

- **Dedicated Standby button + click-again-to-deselect vs. click-again-to-deselect alone (rejected).** Relying solely on re-clicking the active tool leaves no visual affordance for users unfamiliar with `README.md`, provides no "currently in click-through mode" indicator (currently Standby is only signified by *all* buttons looking unchecked), and fails discoverability tests. Pairing a Pointer/Standby button with preserved click-again-to-deselect matches users' expectations from both vector editors (explicit cursor tool) and OSPR's existing toggle documentation.
- **Dedicated Standby button vs. adding `ToolType.NONE` / `ToolType.STANDBY` (rejected).** Adding a sentinel member to `ToolType` would break existing callers and tests (`tests/test_ospr.py` checks `self.assertIsNone(toolbar.active_tool)`), require updating every `tool is not None` guard in `ScreenDrawingOverlayWindow`, and blur the domain distinction between an active tool and Standby mode.
- **Checkable `standby_button` vs. a non-checkable disabled-when-standby "Deselect" button (rejected).** A disabled button works when a tool is active, but a checkable Pointer/Standby button doubles as a clear, always-visible status badge showing the user is safely in click-through mode (styled distinctly from active drawing tools so the user never mistakes Standby for drawing).
- **Deferred alternative: Binding `Escape` to deselect.** The user specifically asked to deselect tools *from the toolbar* rather than using hotkeys, and adding `Escape` would require carefully scoping it to local `ScreenDrawingOverlayWindow.keyPressEvent` (never `GlobalHotkeyListener`, where it would violate the four-key contract and interfere with other apps). If desired later, local `Escape` in `INTERACTIVE` mode can be added separately.
- **Assumptions, constraints, and requirements.**
  - Assumes `FloatingToolbarWindow.raise_()` does not steal focus from `ScreenDrawingOverlayWindow` (must be verified manually on Windows 11, macOS, and Linux X11 while holding `Shift` mid-drag).
  - Assumes no external caller relies on `select_tool(None)` emitting `tool_changed(None)` when already in `STANDBY`.
  - Keep `standby_button` accessible (`setAccessibleName("Pointer / Standby")`) for assistive tools and automated GUI inspection.

## Status

Implemented

## Consequences

- **Positive:**
  - Users can return to Standby mode from the toolbar in two intuitive ways—clicking the dedicated Pointer/Standby button or re-clicking the active tool—for every tool including `Eraser` (which has no hotkey).
  - The toolbar visibly confirms whether OSPR is in click-through Standby mode (neutral checked Pointer button) or Interactive mode (blue checked tool button).
  - Fixing the topmost z-order occlusion prevents `ScreenDrawingOverlayWindow` from blocking toolbar clicks after the user interacts with the canvas.
  - Preserves `ToolType`, `active_tool: ToolType | None`, and `GlobalHotkeyListener` (`F1`–`F4`) without breaking existing API contracts.
- **Negative / Trade-offs:**
  - Adds one additional button (`46×46` px at default `1.0×` scale) to `FloatingToolbarWindow` (addressed alongside other new buttons by [ADR 8](0008-configurable-toolbar-size.md)).
  - `QWindow.setTransientParent()` can exhibit subtle quirks across Linux X11 window managers, macOS `Tool` windows, and Windows `WS_EX_TRANSPARENT` layered HWNDs, requiring manual smoke testing on each target OS.
- **Neutral / Follow-up:**
  - Update `README.md`'s Toolbar Usage table and Standby description to include the Pointer/Standby button.
  - Any future modal dialog (such as `QFileDialog` in [ADR 1](0001-canvas-presets-and-slots.md) or `SettingsDialog` in [ADR 5](0005-settings-dialog-and-persistence.md)) continues to call `select_tool(None)` so `standby_button` automatically highlights while the overlay enters Standby.
