"""Interactive vector-splitting partial-stroke (section) eraser tool (ADR 4)."""

from __future__ import annotations

import math
from collections.abc import Callable

from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen

from ospr.history.commands import ReplaceStrokesCommand
from ospr.history.undo_redo_history import UndoRedoHistory
from ospr.models.stroke import Stroke
from ospr.models.stroke_geometry import StrokeSplitResult, subtract_capsule_from_stroke
from ospr.tools.drawing_tool import DrawingTool
from ospr.tools.fullscreen_crosshair_tool import (
    DEFAULT_WHEEL_DELTA_PER_STEP,
    FullscreenCrosshairTool,
)

DEFAULT_SECTION_ERASER_RADIUS: float = 12.0
MIN_SECTION_ERASER_RADIUS: float = 2.0
MAX_SECTION_ERASER_RADIUS: float = 200.0
SECTION_ERASER_WHEEL_STEP: float = 2.0

_PREVIEW_PADDING: int = 10
_HALO_OFFSET: float = 1.5
_DIRTY_RECT_PADDING: int = 12
_RESIZE_HUD_MIN_WIDTH: int = 58
_RESIZE_HUD_HEIGHT: int = 22
_RESIZE_HUD_OFFSET: int = 14
_RESIZE_HUD_MARGIN: int = 8


def _validate_and_clamp_radius(radius: float) -> float:
    """Validate that ``radius`` is finite and strictly positive, then clamp to valid bounds."""
    value: float = float(radius)
    if not math.isfinite(value) or value <= 0.0:
        raise ValueError("Section eraser radius must be finite and strictly positive.")
    return max(MIN_SECTION_ERASER_RADIUS, min(MAX_SECTION_ERASER_RADIUS, value))


class SectionEraserTool(DrawingTool):
    """Erases only stroke segments intersecting a configurable swept capsule (ADR 4).

    Commits each click/drag gesture as a single undoable ``ReplaceStrokesCommand`` so
    chained mid-drag re-splits undo cleanly in one step. Supports live radius adjustment
    via ``set_radius()``, mouse wheel delta accumulation, and ``Alt + Right-Drag``.
    """

    def __init__(
        self,
        history: UndoRedoHistory,
        radius: float = DEFAULT_SECTION_ERASER_RADIUS,
        on_dirty_rect: Callable[[QRect], None] | None = None,
        on_command_committed: Callable[[ReplaceStrokesCommand], None] | None = None,
        on_redo_cleared: Callable[[], None] | None = None,
        on_radius_changed: Callable[[float], None] | None = None,
        is_stroke_visible: Callable[[Stroke], bool] | None = None,
        canvas_bounds: QRect | None = None,
    ) -> None:
        """Initialize the section eraser tool."""
        self._history: UndoRedoHistory = history
        self._radius: float = _validate_and_clamp_radius(radius)
        self._on_dirty_rect: Callable[[QRect], None] | None = on_dirty_rect
        self._on_command_committed: Callable[[ReplaceStrokesCommand], None] | None = (
            on_command_committed
        )
        self._on_redo_cleared: Callable[[], None] | None = on_redo_cleared
        self._on_radius_changed: Callable[[float], None] | None = on_radius_changed
        self._is_stroke_visible: Callable[[Stroke], bool] = (
            is_stroke_visible
            if is_stroke_visible is not None
            else (lambda _stroke: True)
        )
        self._canvas_bounds: QRect | None = (
            QRect(canvas_bounds)
            if canvas_bounds is not None and not canvas_bounds.isEmpty()
            else None
        )

        self._is_erasing: bool = False
        self._cursor_position: QPoint | None = None
        self._last_erase_position: QPoint | None = None
        self._gesture_before_strokes: tuple[Stroke, ...] | None = None
        self._gesture_mutated: bool = False
        self._pending_wheel_delta: int = 0

        # Alt + Right-Click live radius resize state
        self._is_resizing_radius: bool = False
        self._resize_center: QPoint | None = None
        self._resize_cursor_position: QPoint | None = None
        self._resize_start_radius: float = self._radius

        # Visually distinct dual ring (solid amber + dashed white halo) vs EraserTool's red dashed ring
        self._pen_primary_ring: QPen = QPen(
            QColor(245, 158, 11, 235),
            1.75,
            Qt.PenStyle.SolidLine,
        )
        self._pen_outer_halo: QPen = QPen(
            QColor(255, 255, 255, 190),
            1.0,
            Qt.PenStyle.DashLine,
        )
        self._brush_tint: QColor = QColor(245, 158, 11, 26)
        self._pen_resize_guide: QPen = QPen(
            QColor(255, 255, 255, 145),
            1.0,
            Qt.PenStyle.DotLine,
        )
        self._hud_bg_color: QColor = QColor(17, 24, 39, 225)
        self._hud_border_color: QColor = QColor(245, 158, 11, 200)
        self._hud_text_color: QColor = QColor(255, 255, 255, 255)
        self._hud_font: QFont = QFont("Segoe UI", 9, QFont.Weight.Bold)

    @property
    def radius(self) -> float:
        """Return the section eraser radius in logical pixels."""
        return self._radius

    @property
    def is_erasing(self) -> bool:
        """Return True while a section-erase click/drag gesture is active."""
        return self._is_erasing

    @property
    def is_resizing_radius(self) -> bool:
        """Return True while an Alt+Right-Click radius resize drag is active."""
        return self._is_resizing_radius

    @property
    def cursor_position(self) -> QPoint | None:
        """Return the tracked cursor position, or None when the preview is hidden."""
        return (
            QPoint(self._cursor_position) if self._cursor_position is not None else None
        )

    @property
    def preview_center(self) -> QPoint | None:
        """Return the center point where the circular preview ring is drawn."""
        if self._is_resizing_radius and self._resize_center is not None:
            return QPoint(self._resize_center)
        return self.cursor_position

    @property
    def canvas_bounds(self) -> QRect | None:
        """Return the fallback canvas bounds used when materializing unbounded crosshairs."""
        return QRect(self._canvas_bounds) if self._canvas_bounds is not None else None

    @property
    def pending_wheel_delta(self) -> int:
        """Return the accumulated unconsumed vertical wheel angle delta."""
        return self._pending_wheel_delta

    def set_canvas_bounds(self, bounds: QRect) -> None:
        """Update fallback bounds used to materialize crosshairs with ``screen_bounds=None``."""
        if not bounds.isEmpty():
            self._canvas_bounds = QRect(bounds)

    def set_radius(self, radius: float) -> bool:
        """Validate, clamp, and update the section eraser radius.

        Raises:
            ValueError: If ``radius`` is non-finite or not strictly positive.

        Returns:
            True if the effective clamped radius changed, False otherwise.
        """
        clamped: float = _validate_and_clamp_radius(radius)
        if clamped == self._radius:
            return False
        self._radius = clamped
        if self._on_radius_changed is not None:
            self._on_radius_changed(clamped)
        return True

    def adjust_radius(self, delta: float) -> bool:
        """Adjust radius by ``delta`` logical pixels, clamped to valid bounds."""
        target: float = max(
            MIN_SECTION_ERASER_RADIUS,
            min(MAX_SECTION_ERASER_RADIUS, self._radius + float(delta)),
        )
        return self.set_radius(target)

    def apply_wheel_delta(
        self,
        delta_y: int,
        step_delta: int = DEFAULT_WHEEL_DELTA_PER_STEP,
        radius_step: float = SECTION_ERASER_WHEEL_STEP,
    ) -> bool:
        """Accumulate wheel delta and adjust section eraser radius in clean steps.

        Clears leftover delta when clamped at the minimum or maximum bound so
        reversing scroll direction takes effect immediately.
        """
        if delta_y == 0 or step_delta <= 0 or radius_step <= 0.0:
            return False

        self._pending_wheel_delta += delta_y
        previous_radius: float = self._radius

        while self._pending_wheel_delta >= step_delta:
            if self._radius < MAX_SECTION_ERASER_RADIUS:
                self.adjust_radius(radius_step)
                self._pending_wheel_delta -= step_delta
            else:
                self._pending_wheel_delta = 0
                break

        while self._pending_wheel_delta <= -step_delta:
            if self._radius > MIN_SECTION_ERASER_RADIUS:
                self.adjust_radius(-radius_step)
                self._pending_wheel_delta += step_delta
            else:
                self._pending_wheel_delta = 0
                break

        return self._radius != previous_radius

    def begin_radius_resize(self, position: QPoint) -> None:
        """Start an Alt+Right-Click radius resize drag anchored at ``position``.

        Places the ring center ``radius`` px to the left so the pointer sits on the
        right rim of the circle: dragging outward enlarges the radius and dragging
        inward shrinks it smoothly without erasing any strokes.
        """
        if self._is_erasing:
            self._is_erasing = False
            self._last_erase_position = None
            self._commit_active_gesture()

        point: QPoint = QPoint(position)
        self._is_resizing_radius = True
        self._resize_start_radius = self._radius
        self._resize_center = QPoint(point.x() - round(self._radius), point.y())
        self._resize_cursor_position = point
        self._cursor_position = point

    def update_radius_resize(self, position: QPoint) -> bool:
        """Update radius live from the pointer's position relative to the resize center."""
        if not self._is_resizing_radius or self._resize_center is None:
            return False

        point: QPoint = QPoint(position)
        self._resize_cursor_position = point
        self._cursor_position = point

        dx: float = float(point.x() - self._resize_center.x())
        dy: float = float(point.y() - self._resize_center.y())
        # Clamp drags crossing left of the ring center to minimum radius so the ring
        # never bounces back larger when dragging straight inward past the center.
        new_radius: float = (
            MIN_SECTION_ERASER_RADIUS if dx <= 0.0 else math.hypot(dx, dy)
        )
        return self.set_radius(new_radius)

    def end_radius_resize(self, position: QPoint) -> None:
        """Finalize an Alt+Right-Click resize drag, keeping the updated radius."""
        point: QPoint = QPoint(position)
        if not self._is_resizing_radius:
            return
        self.update_radius_resize(point)
        self._is_resizing_radius = False
        self._resize_center = None
        self._resize_cursor_position = None
        self._cursor_position = point

    def clear_preview(self) -> None:
        """Hide the circular preview ring (without affecting any resize rollback)."""
        self._cursor_position = None
        if not self._is_resizing_radius:
            self._resize_center = None
            self._resize_cursor_position = None

    def _resize_hud_rect(self, center: QPoint) -> QRect:
        """Return the clamped pill QRect displaying live radius during resize drag."""
        label: str = f"{round(self._radius)} px"
        hud_width: int = max(_RESIZE_HUD_MIN_WIDTH, len(label) * 8 + 18)
        hud_x: int = center.x() + math.ceil(self._radius) + _RESIZE_HUD_OFFSET
        hud_y: int = center.y() - (_RESIZE_HUD_HEIGHT // 2)

        if self._canvas_bounds is not None and not self._canvas_bounds.isEmpty():
            bounds: QRect = self._canvas_bounds
            if hud_x + hud_width > bounds.left() + bounds.width() - _RESIZE_HUD_MARGIN:
                hud_x = (
                    center.x()
                    - math.ceil(self._radius)
                    - _RESIZE_HUD_OFFSET
                    - hud_width
                )
            hud_x = max(
                bounds.left() + _RESIZE_HUD_MARGIN,
                min(
                    hud_x,
                    bounds.left() + bounds.width() - _RESIZE_HUD_MARGIN - hud_width,
                ),
            )
            hud_y = max(
                bounds.top() + _RESIZE_HUD_MARGIN,
                min(
                    hud_y,
                    bounds.top()
                    + bounds.height()
                    - _RESIZE_HUD_MARGIN
                    - _RESIZE_HUD_HEIGHT,
                ),
            )
        return QRect(hud_x, hud_y, hud_width, _RESIZE_HUD_HEIGHT)

    def preview_dirty_rect_for_point(self, point: QPoint | None) -> QRect:
        """Return the dirty rectangle enclosing the preview ring (and resize badge if active)."""
        if point is None:
            return QRect()
        extent: int = math.ceil(self._radius + _HALO_OFFSET) + _PREVIEW_PADDING
        rect: QRect = QRect(
            point.x() - extent,
            point.y() - extent,
            extent * 2,
            extent * 2,
        )
        if self._is_resizing_radius:
            hud_rect: QRect = self._resize_hud_rect(point).adjusted(
                -_PREVIEW_PADDING,
                -_PREVIEW_PADDING,
                _PREVIEW_PADDING,
                _PREVIEW_PADDING,
            )
            rect = rect.united(hud_rect)
            if self._resize_cursor_position is not None:
                cursor_rect: QRect = (
                    QRect(point, self._resize_cursor_position)
                    .normalized()
                    .adjusted(
                        -_PREVIEW_PADDING,
                        -_PREVIEW_PADDING,
                        _PREVIEW_PADDING,
                        _PREVIEW_PADDING,
                    )
                )
                rect = rect.united(cursor_rect)
        return rect

    def _erase_along_capsule(self, cap_start: QPoint, cap_end: QPoint) -> None:
        """Split all visible active strokes intersecting the swept capsule."""
        current_strokes: tuple[Stroke, ...] = self._history.strokes
        updated_strokes: list[Stroke] = []
        dirty_rect: QRect = QRect()
        any_modified: bool = False

        for stroke in current_strokes:
            if not self._is_stroke_visible(stroke):
                updated_strokes.append(stroke)
                continue

            result: StrokeSplitResult = subtract_capsule_from_stroke(
                stroke,
                cap_start,
                cap_end,
                self._radius,
                canvas_bounds=self._canvas_bounds,
            )
            if not result.modified:
                updated_strokes.append(stroke)
                continue

            any_modified = True
            updated_strokes.extend(result.fragments)
            if not result.dirty_rect.isEmpty():
                dirty_rect = (
                    result.dirty_rect
                    if dirty_rect.isEmpty()
                    else dirty_rect.united(result.dirty_rect)
                )

            if result.materialized_crosshair is not None:
                crosshair = result.materialized_crosshair
                canvas_w: int = (
                    self._canvas_bounds.width()
                    if self._canvas_bounds is not None
                    else 0
                )
                canvas_h: int = (
                    self._canvas_bounds.height()
                    if self._canvas_bounds is not None
                    else 0
                )
                strip_pad: int = FullscreenCrosshairTool.strip_padding_for_width(
                    crosshair.line_width, _DIRTY_RECT_PADDING
                )
                for strip in FullscreenCrosshairTool.dirty_rects_for_point(
                    crosshair.center_point,
                    canvas_w,
                    canvas_h,
                    strip_pad,
                    screen_bounds=crosshair.screen_bounds,
                ):
                    if not strip.isEmpty():
                        dirty_rect = (
                            strip if dirty_rect.isEmpty() else dirty_rect.united(strip)
                        )

        if not any_modified:
            return

        if not self._gesture_mutated:
            self._gesture_before_strokes = current_strokes
            self._gesture_mutated = True
            if self._history.clear_redo_stack() and self._on_redo_cleared is not None:
                self._on_redo_cleared()

        self._history.replace_strokes_live(updated_strokes)
        if self._on_dirty_rect is not None and not dirty_rect.isEmpty():
            self._on_dirty_rect(dirty_rect)

    def _commit_active_gesture(self) -> ReplaceStrokesCommand | None:
        """Commit accumulated drag splits as a single ``ReplaceStrokesCommand``."""
        if not self._gesture_mutated or self._gesture_before_strokes is None:
            self._gesture_before_strokes = None
            self._gesture_mutated = False
            return None

        before: tuple[Stroke, ...] = self._gesture_before_strokes
        after: tuple[Stroke, ...] = self._history.strokes
        self._gesture_before_strokes = None
        self._gesture_mutated = False

        command: ReplaceStrokesCommand | None = self._history.replace_strokes(
            before, after
        )
        if command is not None and self._on_command_committed is not None:
            self._on_command_committed(command)
        return command

    def handle_mouse_press(self, position: QPoint) -> None:
        """Begin a section-erase gesture and split strokes inside radius at ``position``."""
        if self._is_resizing_radius:
            return
        point: QPoint = QPoint(position)
        self._is_erasing = True
        self._cursor_position = point
        self._last_erase_position = point
        self._gesture_before_strokes = None
        self._gesture_mutated = False
        self._erase_along_capsule(point, point)

    def handle_mouse_move(self, position: QPoint) -> None:
        """Track cursor and sweep capsule splits across strokes during an active drag."""
        if self._is_resizing_radius:
            self.update_radius_resize(position)
            return
        point: QPoint = QPoint(position)
        self._cursor_position = point
        if not self._is_erasing:
            return

        previous_point: QPoint = (
            self._last_erase_position
            if self._last_erase_position is not None
            else point
        )
        self._erase_along_capsule(previous_point, point)
        self._last_erase_position = point

    def handle_mouse_release(self, position: QPoint) -> None:
        """Finish the section-erase gesture and commit one ``ReplaceStrokesCommand``."""
        point: QPoint = QPoint(position)
        self._cursor_position = point
        if not self._is_erasing:
            return

        if self._last_erase_position is not None and self._last_erase_position != point:
            self._erase_along_capsule(self._last_erase_position, point)

        self._is_erasing = False
        self._last_erase_position = None
        self._commit_active_gesture()

    def cancel(self) -> None:
        """Cancel an active resize (reverting radius) or end an active erase (preserving undo)."""
        if self._is_resizing_radius:
            restore_radius: float = self._resize_start_radius
            restore_cursor: QPoint | None = (
                QPoint(self._resize_cursor_position)
                if self._resize_cursor_position is not None
                else self._cursor_position
            )
            self._is_resizing_radius = False
            self._resize_center = None
            self._resize_cursor_position = None
            self._cursor_position = restore_cursor
            self.set_radius(restore_radius)

        if self._is_erasing:
            self._is_erasing = False
            self._last_erase_position = None
            self._commit_active_gesture()

    def render_active_preview(self, painter: QPainter) -> None:
        """Render the dual-ring section eraser preview (amber solid + white dashed halo)."""
        center: QPoint | None = self.preview_center
        if center is None:
            return

        painter.save()
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            center_f: QPointF = QPointF(center)

            painter.setPen(self._pen_outer_halo)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            halo_radius: float = self._radius + _HALO_OFFSET
            painter.drawEllipse(center_f, halo_radius, halo_radius)

            painter.setPen(self._pen_primary_ring)
            painter.setBrush(self._brush_tint)
            painter.drawEllipse(center_f, self._radius, self._radius)

            if self._is_resizing_radius:
                if self._resize_cursor_position is not None:
                    painter.setPen(self._pen_resize_guide)
                    painter.drawLine(center, self._resize_cursor_position)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(255, 255, 255, 220))
                painter.drawEllipse(center_f, 2.0, 2.0)

                hud_rect: QRect = self._resize_hud_rect(center)
                painter.setPen(QPen(self._hud_border_color, 1))
                painter.setBrush(self._hud_bg_color)
                painter.drawRoundedRect(hud_rect, 5, 5)
                painter.setFont(self._hud_font)
                painter.setPen(self._hud_text_color)
                painter.drawText(
                    hud_rect,
                    Qt.AlignmentFlag.AlignCenter,
                    f"{round(self._radius)} px",
                )
        finally:
            painter.restore()
