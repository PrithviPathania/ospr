# ADR 14: Confine crosshairs strictly to the clicked display monitor

**Project-local forces.** `ScreenDrawingOverlayWindow` (`ospr/overlay/screen_drawing_overlay_window.py`) spans the union of all connected displays (`_configure_virtual_desktop_geometry()`). While `RulerTool` (`ospr/tools/ruler_tool.py`) already confines its dashed screen-edge guides to the active monitor's `screen_bounds` (resolved via `ScreenDrawingOverlayWindow._resolve_display_context()`, extracted in [ADR 2](0002-crosshair-ctrl-scroll-zoom.md)), `FullscreenCrosshairStroke` (`ospr/models/fullscreen_crosshair_stroke.py`) and `FullscreenCrosshairTool` (`ospr/tools/fullscreen_crosshair_tool.py`) still draw across the entire multi-monitor virtual desktop:
1. `ScreenDrawingOverlayWindow.paintEvent()` draws every committed `FullscreenCrosshairStroke` from `0` to `canvas_width` and `0` to `canvas_height`, causing horizontal lines on side-by-side monitors (or vertical lines on stacked monitors) to shoot across adjacent displays.
2. `FullscreenCrosshairTool.render_active_preview()` draws its passive guide and zoomed line preview from `0` to `painter.window().width()` / `height()`, leaking the hover preview onto neighboring monitors even though `FullscreenCrosshairTool` already tracks `self._screen_bounds`.
3. With [ADR 2](0002-crosshair-ctrl-scroll-zoom.md)'s wide and full-screen crosshair line widths (`2 px` through `50 px` up to `3600 px`), a thick crosshair stamped on Monitor 1 can spill hundreds of pixels across the monitor seam and cover Monitor 2 entirely.
4. `FullscreenCrosshairStroke.hit_test()` checks only perpendicular distance to `center_point.x()` and `center_point.y()` with no screen-bounds check, allowing an `EraserTool` sweep on Monitor 2 to unintentionally erase a crosshair placed on Monitor 1.

**Technological forces.**
- **Wide-pen bleed across monitor seams:** Simply shortening `painter.drawLine()` endpoints to `[bounds_left, bounds_right]` and `[bounds_top, bounds_bottom]` is **not** sufficient when `stroke.line_width` is large (e.g., `50 px`–`3600 px` from [ADR 2](0002-crosshair-ctrl-scroll-zoom.md)): a `QPen` centered on a point near the seam bleeds `line_width / 2` perpendicularly into the adjacent monitor, and cap geometry can extend past the line endpoints. Hard clipping via `QPainter.setClipRect(bounds)` is required to guarantee zero pixel bleed onto neighboring monitors at any zoom width.
- **Multi-monitor coordinate offsets & mixed DPI:** On Windows, macOS, and Linux X11, secondary monitors may sit at positive offsets (`x = 1920`), negative offsets (`x = -1920`, `y = -1080`), or heterogeneous resolutions/orientations (e.g., landscape primary + portrait secondary). `ScreenDrawingOverlayWindow._resolve_display_context(point)` already maps each `QScreen.geometry()` into overlay-local logical coordinates (`QRect(self.mapFromGlobal(screen_geometry.topLeft()), screen_geometry.size())`), which handles positive, negative, and mixed-size layouts uniformly.
- **Dirty-rect repaint efficiency:** Confining both the passive preview and committed crosshair dirty strips to `screen_bounds` avoids unnecessarily invalidating and repainting unaffected monitors during cursor motion, stamping, erasing, opacity changes ([ADR 12](0012-crosshair-opacity-slider-menu.md)), or visibility toggles ([ADR 13](0013-marking-visibility-toggles-and-hotkeys.md)).
- **Backwards compatibility:** Existing tests and callers instantiate `FullscreenCrosshairStroke(center_point=QPoint(...))` without passing `screen_bounds`, so `screen_bounds` must remain optional with a safe fallback when omitted.

**Cost and maintenance forces.** Reusing the existing `_resolve_display_context()` helper and `FullscreenCrosshairTool._screen_bounds` requires only a small optional field on `FullscreenCrosshairStroke` plus clipped drawing, bounded hit-testing, and bounded dirty-rect helpers—zero new dependencies and zero platform-specific code.

## Decision

We will confine every placed crosshair (and active crosshair hover preview) strictly to the single display monitor (`screen_bounds`) on which the cursor/click occurs, guaranteeing zero visual or hit-test bleed onto adjacent monitors at every line width from `2 px` up to `3600 px`.

1. **Store optional `screen_bounds` on immutable `FullscreenCrosshairStroke`.**
   - Add `screen_bounds: QRect | None = None` to `FullscreenCrosshairStroke` (`ospr/models/fullscreen_crosshair_stroke.py`), storing the overlay-local logical `QRect` of the clicked display monitor (defaulting to `None` for backwards compatibility with existing callers/tests).
   - Validate in `__post_init__` that when `screen_bounds is not None`, `not screen_bounds.isEmpty()` (raising `ValueError` on empty/invalid bounds).
   - When `FullscreenCrosshairTool.handle_mouse_press(position)` commits a stroke, it resolves/uses its active display `self._screen_bounds` (already refreshed in `ScreenDrawingOverlayWindow.mousePressEvent()` via `self._update_crosshair_display_context(position)`) and stamps `FullscreenCrosshairStroke(center_point=clicked_point, line_width=self.line_width, screen_bounds=QRect(self._screen_bounds))`.
   - Ensure clicks cannot stamp a crosshair onto a monitor other than the one containing `clicked_point` (verify `self._screen_bounds.contains(clicked_point)` via `_resolve_display_context(clicked_point)` before committing; if a synthetic/programmatic coordinate falls outside the resolved screen, clamp or fall back cleanly to the resolved display bounds).

2. **Clip committed and preview crosshair rendering strictly to `screen_bounds`.**
   - **Committed strokes in `ScreenDrawingOverlayWindow.paintEvent()`:** For each `FullscreenCrosshairStroke`:
     - Determine `bounds: QRect = stroke.screen_bounds if stroke.screen_bounds is not None else QRect(0, 0, canvas_width, canvas_height)`.
     - Skip the stroke early if `not bounds.intersects(dirty_rect)`.
     - Wrap drawing in `painter.save()` / `painter.setClipRect(bounds, Qt.ClipOperation.IntersectClip)` / `painter.restore()` and draw the horizontal segment `(bounds.left(), center.y()) -> (bounds.left() + bounds.width(), center.y())` and vertical segment `(center.x(), bounds.top()) -> (center.x(), bounds.top() + bounds.height())`.
     - Because `IntersectClip` clips the rasterized stroke against `bounds`, even a `3600 px` full-screen crosshair ([ADR 2](0002-crosshair-ctrl-scroll-zoom.md)) fills **only** the clicked monitor and leaves neighboring monitors 100% untouched.
   - **Passive preview in `FullscreenCrosshairTool.render_active_preview()`:** Apply the exact same `painter.save()` / `painter.setClipRect(bounds, Qt.ClipOperation.IntersectClip)` clamping using `self._screen_bounds` (intersected with `painter.window()`) before drawing both the scaled preview band and the `1 px` dotted passive guide—so hovering on Monitor 1 never projects lines onto Monitor 2, while keeping the compact zoom HUD pill ([ADR 2](0002-crosshair-ctrl-scroll-zoom.md)) clamped inside `self._screen_bounds` as today.

3. **Confine `hit_test()` and dirty-rect strips to `screen_bounds`.**
   - **Bounded `FullscreenCrosshairStroke.hit_test(cursor_position, search_radius)`:**
     - When `self.screen_bounds is None`, retain the existing unbounded full-canvas behavior.
     - When `self.screen_bounds is not None`:
       - Compute `bounds_left = bounds.left()`, `bounds_right = bounds.left() + bounds.width() - 1`, `bounds_top = bounds.top()`, `bounds_bottom = bounds.top() + bounds.height() - 1`.
       - First reject immediately if `cursor_position` lies outside `bounds` expanded by `search_radius` (`x < bounds_left - search_radius` or `x > bounds_right + search_radius` or `y < bounds_top - search_radius` or `y > bounds_bottom + search_radius`), preventing an eraser on Monitor 2 from erasing a Monitor 1 crosshair (even when Monitor 1 has a `3600 px` wide crosshair whose `effective_radius` would otherwise reach across the seam!).
       - Within that monitor, evaluate `is_near_horizontal_axis` and `is_near_vertical_axis` using `effective_radius = search_radius + max(0.0, (self.line_width - 2) / 2.0)`.
   - **Bounded dirty rects:** Extend `FullscreenCrosshairTool.dirty_rects_for_point()` with an optional `screen_bounds: QRect | None = None` parameter (default `None` for backwards compatibility). When provided, compute the horizontal and vertical strips strictly within `screen_bounds` and intersect them with `screen_bounds` so `mouseMoveEvent`, `wheelEvent`, `leaveEvent`, and `_repaint_strokes()` invalidate only the active monitor.
   - **Update `_stroke_bounding_rect()`:** For a `FullscreenCrosshairStroke` with non-null `screen_bounds`, `paintEvent()` can skip the stroke completely whenever `dirty_rect` lies on another monitor (`not stroke.screen_bounds.intersects(dirty_rect)`).

4. **Monitor-topology and cross-ADR integration.**
   - **Display topology changes (`_on_screens_changed` / `_on_screen_geometry_changed`):** Existing committed strokes preserve their stored overlay-local `center_point` and `screen_bounds` consistently with `AxisAlignedRulerStroke` and `FreehandStroke`; active preview bounds refresh automatically on the next `_update_crosshair_display_context()`.
   - **Preset serialization ([ADR 1](0001-canvas-presets-and-slots.md)):** Serialize `screen_bounds` as an optional `[x, y, width, height]` array (`null` when omitted in v1 presets) so saved multi-monitor presets retain per-monitor confinement.
   - **Opacity & visibility ([ADR 12](0012-crosshair-opacity-slider-menu.md), [ADR 13](0013-marking-visibility-toggles-and-hotkeys.md)):** Per-monitor clipping composes transparently with live crosshair opacity and non-destructive Hide/Unhide toggles.

## Rationale

- **`QPainter.setClipRect(bounds, IntersectClip)` + bounded line endpoints vs. bounded line endpoints alone (rejected).** Bounded endpoints alone fail for wide crosshairs (`line_width > 2` from [ADR 2](0002-crosshair-ctrl-scroll-zoom.md)): a `100 px` or `3600 px` crosshair placed near a monitor edge would visually spill onto the adjacent monitor. Clipping with `IntersectClip` guarantees pixel-exact isolation at the monitor seam for every width while respecting Qt's paint event clip region.
- **Storing `screen_bounds: QRect | None` on `FullscreenCrosshairStroke` vs. re-resolving `QApplication.screenAt(mapToGlobal(center_point))` inside `paintEvent()` (rejected).** Re-querying `QApplication.screenAt()` on every repaint couples stroke rendering and `hit_test()` to live OS window-manager state, breaks headless unit tests (`tests/test_headless.py`, which run without `QApplication`), and adds per-stroke lookup work during paint loops. Storing `screen_bounds` directly on the immutable stroke keeps `hit_test()` pure/headless and `paintEvent()` fast and deterministic.
- **Confining both the passive hover preview and committed crosshairs vs. confining only committed crosshairs (rejected).** If the passive preview crossed onto Monitor 2 while hovering on Monitor 1 and then abruptly vanished from Monitor 2 upon clicking, the visual mismatch would look like a rendering bug. Confining both preview and committed strokes to the active monitor delivers consistent WYSIWYG feedback.
- **Assumptions, constraints, and requirements.**
  - Assumes `ScreenDrawingOverlayWindow._resolve_display_context()` remains the single source of truth for resolving active monitor overlay-local `QRect` bounds across `RulerTool` and `FullscreenCrosshairTool`.
  - Assumes single-monitor setups experience zero behavioral change (the single monitor's `screen_bounds` equals the full overlay rect).
  - Headless unit tests (`tests/test_headless.py`) must verify: `FullscreenCrosshairStroke` with `screen_bounds` rejects empty rects; `hit_test()` hits inside the owning monitor (including thick `50 px` / `3600 px` widths) and returns `False` on an adjacent monitor (both positive-offset right monitors and negative-offset left monitors); `dirty_rects_for_point()` stays strictly inside `screen_bounds`; and `screen_bounds=None` preserves legacy behavior.
  - Qt widget/integration tests (`tests/test_ospr.py`) must verify on a simulated dual-monitor canvas (e.g., Monitor 1 `QRect(0, 0, 400, 300)` and Monitor 2 `QRect(400, 0, 400, 300)`): clicking on Monitor 1 commits `screen_bounds == QRect(0, 0, 400, 300)`; rendering both a standard `2 px` crosshair and a `3600 px` full-screen crosshair (and passive hover preview) paints Monitor 1 while leaving every pixel of Monitor 2 completely untouched (`alpha == 0`); and sweeping `EraserTool` across Monitor 2 does not erase Monitor 1's crosshair.

## Status

Implemented

## Consequences

- **Positive:**
  - Multi-monitor users can place standard, wide (`50 px`), or full-screen (`3600 px`) crosshairs on one display without cluttering or tinting adjacent monitors.
  - Eliminates cross-monitor accidental erasure when using `EraserTool` on a neighboring display.
  - Improves multi-monitor repaint efficiency by scoping dirty strips and `paintEvent()` clipping strictly to the affected display.
  - Matches `RulerTool`'s existing per-monitor edge-guide scoping for consistent multi-monitor UX across OSPR.
- **Negative / Trade-offs:**
  - **No single crosshair spanning multiple monitors:** Users who previously wanted one horizontal guide line to bridge across two side-by-side monitors would now need to click once on each monitor (acceptable trade-off matching the requested single-screen behavior; a future modifier/setting could opt into virtual-desktop span if ever needed).
  - **Stored bounds snapshot on monitor hot-plug:** If a user reconfigures monitor positions/resolutions while crosshairs are already placed, stored overlay-local `screen_bounds` reflect the layout at placement time (consistent with existing stroke coordinate storage in OSPR).
- **Neutral / Follow-up:**
  - Update `README.md` (Crosshair description) to note that crosshairs are confined to the clicked display on multi-monitor setups.
  - Update [ADR 1](0001-canvas-presets-and-slots.md) serializer when implemented to include optional `screen_bounds` on `FullscreenCrosshairStroke`.
