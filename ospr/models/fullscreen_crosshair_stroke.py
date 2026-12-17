"""Fullscreen crosshair stroke representation for OSPR."""

from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QPoint, QRect

from ospr.models.stroke import Stroke

DEFAULT_CROSSHAIR_LINE_WIDTH: int = 2


@dataclass(frozen=True, slots=True)
class FullscreenCrosshairStroke(Stroke):
    """An immutable crosshair guide positioned at a center point.

    Attributes:
        center_point: Logical intersection coordinate of the horizontal and vertical axes.
        line_width: Logical stroke width in pixels (defaults to ``2`` at ``1.0×`` zoom).
        screen_bounds: Optional overlay-local logical ``QRect`` confining the crosshair
            to the single display monitor where it was placed (``None`` preserves legacy
            full-canvas behavior).
    """

    center_point: QPoint = field(default_factory=QPoint)
    line_width: int = DEFAULT_CROSSHAIR_LINE_WIDTH
    screen_bounds: QRect | None = None

    def __post_init__(self) -> None:
        if self.line_width < 1:
            raise ValueError("line_width must be at least 1 pixel")
        if self.screen_bounds is not None:
            if self.screen_bounds.isEmpty():
                raise ValueError("screen_bounds must be non-empty when provided")
            object.__setattr__(self, "screen_bounds", QRect(self.screen_bounds))

    def hit_test(self, cursor_position: QPoint, search_radius: float) -> bool:
        """Determine whether the cursor position intersects either crosshair axis.

        Expands the effective hit radius for wider zoomed crosshairs (``line_width > 2``)
        while preserving exact ``search_radius`` boundaries at the default ``2 px`` width.
        When ``screen_bounds`` is set, coordinates outside that monitor (expanded only by
        the base ``search_radius``) are rejected immediately so wide crosshairs never
        receive eraser hits from adjacent displays.

        Args:
            cursor_position: The screen position of the cursor being evaluated.
            search_radius: The base maximum distance in pixels to consider an intersection.

        Returns:
            True if the cursor is within the effective radius of either the horizontal
            or vertical crosshair line within ``screen_bounds``, False otherwise.
        """
        if self.screen_bounds is not None:
            bounds: QRect = self.screen_bounds
            bounds_left: int = bounds.left()
            bounds_right: int = bounds.left() + bounds.width() - 1
            bounds_top: int = bounds.top()
            bounds_bottom: int = bounds.top() + bounds.height() - 1
            cursor_x: float = float(cursor_position.x())
            cursor_y: float = float(cursor_position.y())
            if (
                cursor_x < bounds_left - search_radius
                or cursor_x > bounds_right + search_radius
                or cursor_y < bounds_top - search_radius
                or cursor_y > bounds_bottom + search_radius
            ):
                return False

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
