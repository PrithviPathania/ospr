"""Interactive full-screen crosshair guide tool for OSPR."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen

from ospr.models.fullscreen_crosshair_stroke import FullscreenCrosshairStroke
from ospr.tools.drawing_tool import DrawingTool

_DEFAULT_STRIP_PADDING: int = 12


class FullscreenCrosshairTool(DrawingTool):
    """Displays a passive dotted crosshair following the cursor and commits crosses on click."""

    def __init__(
        self,
        on_stroke_committed: Callable[[FullscreenCrosshairStroke], None] | None = None,
    ) -> None:
        """Initialize the full-screen crosshair tool.

        Args:
            on_stroke_committed: Optional callback invoked with the committed
                ``FullscreenCrosshairStroke`` whenever the user clicks.
        """
        self._on_stroke_committed: (
            Callable[[FullscreenCrosshairStroke], None] | None
        ) = on_stroke_committed
        self._cursor_position: QPoint | None = None
        self._last_committed_stroke: FullscreenCrosshairStroke | None = None

        self._pen_passive_guide: QPen = QPen(
            QColor(168, 85, 247, 130),
            1,
            Qt.PenStyle.DotLine,
        )

    @property
    def cursor_position(self) -> QPoint | None:
        """Return the current passive guide cursor position, or None if hidden."""
        return (
            QPoint(self._cursor_position) if self._cursor_position is not None else None
        )

    @property
    def last_committed_stroke(self) -> FullscreenCrosshairStroke | None:
        """Return the most recently committed crosshair stroke, if any."""
        return self._last_committed_stroke

    def clear_preview(self) -> None:
        """Hide the passive dotted guide (e.g., when cursor leaves or tool deactivates)."""
        self._cursor_position = None

    @staticmethod
    def dirty_rects_for_point(
        center: QPoint,
        canvas_width: int,
        canvas_height: int,
        padding: int = _DEFAULT_STRIP_PADDING,
    ) -> tuple[QRect, QRect]:
        """Return minimal horizontal and vertical dirty-rect strips for a crosshair."""
        horizontal_strip: QRect = QRect(
            0,
            center.y() - padding,
            canvas_width,
            padding * 2,
        )
        vertical_strip: QRect = QRect(
            center.x() - padding,
            0,
            padding * 2,
            canvas_height,
        )
        return horizontal_strip, vertical_strip

    def handle_mouse_press(self, position: QPoint) -> None:
        """Commit a full-screen horizontal and vertical crosshair at the clicked point."""
        clicked_point: QPoint = QPoint(position)
        self._cursor_position = clicked_point
        stroke: FullscreenCrosshairStroke = FullscreenCrosshairStroke(
            center_point=clicked_point
        )
        self._last_committed_stroke = stroke
        if self._on_stroke_committed is not None:
            self._on_stroke_committed(stroke)

    def handle_mouse_move(self, position: QPoint) -> None:
        """Update the passive dotted guide to follow the cursor."""
        self._cursor_position = QPoint(position)

    def handle_mouse_release(self, position: QPoint) -> None:
        """Keep the passive dotted guide aligned with the cursor after click release."""
        self._cursor_position = QPoint(position)

    def render_active_preview(self, painter: QPainter) -> None:
        """Render the passive dotted full-screen horizontal and vertical guide at the cursor."""
        if self._cursor_position is None:
            return

        canvas_rect: QRect = painter.window()
        canvas_width: int = canvas_rect.width()
        canvas_height: int = canvas_rect.height()
        if canvas_width <= 0 or canvas_height <= 0:
            return

        painter.setPen(self._pen_passive_guide)
        painter.drawLine(
            0, self._cursor_position.y(), canvas_width, self._cursor_position.y()
        )
        painter.drawLine(
            self._cursor_position.x(), 0, self._cursor_position.x(), canvas_height
        )
