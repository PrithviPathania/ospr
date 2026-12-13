"""Straight line stroke representation for OSPR."""

from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QPoint

from ospr.models.stroke import Stroke


@dataclass(frozen=True, slots=True)
class StraightLineStroke(Stroke):
    """An immutable straight line stroke connecting a start point to an end point."""

    start_point: QPoint = field(default_factory=QPoint)
    end_point: QPoint = field(default_factory=QPoint)

    def hit_test(self, cursor_position: QPoint, search_radius: float) -> bool:
        """Determine whether the specified cursor position lies within the search radius of the straight line.

        Args:
            cursor_position: The screen position of the cursor being evaluated.
            search_radius: The maximum distance in pixels to consider an intersection.

        Returns:
            True if the line segment is within the search radius of the cursor, False otherwise.
        """
        distance_to_segment: float = (
            self._calculate_distance_from_point_to_line_segment(
                point=cursor_position,
                segment_start_point=self.start_point,
                segment_end_point=self.end_point,
            )
        )
        return distance_to_segment <= search_radius
