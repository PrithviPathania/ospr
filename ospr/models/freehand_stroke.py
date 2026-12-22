"""Freehand drawing stroke representation for OSPR."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from PySide6.QtCore import QPoint, QPointF, QRect
from PySide6.QtGui import QPainterPath

from ospr.models.stroke import (
    DEFAULT_STROKE_LINE_WIDTH,
    Stroke,
    extra_stroke_half_width,
)


@dataclass(frozen=True, slots=True)
class FreehandStroke(Stroke):
    """An immutable freehand polyline stroke backed by a smooth QPainterPath."""

    points: tuple[QPoint, ...] = field(default_factory=tuple)
    painter_path: QPainterPath = field(default_factory=QPainterPath, compare=False)
    line_width: int = DEFAULT_STROKE_LINE_WIDTH

    def __post_init__(self) -> None:
        """Validate ``line_width`` and build a smooth QPainterPath if not provided."""
        if self.line_width < 1:
            raise ValueError("line_width must be at least 1 pixel")
        if self.painter_path.isEmpty() and self.points:
            object.__setattr__(
                self,
                "painter_path",
                self.build_smooth_path(self.points),
            )

    @staticmethod
    def build_smooth_path(points: Sequence[QPoint]) -> QPainterPath:
        """Construct a smooth quadratic-Bezier QPainterPath from sequential points.

        Args:
            points: Ordered sequence of canvas points.

        Returns:
            A QPainterPath smoothly interpolating through the supplied points.
        """
        path: QPainterPath = QPainterPath()
        count: int = len(points)
        if count == 0:
            return path

        first_point: QPointF = QPointF(points[0])
        path.moveTo(first_point)

        if count == 1:
            path.lineTo(first_point)
            return path

        if count == 2:
            path.lineTo(QPointF(points[1]))
            return path

        for index in range(1, count):
            previous_point: QPointF = QPointF(points[index - 1])
            current_point: QPointF = QPointF(points[index])
            midpoint: QPointF = (previous_point + current_point) * 0.5
            path.quadTo(previous_point, midpoint)

        path.lineTo(QPointF(points[-1]))
        return path

    def bounding_rect(self, padding: int = 8) -> QRect:
        """Return the padded integer bounding rectangle for dirty-rect repainting.

        Args:
            padding: Margin in pixels to account for pen width and antialiasing.

        Returns:
            A QRect enclosing the rendered stroke.
        """
        if self.painter_path.isEmpty():
            return QRect()
        return (
            self.painter_path.controlPointRect()
            .toAlignedRect()
            .adjusted(-padding, -padding, padding, padding)
        )

    def hit_test(self, cursor_position: QPoint, search_radius: float) -> bool:
        """Determine whether the specified cursor position lies within the search radius of any line segment.

        Args:
            cursor_position: The screen position of the cursor being evaluated.
            search_radius: The maximum distance in pixels to consider an intersection.

        Returns:
            True if any segment of the polyline is within the search radius of the cursor,
            False otherwise.
        """
        number_of_points: int = len(self.points)
        if number_of_points < 2:
            return False

        effective_radius: float = search_radius + extra_stroke_half_width(
            self.line_width, DEFAULT_STROKE_LINE_WIDTH
        )
        for point_index in range(number_of_points - 1):
            segment_start_point: QPoint = self.points[point_index]
            segment_end_point: QPoint = self.points[point_index + 1]
            distance_to_segment: float = (
                self._calculate_distance_from_point_to_line_segment(
                    point=cursor_position,
                    segment_start_point=segment_start_point,
                    segment_end_point=segment_end_point,
                )
            )
            if distance_to_segment <= effective_radius:
                return True

        return False
