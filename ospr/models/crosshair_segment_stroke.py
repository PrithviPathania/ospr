"""Finite crosshair segment stroke model created by section-erasing crosshairs."""

from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QPoint, QRect

from ospr.models.fullscreen_crosshair_stroke import DEFAULT_CROSSHAIR_LINE_WIDTH
from ospr.models.stroke import Stroke


@dataclass(frozen=True, slots=True)
class CrosshairSegmentStroke(Stroke):
    """An immutable finite segment resulting from partially erasing a crosshair.

    Attributes:
        start_point: Starting logical coordinate of the segment.
        end_point: Ending logical coordinate of the segment.
        line_width: Logical stroke width in pixels (defaults to ``2`` at ``1.0×`` zoom).
        screen_bounds: Optional overlay-local logical ``QRect`` preserving single-monitor
            clipping and hit-test confinement from the originating crosshair (ADR 14).
    """

    start_point: QPoint = field(default_factory=QPoint)
    end_point: QPoint = field(default_factory=QPoint)
    line_width: int = DEFAULT_CROSSHAIR_LINE_WIDTH
    screen_bounds: QRect | None = None

    def __post_init__(self) -> None:
        if self.line_width < 1:
            raise ValueError("line_width must be at least 1 pixel")
        object.__setattr__(self, "start_point", QPoint(self.start_point))
        object.__setattr__(self, "end_point", QPoint(self.end_point))
        if self.screen_bounds is not None:
            if self.screen_bounds.isEmpty():
                raise ValueError("screen_bounds must be non-empty when provided")
            object.__setattr__(self, "screen_bounds", QRect(self.screen_bounds))

    def hit_test(self, cursor_position: QPoint, search_radius: float) -> bool:
        """Determine whether ``cursor_position`` intersects this crosshair segment.

        Expands the effective hit radius for wider zoomed crosshairs (``line_width > 2``)
        and, when ``screen_bounds`` is set, rejects coordinates outside that monitor
        (expanded only by the base ``search_radius``) per ADR 14.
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
        distance_to_segment: float = (
            self._calculate_distance_from_point_to_line_segment(
                point=cursor_position,
                segment_start_point=self.start_point,
                segment_end_point=self.end_point,
            )
        )
        return distance_to_segment <= effective_radius
