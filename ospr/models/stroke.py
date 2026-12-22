"""Base class definition for all drawable strokes in OSPR."""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass

from PySide6.QtCore import QPoint

DEFAULT_STROKE_LINE_WIDTH: int = 3
MIN_STROKE_LINE_WIDTH: int = 1
MAX_STROKE_LINE_WIDTH: int = 100
STROKE_WIDTH_WHEEL_STEP: int = 1


def extra_stroke_half_width(
    line_width: int,
    default_line_width: int = DEFAULT_STROKE_LINE_WIDTH,
) -> float:
    """Return hit-test radius expansion above ``default_line_width`` in logical px."""
    return max(0.0, (line_width - default_line_width) / 2.0)


@dataclass(frozen=True, slots=True)
class Stroke(ABC):
    """Abstract base class representing an immutable drawable stroke on the screen overlay."""

    @abstractmethod
    def hit_test(self, cursor_position: QPoint, search_radius: float) -> bool:
        """Determine whether the specified cursor position lies within the search radius of the stroke.

        Args:
            cursor_position: The screen position of the cursor being evaluated.
            search_radius: The maximum distance in pixels to consider an intersection.

        Returns:
            True if the stroke intersects the circle defined by the cursor position and radius,
            False otherwise.
        """

    @staticmethod
    def _calculate_distance_from_point_to_line_segment(
        point: QPoint,
        segment_start_point: QPoint,
        segment_end_point: QPoint,
    ) -> float:
        """Calculate the shortest perpendicular distance between a point and a line segment.

        Args:
            point: The point to measure distance from.
            segment_start_point: The starting point of the line segment.
            segment_end_point: The ending point of the line segment.

        Returns:
            The distance in pixels from the point to the closest position on the line segment.
        """
        segment_delta_x: float = float(segment_end_point.x() - segment_start_point.x())
        segment_delta_y: float = float(segment_end_point.y() - segment_start_point.y())
        segment_squared_length: float = (
            segment_delta_x * segment_delta_x + segment_delta_y * segment_delta_y
        )

        if segment_squared_length == 0.0:
            return math.hypot(
                float(point.x() - segment_start_point.x()),
                float(point.y() - segment_start_point.y()),
            )

        projection_factor: float = max(
            0.0,
            min(
                1.0,
                (
                    float(point.x() - segment_start_point.x()) * segment_delta_x
                    + float(point.y() - segment_start_point.y()) * segment_delta_y
                )
                / segment_squared_length,
            ),
        )

        projected_point_x: float = (
            float(segment_start_point.x()) + projection_factor * segment_delta_x
        )
        projected_point_y: float = (
            float(segment_start_point.y()) + projection_factor * segment_delta_y
        )

        return math.hypot(
            float(point.x()) - projected_point_x,
            float(point.y()) - projected_point_y,
        )
