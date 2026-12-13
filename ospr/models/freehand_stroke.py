"""Freehand drawing stroke representation for OSPR."""

from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QPoint

from ospr.models.stroke import Stroke


@dataclass(frozen=True, slots=True)
class FreehandStroke(Stroke):
    """An immutable freehand polyline stroke consisting of ordered sequential points."""

    points: tuple[QPoint, ...] = field(default_factory=tuple)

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
            if distance_to_segment <= search_radius:
                return True

        return False
