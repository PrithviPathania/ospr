"""Axis-aligned horizontal or vertical ruler stroke representation for OSPR."""

from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QPoint

from ospr.models.stroke import (
    DEFAULT_STROKE_LINE_WIDTH,
    Stroke,
    extra_stroke_half_width,
)


@dataclass(frozen=True, slots=True)
class AxisAlignedRulerStroke(Stroke):
    """An immutable axis-aligned ruler stroke (horizontal or vertical) between two endpoints."""

    start_point: QPoint = field(default_factory=QPoint)
    end_point: QPoint = field(default_factory=QPoint)
    is_vertical: bool = False
    line_width: int = DEFAULT_STROKE_LINE_WIDTH

    def __post_init__(self) -> None:
        if self.line_width < 1:
            raise ValueError("line_width must be at least 1 pixel")
        object.__setattr__(self, "start_point", QPoint(self.start_point))
        object.__setattr__(self, "end_point", QPoint(self.end_point))

    @property
    def pixel_distance(self) -> int:
        """Calculate the absolute logical pixel length of the axis-aligned ruler segment.

        Returns:
            The distance in logical pixels along the active axis (horizontal or vertical).
        """
        delta_x: int = abs(self.end_point.x() - self.start_point.x())
        delta_y: int = abs(self.end_point.y() - self.start_point.y())
        return max(delta_x, delta_y)

    def hit_test(self, cursor_position: QPoint, search_radius: float) -> bool:
        """Determine whether the specified cursor position lies within the search radius of the ruler segment.

        Args:
            cursor_position: The screen position of the cursor being evaluated.
            search_radius: The maximum distance in pixels to consider an intersection.

        Returns:
            True if the ruler segment is within the effective radius of the cursor, False otherwise.
        """
        effective_radius: float = search_radius + extra_stroke_half_width(
            self.line_width, DEFAULT_STROKE_LINE_WIDTH
        )
        distance_to_segment: float = (
            self._calculate_distance_from_point_to_line_segment(
                point=cursor_position,
                segment_start_point=self.start_point,
                segment_end_point=self.end_point,
            )
        )
        return distance_to_segment <= effective_radius
