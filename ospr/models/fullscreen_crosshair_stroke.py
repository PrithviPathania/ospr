"""Fullscreen crosshair stroke representation for OSPR."""

from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QPoint

from ospr.models.stroke import Stroke

DEFAULT_CROSSHAIR_LINE_WIDTH: int = 2


@dataclass(frozen=True, slots=True)
class FullscreenCrosshairStroke(Stroke):
    """An immutable full-screen crosshair guide positioned at a center point.

    Attributes:
        center_point: Logical intersection coordinate of the horizontal and vertical axes.
        line_width: Logical stroke width in pixels (defaults to ``2`` at ``1.0×`` zoom).
    """

    center_point: QPoint = field(default_factory=QPoint)
    line_width: int = DEFAULT_CROSSHAIR_LINE_WIDTH

    def __post_init__(self) -> None:
        if self.line_width < 1:
            raise ValueError("line_width must be at least 1 pixel")

    def hit_test(self, cursor_position: QPoint, search_radius: float) -> bool:
        """Determine whether the cursor position intersects either crosshair axis.

        Expands the effective hit radius for wider zoomed crosshairs (``line_width > 2``)
        while preserving exact ``search_radius`` boundaries at the default ``2 px`` width.

        Args:
            cursor_position: The screen position of the cursor being evaluated.
            search_radius: The base maximum distance in pixels to consider an intersection.

        Returns:
            True if the cursor is within the effective radius of either the horizontal
            or vertical crosshair line, False otherwise.
        """
        extra_half_width: float = max(
            0.0,
            (self.line_width - DEFAULT_CROSSHAIR_LINE_WIDTH) / 2.0,
        )
        effective_radius: float = search_radius + extra_half_width
        is_near_horizontal_axis: bool = (
            abs(float(cursor_position.y() - self.center_point.y())) <= effective_radius
        )
        is_near_vertical_axis: bool = (
            abs(float(cursor_position.x() - self.center_point.x())) <= effective_radius
        )
        return is_near_horizontal_axis or is_near_vertical_axis
