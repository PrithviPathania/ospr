"""Shared interactive stroke-width controller for Pen and Ruler tools (ADR 16)."""

from __future__ import annotations

import math
from collections.abc import Callable

from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen

from ospr.models.stroke import (
    DEFAULT_STROKE_LINE_WIDTH,
    MAX_STROKE_LINE_WIDTH,
    MIN_STROKE_LINE_WIDTH,
    STROKE_WIDTH_WHEEL_STEP,
)

_DEFAULT_WHEEL_DELTA: int = 120
_PREVIEW_PADDING: int = 10
_HALO_OFFSET: float = 1.5
_RESIZE_HUD_MIN_WIDTH: int = 58
_RESIZE_HUD_HEIGHT: int = 22
_RESIZE_HUD_OFFSET: int = 14
_RESIZE_HUD_MARGIN: int = 8


def _validate_and_clamp_width(
    width: int | float,
    min_width: int,
    max_width: int,
) -> int:
    """Validate that ``width`` is finite and strictly positive, then clamp to ``[min, max]``."""
    value: float = float(width)
    if not math.isfinite(value) or value <= 0.0:
        raise ValueError("Stroke line_width must be finite and strictly positive.")
    return max(min_width, min(max_width, round(value)))


class StrokeSizeController:
    """Manages validated line width, wheel steps, Alt+Right-Drag resize, and preview ring.

    Shared by ``ToolType.DRAW`` (inline in ``ScreenDrawingOverlayWindow``) and
    ``RulerTool`` so both tools stay consistent with ``SectionEraserTool`` (ADR 4).
    """

    def __init__(
        self,
        initial_width: int = DEFAULT_STROKE_LINE_WIDTH,
        *,
        min_width: int = MIN_STROKE_LINE_WIDTH,
        max_width: int = MAX_STROKE_LINE_WIDTH,
        accent_color: QColor | None = None,
        on_width_changed: Callable[[int], None] | None = None,
    ) -> None:
        """Initialize the stroke-size controller."""
        if min_width < 1 or max_width < min_width:
            raise ValueError("Invalid stroke width bounds.")
        self._min_width: int = min_width
        self._max_width: int = max_width
        self._line_width: int = _validate_and_clamp_width(
            initial_width, min_width, max_width
        )
        self._on_width_changed: Callable[[int], None] | None = on_width_changed
        self._pending_wheel_delta: int = 0

        self._cursor_position: QPoint | None = None
        self._is_resizing: bool = False
        self._resize_center: QPoint | None = None
        self._resize_cursor_position: QPoint | None = None
        self._resize_start_width: int = self._line_width

        accent: QColor = (
            QColor(accent_color)
            if accent_color is not None
            else QColor(239, 68, 68, 235)
        )
        tint: QColor = QColor(accent.red(), accent.green(), accent.blue(), 28)

        self._pen_ring: QPen = QPen(accent, 1.5, Qt.PenStyle.SolidLine)
        self._pen_halo: QPen = QPen(
            QColor(255, 255, 255, 185),
            1.0,
            Qt.PenStyle.DashLine,
        )
        self._brush_tint: QColor = tint
        self._pen_guide: QPen = QPen(
            QColor(255, 255, 255, 145),
            1.0,
            Qt.PenStyle.DotLine,
        )
        self._hud_bg_color: QColor = QColor(17, 24, 39, 225)
        self._hud_border_color: QColor = QColor(
            accent.red(), accent.green(), accent.blue(), 210
        )
        self._hud_text_color: QColor = QColor(255, 255, 255, 255)
        self._hud_font: QFont = QFont("Segoe UI", 9, QFont.Weight.Bold)

    @property
    def line_width(self) -> int:
        """Return the active stroke width (diameter) in logical pixels."""
        return self._line_width

    @property
    def min_width(self) -> int:
        """Return the minimum allowed stroke width in logical pixels."""
        return self._min_width

    @property
    def max_width(self) -> int:
        """Return the maximum allowed stroke width in logical pixels."""
        return self._max_width

    @property
    def pending_wheel_delta(self) -> int:
        """Return the accumulated unconsumed vertical wheel angle delta."""
        return self._pending_wheel_delta

    @property
    def is_resizing(self) -> bool:
        """Return True while an Alt+Right-Click size resize drag is active."""
        return self._is_resizing

    @property
    def cursor_position(self) -> QPoint | None:
        """Return the tracked cursor position, or None when hidden."""
        return (
            QPoint(self._cursor_position) if self._cursor_position is not None else None
        )

    @property
    def preview_center(self) -> QPoint | None:
        """Return the center coordinate where the preview ring is drawn."""
        if self._is_resizing and self._resize_center is not None:
            return QPoint(self._resize_center)
        return self.cursor_position

    def set_cursor_position(self, position: QPoint | None) -> None:
        """Update the passive hover cursor coordinate."""
        self._cursor_position = QPoint(position) if position is not None else None

    def clear_preview(self) -> None:
        """Hide the passive hover preview ring."""
        self._cursor_position = None
        if not self._is_resizing:
            self._resize_center = None
            self._resize_cursor_position = None

    def set_line_width(self, width: int | float) -> bool:
        """Validate, clamp, and update ``line_width``.

        Raises:
            ValueError: If ``width`` is non-finite or not strictly positive.

        Returns:
            True if the effective clamped width changed, False otherwise.
        """
        clamped: int = _validate_and_clamp_width(
            width, self._min_width, self._max_width
        )
        if clamped == self._line_width:
            return False
        self._line_width = clamped
        if self._on_width_changed is not None:
            self._on_width_changed(clamped)
        return True

    def apply_wheel_delta(
        self,
        delta_y: int,
        step_delta: int = _DEFAULT_WHEEL_DELTA,
        width_step: int = STROKE_WIDTH_WHEEL_STEP,
    ) -> bool:
        """Accumulate wheel delta and adjust ``line_width`` in discrete integer steps.

        Clears leftover delta when clamped at ``min_width`` or ``max_width`` so
        reversing scroll direction responds immediately.
        """
        if delta_y == 0 or step_delta <= 0 or width_step <= 0:
            return False

        self._pending_wheel_delta += delta_y
        previous_width: int = self._line_width

        while self._pending_wheel_delta >= step_delta:
            if self._line_width < self._max_width:
                self.set_line_width(self._line_width + width_step)
                self._pending_wheel_delta -= step_delta
            else:
                self._pending_wheel_delta = 0
                break

        while self._pending_wheel_delta <= -step_delta:
            if self._line_width > self._min_width:
                self.set_line_width(self._line_width - width_step)
                self._pending_wheel_delta += step_delta
            else:
                self._pending_wheel_delta = 0
                break

        return self._line_width != previous_width

    def begin_resize(self, position: QPoint) -> None:
        """Start an Alt+Right-Click resize drag with the cursor on the ring's right rim."""
        point: QPoint = QPoint(position)
        self._is_resizing = True
        self._resize_start_width = self._line_width
        start_radius: int = round(self._line_width / 2.0)
        self._resize_center = QPoint(point.x() - start_radius, point.y())
        self._resize_cursor_position = point
        self._cursor_position = point

    def update_resize(self, position: QPoint) -> bool:
        """Resize stroke diameter live from the pointer's distance to ``resize_center``."""
        if not self._is_resizing or self._resize_center is None:
            return False

        point: QPoint = QPoint(position)
        self._resize_cursor_position = point
        self._cursor_position = point

        dx: float = float(point.x() - self._resize_center.x())
        dy: float = float(point.y() - self._resize_center.y())
        # Clamp drags crossing left of the ring center to min_width so dragging
        # straight inward past the center never bounces larger again.
        new_width: int = (
            self._min_width
            if dx <= 0.0
            else max(self._min_width, round(math.hypot(dx, dy) * 2.0))
        )
        return self.set_line_width(new_width)

    def end_resize(self, position: QPoint) -> None:
        """Finalize an Alt+Right-Click resize drag, keeping the updated width."""
        point: QPoint = QPoint(position)
        if not self._is_resizing:
            return
        self.update_resize(point)
        self._is_resizing = False
        self._resize_center = None
        self._resize_cursor_position = None
        self._cursor_position = point

    def cancel_resize(self) -> bool:
        """Cancel an active resize drag and restore the pre-drag ``line_width``."""
        if not self._is_resizing:
            return False
        restore_width: int = self._resize_start_width
        restore_cursor: QPoint | None = (
            QPoint(self._resize_cursor_position)
            if self._resize_cursor_position is not None
            else self._cursor_position
        )
        self._is_resizing = False
        self._resize_center = None
        self._resize_cursor_position = None
        self._cursor_position = restore_cursor
        return self.set_line_width(restore_width)

    def _hud_rect(self, center: QPoint, canvas_bounds: QRect | None) -> QRect:
        """Return a clamped pill QRect displaying ``{line_width} px`` during resize."""
        label: str = f"{self._line_width} px"
        radius: float = self._line_width / 2.0
        hud_width: int = max(_RESIZE_HUD_MIN_WIDTH, len(label) * 8 + 18)
        hud_x: int = center.x() + math.ceil(radius) + _RESIZE_HUD_OFFSET
        hud_y: int = center.y() - (_RESIZE_HUD_HEIGHT // 2)

        if canvas_bounds is not None and not canvas_bounds.isEmpty():
            right_edge: int = canvas_bounds.left() + canvas_bounds.width()
            bottom_edge: int = canvas_bounds.top() + canvas_bounds.height()
            if hud_x + hud_width > right_edge - _RESIZE_HUD_MARGIN:
                hud_x = center.x() - math.ceil(radius) - _RESIZE_HUD_OFFSET - hud_width
            hud_x = max(
                canvas_bounds.left() + _RESIZE_HUD_MARGIN,
                min(hud_x, right_edge - _RESIZE_HUD_MARGIN - hud_width),
            )
            hud_y = max(
                canvas_bounds.top() + _RESIZE_HUD_MARGIN,
                min(hud_y, bottom_edge - _RESIZE_HUD_MARGIN - _RESIZE_HUD_HEIGHT),
            )
        return QRect(hud_x, hud_y, hud_width, _RESIZE_HUD_HEIGHT)

    def preview_dirty_rect(
        self,
        point: QPoint | None,
        *,
        canvas_bounds: QRect | None = None,
    ) -> QRect:
        """Return the dirty rectangle enclosing the preview ring and resize badge."""
        if point is None:
            return QRect()
        visual_radius: float = max(1.0, self._line_width / 2.0)
        extent: int = math.ceil(visual_radius + _HALO_OFFSET) + _PREVIEW_PADDING
        rect: QRect = QRect(
            point.x() - extent,
            point.y() - extent,
            extent * 2,
            extent * 2,
        )
        if self._is_resizing:
            hud_rect: QRect = self._hud_rect(point, canvas_bounds).adjusted(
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

    def render_preview(
        self,
        painter: QPainter,
        *,
        show_hover_ring: bool,
        canvas_bounds: QRect | None = None,
    ) -> None:
        """Render the circular thickness preview ring (and badge pill when resizing)."""
        center: QPoint | None = self.preview_center
        if center is None or (not self._is_resizing and not show_hover_ring):
            return

        painter.save()
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            center_f: QPointF = QPointF(center)
            visual_radius: float = max(1.0, self._line_width / 2.0)

            if self._is_resizing or self._line_width >= 4:
                painter.setPen(self._pen_halo)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                halo_radius: float = visual_radius + _HALO_OFFSET
                painter.drawEllipse(center_f, halo_radius, halo_radius)

            painter.setPen(self._pen_ring)
            painter.setBrush(self._brush_tint)
            painter.drawEllipse(center_f, visual_radius, visual_radius)

            if self._is_resizing:
                if self._resize_cursor_position is not None:
                    painter.setPen(self._pen_guide)
                    painter.drawLine(center, self._resize_cursor_position)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(255, 255, 255, 220))
                painter.drawEllipse(center_f, 1.5, 1.5)

                bounds: QRect | None = (
                    canvas_bounds
                    if canvas_bounds is not None and not canvas_bounds.isEmpty()
                    else painter.window()
                )
                hud_rect: QRect = self._hud_rect(center, bounds)
                painter.setPen(QPen(self._hud_border_color, 1))
                painter.setBrush(self._hud_bg_color)
                painter.drawRoundedRect(hud_rect, 5, 5)
                painter.setFont(self._hud_font)
                painter.setPen(self._hud_text_color)
                painter.drawText(
                    hud_rect,
                    Qt.AlignmentFlag.AlignCenter,
                    f"{self._line_width} px",
                )
        finally:
            painter.restore()
