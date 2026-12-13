"""Axis-aligned horizontal ruler stroke representation for OSPR."""

from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QPoint

from ospr.models.stroke import Stroke


@dataclass(frozen=True, slots=True)
class AxisAlignedRulerStroke(Stroke):
    """An immutable horizontal ruler stroke displaying pixel distance between two endpoints."""

    start_point: QPoint = field(default_factory=QPoint)
    end_point: QPoint = field(default_factory=QPoint)

    @property
    def pixel_distance(self) -> int:
        """Calculate the absolute horizontal pixel distance of the ruler segment.

        Returns:
            The distance in pixels along the horizontal axis.
        """
        return abs(self.end_point.x() - self.start_point.x())

    def hit_test(self, cursor_position: QPoint, search_radius: float) -> bool:
        """Determine whether the specified cursor position lies within the search radius of the ruler segment.

        Args:
            cursor_position: The screen position of the cursor being evaluated.
            search_radius: The maximum distance in pixels to consider an intersection.

        Returns:
            True if the ruler segment is within the search radius of the cursor, False otherwise.
        """
        distance_to_segment: float = (
            self._calculate_distance_from_point_to_line_segment(
                point=cursor_position,
                segment_start_point=self.start_point,
                segment_end_point=self.end_point,
            )
        )
        return distance_to_segment <= search_radius
