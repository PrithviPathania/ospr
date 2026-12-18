# ADR 2: Crosshair Ctrl+scroll line zoom

**Project-local forces.** `FullscreenCrosshairTool` (`ospr/tools/fullscreen_crosshair_tool.py`) renders a passive dotted purple guide (`QColor(168, 85, 247, 130)`, width `1`, `Qt.PenStyle.DotLine`) across the entire overlay canvas (`painter.window()`) and stamps a `FullscreenCrosshairStroke(center_point)` on left-click. `ScreenDrawingOverlayWindow` (`ospr/overlay/screen_drawing_overlay_window.py`) renders every committed `FullscreenCrosshairStroke` with a single hardcoded `2 px` dashed purple pen (`_pen_crosshair`, `QColor(168, 85, 247, 220)`, `Qt.PenStyle.DashLine`). On large 4K/HiDPI monitors, screen shares, or busy backgrounds, a fixed `2 px` crosshair line is often hard to see, and users have no way to scale the stamped crosshair lines larger or smaller without changing code.

**Technological forces.** When `ToolType.CROSSHAIR` is active, `ScreenDrawingOverlayWindow` is in `OverlayMode.INTERACTIVE` and paints a `QColor(0, 0, 0, 1)` fill so pointer events—including `QWheelEvent`—are delivered to it; however, `wheelEvent` was not previously overridden, and `keyPressEvent` / `keyReleaseEvent` inspected only `Qt.Key.Key_Shift` / `ShiftModifier`. Additionally, `ScreenDrawingOverlayWindow` relies on narrow horizontal and vertical dirty-rect strips (`FullscreenCrosshairTool.dirty_rects_for_point()`, `_DIRTY_RECT_PADDING = 12`) to repaint crosshairs efficiently rather than invalidating the full virtual desktop; thicker crosshair lines must dynamically expand strip padding so moving, stamping, erasing, undoing, or redoing thick crosshairs leaves zero repaint trails. Likewise, `FullscreenCrosshairStroke.hit_test()` must account for thicker strokes while preserving exact hit-test boundaries at the default `2 px` width. Finally, `SECURITY_REVIEW.md` restricts `GlobalHotkeyListener` to `F1`–`F4` and requires zero screen capture, zero file I/O, and zero network calls.

**Cost and maintenance forces.** OSPR targets Python 3.11+ with only `PySide6==6.12.0` and `pynput==1.8.2`. Scaling committed crosshair strokes directly via `QPen` width (where Qt's `Qt.PenStyle.DashLine` scales dash/gap lengths proportionally with pen width) adds zero dependencies, requires zero OS screen-recording permissions, and works identically across Windows, macOS, and Linux (including Wayland).

## Decision

We will implement **`Ctrl + Scroll` crosshair line scaling** integrated into `FullscreenCrosshairStroke`, `FullscreenCrosshairTool`, and `ScreenDrawingOverlayWindow`, triggered exclusively by holding `Ctrl` while scrolling the mouse wheel when `ToolType.CROSSHAIR` is active.

1. **Handle `Ctrl+Scroll` locally in `ScreenDrawingOverlayWindow.wheelEvent`.** We will override `wheelEvent(self, event: QWheelEvent)` on `ScreenDrawingOverlayWindow`. Only when `self._mode is OverlayMode.INTERACTIVE`, `self._active_tool is ToolType.CROSSHAIR`, and the zoom modifier is held (`Qt.KeyboardModifier.ControlModifier`, plus `Qt.KeyboardModifier.MetaModifier` on macOS so both `⌘+Scroll` and physical `Ctrl+Scroll` work) will we handle and accept the event; in all other states we will delegate to `super().wheelEvent(event)` without consuming the event. (Note: `event.modifiers()` reports live modifier state even when the overlay has not yet received keyboard focus, e.g., right after clicking `crosshair_button`, which has `NoFocus`.) We will accumulate `event.angleDelta().y()` against `QWheelEvent.DefaultDeltasPerStep` (`120`) so high-resolution trackpads and mice step smoothly instead of jumping to maximum size:
   - **Scroll up (`> 0`):** step up through discrete line-scale levels: `(1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0, 12.0, 16.0, 25.0, 36.0, 50.0, 75.0, 110.0, 160.0, 240.0, 360.0, 540.0, 800.0, 1200.0, 1800.0)` applied to the base `2 px` crosshair width → `(2, 3, 4, 6, 8, 12, 16, 24, 32, 50, 72, 100, 150, 220, 320, 480, 720, 1080, 1600, 2400, 3600)` logical px (from fine guides through `50 px` all the way to full-screen coverage).
   - **Scroll down (`< 0`):** step back down toward `1.0×` (`2 px`), hiding the zoom HUD badge at `1.0×`.
   - **Zero `pynput` changes:** We will **not** modify `GlobalHotkeyListener` or `HotkeyBindings`. `Ctrl+Z` and `Ctrl+Y` remain strictly unbound.

2. **Persist per-stroke `line_width` on immutable `FullscreenCrosshairStroke`.** We will add an optional `line_width: int = 2` field (default `2`, preserving full backwards compatibility) to `FullscreenCrosshairStroke`:
   - Clicking while in Crosshair mode commits `FullscreenCrosshairStroke(center_point=clicked_point, line_width=self.line_width)` at the exact unscaled logical cursor position and keeps the active zoom level so users can stamp multiple scaled crosshairs consecutively.
   - `ScreenDrawingOverlayWindow.paintEvent()` renders each committed `FullscreenCrosshairStroke` using `stroke.line_width` (reusing `_pen_crosshair` directly at `2 px`, or copying `_pen_crosshair` with `setWidth(stroke.line_width)` so both line thickness and `DashLine` dash/gap pattern scale proportionally).
   - `FullscreenCrosshairStroke.hit_test()` adds `max(0.0, (self.line_width - 2) / 2.0)` to `search_radius` so wide crosshairs can be erased naturally across their full visible thickness while keeping default `2 px` hit-testing identical.
   - Undo, Redo, Eraser, and Clear All preserve each stroke's exact `line_width` automatically through the immutable stroke dataclass.

3. **Render live scaled preview and compact clamped zoom HUD, with zero overhead at `1.0×`.**
   - At `1.0×` (`2 px`), `FullscreenCrosshairTool.render_active_preview()` renders the exact existing `1 px` passive dotted purple guide with no HUD badge.
   - When `zoom_factor > 1.0`, `render_active_preview()` previews the scaled crosshair lines using a translucent purple dashed band at `self.line_width` overlaid with the crisp `1 px` center dotted guide, plus a compact themed HUD pill (e.g., `6×  (12px)`) offset from the cursor and clamped inside the active monitor's bounds (sharing `_resolve_display_context()` with `RulerTool`, styled via [ADR 7](0007-dark-and-light-mode-toggle.md)-compatible color tokens).
   - Reset `zoom_factor` to `1.0×` (`2 px`) whenever `ToolType.CROSSHAIR` is deactivated or the overlay switches to `OverlayMode.STANDBY`. On `leaveEvent`, clear the passive preview while preserving `zoom_factor` across brief hovers over `FloatingToolbarWindow`.

4. **Scale dirty-rect strip padding and include HUD bounds.** We will add `FullscreenCrosshairTool.strip_padding_for_width(line_width, base_padding)` (`max(base_padding, (line_width // 2) + 8)`) and `hud_dirty_rect()` so `mouseMoveEvent`, `wheelEvent`, `leaveEvent`, `set_active_tool`, `set_mode`, and `_repaint_strokes` cleanly invalidate the full scaled strip width and previous/current HUD pill bounds without full-screen repaints or visual trails.

## Rationale

- **Scaling committed crosshair line thickness/dash size vs. optical pixel magnifier loupe (replaced).** The primary goal is making the persistent horizontal and vertical lines stamped by clicking the crosshair visibly bigger and easier to read on high-DPI displays and presentations—not magnifying desktop pixels in a separate loupe box. Scaling `FullscreenCrosshairStroke.line_width` directly achieves this with zero screen-capture calls, zero OS permission prompts (no macOS Screen Recording permission required), full Wayland compatibility, and negligible CPU/memory overhead.
- **Per-stroke `line_width` on immutable `FullscreenCrosshairStroke` vs. a single global mutable width (rejected).** Storing `line_width` on each committed stroke allows mixing thin `2 px` reference crosshairs and large `50 px`–full-screen highlight crosshairs on the same canvas while keeping `UndoRedoHistory` completely deterministic.
- **Discrete scale steps vs. arbitrary continuous float widths (rejected).** Stepping through a smooth geometric progression of integer pixel widths (`2 px` through `50 px` up to `3600 px`) ensures crisp pixel rendering, fine precision at small widths, and rapid scaling up to full-screen coverage without excessive scrolling.
- **Note on macOS `Ctrl` vs. `Cmd`.** In Qt on macOS, `Qt.KeyboardModifier.ControlModifier` maps by default to Command (`⌘`) and `Qt.KeyboardModifier.MetaModifier` maps to the physical Control key. Accepting both on `darwin` ensures intuitive behavior on macOS while keeping cross-platform behavior consistent.
- **Assumptions, constraints, and requirements.**
  - Assumes zero new runtime dependencies and zero OS screen capture.
  - Assumes `SECURITY_REVIEW.md` documents the local `ControlModifier` (and macOS `MetaModifier`) inspection inside `wheelEvent` exclusively for `ToolType.CROSSHAIR`.
  - Headless unit tests must verify discrete zoom-step transitions, wheel-delta accumulation, clamping at `1.0×` and `1800.0×` (`3600 px`), `FullscreenCrosshairStroke.line_width` validation and `hit_test()` radius scaling, dynamic dirty-rect strip padding, HUD clamping near screen edges (including negative multi-monitor offsets), and reset on deactivation.

## Status

Implemented

## Consequences

- **Positive:**
  - Users can smoothly scale stamped crosshair lines from `1×` (`2 px`) through `25×` (`50 px`) all the way up to `1800×` (`3600 px`, full-screen coverage) with `Ctrl + Scroll` and see an immediate live preview of the scaled line width before clicking.
  - Zero screen-capture APIs, zero OS Screen Recording permissions, zero new dependencies, and uniform behavior on Windows, macOS, and Linux.
  - Preserves OSPR's dirty-rect rendering discipline, immutable stroke history, and strict `F1`–`F4` global hotkey boundary.
- **Negative / Trade-offs:**
  - Very wide crosshairs (`50 px`–full-screen) cover large portions of the underlying screen (mitigated by keeping the default at `1×` / `2 px`, resetting to `1×` on deactivation, and allowing instant `Ctrl + Scroll Down` reduction).
- **Neutral / Follow-up:**
  - Extracting `_resolve_display_context()` from `_update_ruler_display_context()` simplifies `ScreenDrawingOverlayWindow` by sharing active-screen resolution between `RulerTool` and `FullscreenCrosshairTool`.
  - `FullscreenCrosshairTool.set_hud_colors()` exposes color tokens ready for live Dark/Light theme switching in [ADR 7](0007-dark-and-light-mode-toggle.md).
