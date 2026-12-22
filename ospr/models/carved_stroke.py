"""2D vector-carved stroke model for exact eraser-radius section erasing (ADR 4 & ADR 16)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QPainterPath

from ospr.models.stroke import DEFAULT_STROKE_LINE_WIDTH, Stroke


class StrokeStyleKind(Enum):
    """Visual style and ADR 13 visibility category preserved by a ``CarvedStroke``."""

    FREEHAND = "freehand"
    STRAIGHT_LINE = "straight_line"
    RULER = "ruler"
    CROSSHAIR = "crosshair"


@dataclass(frozen=True, slots=True)
class CarvedStroke(Stroke):
    """Immutable 2D vector region produced by subtracting an eraser capsule from a wide stroke.

    Unlike 1D centerline fragments (which force cut ends to adopt the original stroke's
    full ``line_width`` and cap radius), ``CarvedStroke`` stores the exact remaining 2D
    ``QPainterPath`` outline so carving a ``100 px`` pen, ruler, or crosshair stroke with
    a ``2 px`` section eraser removes strictly a ``2 px``-radius bite, hole, or channel.
    """

    fill_path: QPainterPath
    style_kind: StrokeStyleKind
    line_width: int = DEFAULT_STROKE_LINE_WIDTH
    screen_bounds: QRect | None = None

    def __post_init__(self) -> None:
        if self.line_width < 1:
            raise ValueError("line_width must be at least 1 pixel")
        copied_path: QPainterPath = QPainterPath(self.fill_path)
        copied_path.setFillRule(Qt.FillRule.OddEvenFill)
        object.__setattr__(self, "fill_path", copied_path)
        if self.screen_bounds is not None:
            if self.screen_bounds.isEmpty():
                raise ValueError("screen_bounds must be non-empty when provided")
            object.__setattr__(self, "screen_bounds", QRect(self.screen_bounds))

    def bounding_rect(self, padding: int = 0) -> QRect:
        """Return the padded integer bounding rectangle enclosing this carved region."""
        if self.fill_path.isEmpty():
            return QRect()
        rect: QRect = (
            self.fill_path.boundingRect()
            .toAlignedRect()
            .adjusted(-padding, -padding, padding, padding)
        )
        if self.screen_bounds is not None:
            return rect.intersected(self.screen_bounds)
        return rect

    def hit_test(self, cursor_position: QPoint, search_radius: float) -> bool:
        """Return True iff the disk ``(cursor_position, search_radius)`` intersects the remaining region."""
        if self.fill_path.isEmpty():
            return False
        if not math.isfinite(search_radius) or search_radius < 0.0:
            return False

        # Enforce ADR 14 single-monitor bounds using base search_radius only
        if self.screen_bounds is not None:
            bounds: QRect = self.screen_bounds
            left: float = float(bounds.left()) - search_radius
            right: float = float(bounds.left() + bounds.width() - 1) + search_radius
            top: float = float(bounds.top()) - search_radius
            bottom: float = float(bounds.top() + bounds.height() - 1) + search_radius
            px: float = float(cursor_position.x())
            py: float = float(cursor_position.y())
            if px < left or px > right or py < top or py > bottom:
                return False

        point_f: QPointF = QPointF(cursor_position)
        bbox: QRectF = self.fill_path.boundingRect().adjusted(
            -search_radius, -search_radius, search_radius, search_radius
        )
        if not bbox.contains(point_f):
            return False

        if search_radius == 0.0:
            return self.fill_path.contains(point_f)

        probe: QPainterPath = QPainterPath()
        probe.addEllipse(point_f, search_radius, search_radius)
        return self.fill_path.intersects(probe)
