# ADR 16: Configurable Pen and Ruler Stroke Sizing (Slider, Scroll & Alt+Right-Drag)

**Project-local forces.** OSPR now offers interactive sizing controls on both **Crosshair** (`Ctrl + Scroll` in [ADR 2](0002-crosshair-ctrl-scroll-zoom.md)) and **Section Eraser** (right-click slider, `Scroll` without `Ctrl`, and `Alt + Right-Click` drag in [ADR 4](0004-partial-stroke-section-eraser.md)). By contrast, **Draw** (`ToolType.DRAW` — freehand red strokes and `Shift`-snapped amber straight lines) and **Ruler** (`ToolType.RULER` — cyan horizontal and vertical axis-aligned rulers) remain fixed at a hardcoded `3 px` pen width in `ScreenDrawingOverlayWindow` (`_pen_freehand`, `_pen_straight`) and `RulerTool` (`_pen_ruler`). Users cannot draw fine `1 px` precision annotations, bold highlighter-style `20–100 px` callouts, or thicker high-visibility ruler bars. `ToolContextPopup` already provides the left-anchored right-click flyout menus for both **Draw** (`Hide Pen (F6)`) and **Ruler** (`Hide Rulers (F7)`), and `GlobalHotkeyListener` must remain strictly locked to `F1`–`F8`.

**Technological forces.** Several vector-model and rendering invariants govern per-stroke sizing:
1. `FreehandStroke`, `StraightLineStroke`, and `AxisAlignedRulerStroke` are immutable `@dataclass(frozen=True, slots=True)` models in `ospr/models/` with no `line_width` field. Storing `line_width` on each committed stroke (rather than mutating global paint pens retroactively) ensures resizing only affects new strokes and preserves existing annotations on canvas and across undo/redo—matching `FullscreenCrosshairStroke.line_width` ([ADR 2](0002-crosshair-ctrl-scroll-zoom.md)).
2. Both whole-stroke `EraserTool` (`hit_test()`) and partial-stroke `SectionEraserTool` (`ospr/models/stroke_geometry.py`) must remain accurate for wide strokes. While whole-stroke `hit_test()` expands by `extra_stroke_half_width(line_width)` so clicking the visible outer rim deletes the stroke, partial-stroke section erasing on wide strokes (`line_width > 3 px`) **cannot** rely on 1D centerline splitting: cutting the centerline slices the entire `100 px` cross-section and paints a `50 px` rounded cap regardless of the eraser's radius, making `2 px` and `100 px` section erasers behave identically. Instead, wide strokes must be carved in 2D vector space (`QPainterPathStroker` + `QPainterPath.subtracted()`) using strictly the eraser's own radius.
3. Dirty-rect repainting (`_line_dirty_rect`, `FreehandStroke.bounding_rect`, `RulerTool.preview_dirty_rect`, and `stroke_geometry._split_freehand_stroke`) uses fixed `8–14 px` margins that would clip wide strokes (`20–100 px`) during drawing, erasing, or undo/redo.
4. `RulerTool`'s measurement HUD sits `_HUD_LINE_OFFSET = 24 px` from the ruler centerline; wide horizontal/vertical rulers (`>= 20 px`) would overlap the HUD pill unless the offset scales with half the stroke width.

**Cost and maintenance forces.** Factoring the shared integer width validation, wheel-delta accumulation, `Alt + Right-Click` outward/inward rim-drag resize math, and live preview-ring rendering into one small controller (`ospr/tools/stroke_size_control.py`) keeps `ScreenDrawingOverlayWindow` (inline `ToolType.DRAW`) and `RulerTool` DRY with zero new dependencies, zero `QtWidgets` imports inside `ospr/models/` or `ospr/tools/`, and full headless testability.

## Decision

We will add independent, per-stroke configurable sizing (`1 px`–`100 px`, default `3 px`) to **Draw** (shared by freehand and `Shift`-snapped straight lines) and **Ruler**, mirroring [ADR 4](0004-partial-stroke-section-eraser.md)'s three synchronized controls without adding any toolbar buttons or global hotkeys:

1. **Add backwards-compatible `line_width: int = 3` to Pen and Ruler stroke models.**
   - Add `DEFAULT_STROKE_LINE_WIDTH = 3`, `MIN_STROKE_LINE_WIDTH = 1`, `MAX_STROKE_LINE_WIDTH = 100`, `STROKE_WIDTH_WHEEL_STEP = 1`, and `extra_stroke_half_width(line_width)` in `ospr/models/stroke.py`.
   - Add `line_width: int = DEFAULT_STROKE_LINE_WIDTH` to `FreehandStroke`, `StraightLineStroke`, and `AxisAlignedRulerStroke`, validating `line_width >= 1` in `__post_init__` and defensively copying `QPoint` endpoints on `StraightLineStroke` and `AxisAlignedRulerStroke`.
   - Expand `hit_test()` on all three models by `extra_stroke_half_width(self.line_width)` so at default `3 px` behavior is 100% unchanged and wide strokes remain erasable along their full visible edge by the whole-stroke eraser.
   - Add immutable `CarvedStroke` + `StrokeStyleKind` (`ospr/models/carved_stroke.py`) and 2D vector subtraction in `ospr/models/stroke_geometry.py` so section-erasing wide Pen/Ruler strokes (`line_width > 3 px`) or wide Crosshairs (`line_width > 2 * radius`) converts the stroked outline to a 2D `QPainterPath`, subtracts strictly the eraser's own swept capsule `C(cap_start, cap_end, radius)` (never inflated by `stroke.line_width`), splits disjoint islands while keeping holes attached to their enclosing island, and preserves ADR 12 live crosshair opacity, ADR 13 per-category visibility, ADR 14 single-monitor clipping, and single-step Undo/Redo.

2. **Add a shared `StrokeSizeController` (`ospr/tools/stroke_size_control.py`).**
   - Manages validated/clamped integer `line_width` in `[1, 100]` (default `3`), wheel-delta accumulation (`±1 px` per wheel step, clearing leftover delta at bounds for immediate reverse response), and `Alt + Right-Click` resize state.
   - Uses diameter-matched rim-anchored resize geometry: pressing `Alt + Right-Click` at `position` places `resize_center` at `(position.x() - round(line_width / 2.0), position.y())` so the pointer grabs the right rim of a circular preview ring whose diameter equals `line_width`; dragging outward enlarges and dragging inward shrinks smoothly down to `1 px` (clamping `dx <= 0` to `min_width` to avoid bounce-back past center), never committing strokes during resize, and reverting to the starting width on `cancel()` / `Escape`.
   - Renders the live preview ring (stroke-colored border + subtle tint, guide line, and clamped `{width} px` badge pill) and computes padded dirty rects.

3. **Expose all three synchronized controls for both Draw and Ruler (no new global hotkeys).**
   - **Right-click UI slider:** Extend `ToolContextPopup` (`ospr/toolbar/tool_context_popup.py`) with optional backwards-compatible `include_size_slider`, `size_slider_title`, `initial_size`, `min_size`, `max_size` parameters, `size_changed` signal, `size_slider` / `size_value_label` / `stroke_size` properties, and signal-blocked `set_stroke_size()`. Embed `"Pen Size"` (red accent `#ef4444`) above `Hide Pen (F6)` and `"Ruler Size"` (cyan accent `#0ea5e9`) above `Hide Rulers (F7)`.
   - **Mouse-wheel scroll (without `Ctrl`):** In `ScreenDrawingOverlayWindow.wheelEvent`, adjust **Pen Size** when `ToolType.DRAW` is active and **Ruler Size** when `ToolType.RULER` is active (`±1 px` per notch, ignored when `Ctrl` is held).
   - **`Alt + Right-Click` drag:** While `ToolType.DRAW` or `ToolType.RULER` is active, start/update/end `StrokeSizeController` resize drag live without drawing a stroke or mutating `UndoRedoHistory`; pressing `Esc` cancels and restores the pre-drag width.
   - **Hover & active previews:** Show a subtle circular brush preview ring matching `pen_line_width` while hovering in `ToolType.DRAW` (cleared on `leaveEvent`, tool change, or `STANDBY`); show the `RulerTool` size ring and badge during `Alt + Right-Click` resizing while keeping passive ruler hover uncluttered.
   - Wire bidirectional `toolbar.pen_size_changed` ↔ `overlay.set_pen_line_width` and `toolbar.ruler_size_changed` ↔ `overlay.set_ruler_line_width` in `OsprApplication._connect_windows()`.

4. **Scale rendering pens, dirty rects, and ruler HUD offset dynamically.**
   - `ScreenDrawingOverlayWindow.paintEvent()` renders each `FreehandStroke`, `StraightLineStroke`, and `AxisAlignedRulerStroke` with its own `stroke.line_width` (fast-path reusing the cached pen when widths match).
   - `_stroke_bounding_rect()`, Draw incremental dirty rects, and `RulerTool.preview_dirty_rect()` use `max(_DIRTY_RECT_PADDING, (line_width // 2) + 8)` so wide strokes leave zero clipped artifacts during drawing, erasing, or undo/redo.
   - `RulerTool._compute_hud_rect()` scales the HUD pill offset to `max(_HUD_LINE_OFFSET, (line_width // 2) + 16)` while keeping edge-distance guide lines crisp at `1 px`.

5. **Non-destructive history & compatibility.**
   - Adjusting pen or ruler size never mutates `UndoRedoHistory` or clears the redo stack.
   - `GlobalHotkeyListener` stays strictly restricted to `F1`–`F8`.
   - When [ADR 1](0001-canvas-presets-and-slots.md) is implemented, include optional `"line_width"` (default `3`) when serializing/deserializing `freehand`, `straight_line`, and `ruler` strokes.

## Rationale

- **Per-stroke `line_width` vs. global live pen width (rejected).** Users expect a size slider on a pen or ruler to behave like a brush size (affecting new strokes only), unlike crosshair opacity ([ADR 12](0012-crosshair-opacity-slider-menu.md)) which dims existing alignment guides uniformly. Storing `line_width` on each stroke also preserves exact undo/redo fidelity and matches `FullscreenCrosshairStroke.line_width`.
- **Reusing `ToolContextPopup` vs. adding new toolbar buttons or popups (rejected).** Draw and Ruler already have left-anchored right-click flyouts (`Hide Pen (F6)` / `Hide Rulers (F7)`). Placing the size slider directly above the hide checkbox mirrors Crosshair's existing opacity + hide flyout with zero toolbar height growth.
- **Shared `StrokeSizeController` vs. duplicating resize/wheel logic (rejected).** Putting validation, wheel accumulation, rim-anchored `Alt + Right-Click` drag math, and preview rendering in one small controller avoids duplicating logic between inline `ToolType.DRAW` and `RulerTool`.
- **Diameter-based size (`1–100 px`) vs. literal radius:** Lines and brushes are universally specified by stroke width (`QPen.setWidth`), and `FullscreenCrosshairStroke` already uses `line_width`; the preview ring uses radius `line_width / 2.0` so its visual diameter matches the exact painted stroke width 1:1.

## Status

Implemented

## Consequences

- **Positive:**
  - Consistent sizing UX across **Draw**, **Ruler**, and **Section Eraser** (slider + `Scroll` + `Alt + Right-Click` drag with `Esc` cancel).
  - Zero extra toolbar buttons, zero new global hotkeys, zero new dependencies, and 100% backwards-compatible `line_width = 3` defaults across models, tests, and future ADR 1 presets.
  - Wide strokes remain cleanly erasable along their full visible thickness by both whole-stroke and section erasers, with artifact-free dirty rects.
- **Negative / Trade-offs:**
  - Slightly taller right-click flyout menus for **Draw** and **Ruler** (now matching **Crosshair**'s compact slider + checkbox layout).
  - `FreehandStroke` hover ring adds a subtle passive preview repaint on pointer move when `ToolType.DRAW` is active.
- **Neutral / Follow-up:**
  - Update [ADR 1](0001-canvas-presets-and-slots.md) serialization once implemented to persist optional `"line_width"` (default `3`) on pen and ruler strokes.
  - Keep `README.md` and App Guide screenshots (`05-right-click-flyout-and-opacity.png` and `10-pen-and-ruler-sizing.png`) in sync if sizing controls or popup layouts change.
