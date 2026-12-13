"""Fullscreen crosshair stroke representation for OSPR."""

from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QPoint

from ospr.models.stroke import Stroke


@dataclass(frozen=True, slots=True)
class FullscreenCrosshairStroke(Stroke):
    """An immutable full-screen crosshair guide positioned at a center point."""

    center_point: QPoint = field(default_factory=QPoint)

    def hit_test(self, cursor_position: QPoint, search_radius: float) -> bool:
        """Determine whether the specified cursor position lies within the search radius of the crosshair axes.

        Args:
            cursor_position: The screen position of the cursor being evaluated.
            search_radius: The maximum distance in pixels to consider an intersection.

        Returns:
            True if the cursor is within the search radius of either the horizontal
            or vertical crosshair line, False otherwise.
        """
        is_near_horizontal_axis: bool = (
            abs(float(cursor_position.y() - self.center_point.y())) <= search_radius
        )
        is_near_vertical_axis: bool = (
            abs(float(cursor_position.x() - self.center_point.x())) <= search_radius
        )
        return is_near_horizontal_axis or is_near_vertical_axis
