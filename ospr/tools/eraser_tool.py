"""Interactive radius-based eraser tool for OSPR."""

from __future__ import annotations

import math
from collections.abc import Callable

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen

from ospr.history.commands import EraseStrokesCommand
from ospr.history.undo_redo_history import UndoRedoHistory
from ospr.models.stroke import Stroke
from ospr.tools.drawing_tool import DrawingTool

DEFAULT_ERASER_RADIUS: float = 18.0
_DEFAULT_ERASER_RADIUS: float = DEFAULT_ERASER_RADIUS
_PREVIEW_PADDING: int = 6


class EraserTool(DrawingTool):
    """Removes any stroke (including committed crosshairs) within a set radius on click or drag."""

    def __init__(
        self,
        history: UndoRedoHistory,
        radius: float = _DEFAULT_ERASER_RADIUS,
        on_strokes_removed: Callable[[tuple[Stroke, ...]], None] | None = None,
        on_command_committed: Callable[[EraseStrokesCommand], None] | None = None,
        on_redo_cleared: Callable[[], None] | None = None,
        is_stroke_visible: Callable[[Stroke], bool] | None = None,
    ) -> None:
        """Initialize the eraser tool.

        Args:
            history: Shared UndoRedoHistory holding active strokes and undo/redo stacks.
            radius: Eraser hit-test radius in logical pixels.
            on_strokes_removed: Optional callback invoked immediately when strokes are
                removed during a click or drag so the overlay can repaint dirty regions.
            on_command_committed: Optional callback invoked when the batch
                ``EraseStrokesCommand`` is pushed to history.
            on_redo_cleared: Optional callback invoked when starting an erasure clears
                the redo stack.
            is_stroke_visible: Optional visibility predicate. Hidden strokes are skipped
                so users never erase invisible markings unintentionally.
        """
        if radius <= 0.0:
            raise ValueError("Eraser radius must be strictly positive.")

        self._history: UndoRedoHistory = history
        self._radius: float = float(radius)
        self._on_strokes_removed: Callable[[tuple[Stroke, ...]], None] | None = (
            on_strokes_removed
        )
        self._on_command_committed: Callable[[EraseStrokesCommand], None] | None = (
            on_command_committed
        )
        self._on_redo_cleared: Callable[[], None] | None = on_redo_cleared
        self._is_stroke_visible: Callable[[Stroke], bool] = (
            is_stroke_visible
            if is_stroke_visible is not None
            else (lambda _stroke: True)
        )

        self._is_erasing: bool = False
        self._cursor_position: QPoint | None = None
        self._last_erase_position: QPoint | None = None
        self._active_erased_entries: list[tuple[int, Stroke]] = []

        self._pen_cursor_ring: QPen = QPen(
            QColor(239, 68, 68, 170),
            1.5,
            Qt.PenStyle.DashLine,
        )

    @property
    def radius(self) -> float:
        """Return the eraser hit-test radius in pixels."""
        return self._radius

    def set_radius(self, radius: float) -> None:
        """Update the whole-stroke eraser hit-test radius in logical pixels.

        Raises:
            ValueError: If ``radius`` is non-finite or not strictly positive.
        """
        value: float = float(radius)
        if not math.isfinite(value) or value <= 0.0:
            raise ValueError("Eraser radius must be strictly positive.")
        self._radius = value

    @property
    def is_erasing(self) -> bool:
        """Return True while an erase click/drag gesture is active."""
        return self._is_erasing

    @property
    def cursor_position(self) -> QPoint | None:
        """Return the current eraser cursor position, or None if hidden."""
        return (
            QPoint(self._cursor_position) if self._cursor_position is not None else None
        )

    def clear_preview(self) -> None:
        """Hide the circular eraser preview indicator."""
        self._cursor_position = None

    def preview_dirty_rect_for_point(self, point: QPoint | None) -> QRect:
        """Return the dirty rectangle enclosing the eraser cursor ring at ``point``."""
        if point is None:
            return QRect()
        extent: int = math.ceil(self._radius) + _PREVIEW_PADDING
        return QRect(
            point.x() - extent,
            point.y() - extent,
            extent * 2,
            extent * 2,
        )

    def _erase_at_point(self, position: QPoint) -> list[Stroke]:
        """Remove all visible active strokes whose hit_test intersects ``position`` within radius."""
        matched_strokes: list[Stroke] = [
            stroke
            for stroke in self._history.strokes
            if self._is_stroke_visible(stroke)
            and stroke.hit_test(position, self._radius)
        ]
        if not matched_strokes:
            return []

        if self._history.clear_redo_stack() and self._on_redo_cleared is not None:
            self._on_redo_cleared()

        removed_now: list[Stroke] = []
        for stroke in matched_strokes:
            entry: tuple[int, Stroke] | None = self._history.remove_stroke_live(stroke)
            if entry is not None:
                self._active_erased_entries.append(entry)
                removed_now.append(stroke)
        return removed_now

    def _erase_along_segment(self, start: QPoint, end: QPoint) -> None:
        """Erase strokes along the swept segment from ``start`` to ``end``."""
        delta_x: float = float(end.x() - start.x())
        delta_y: float = float(end.y() - start.y())
        distance: float = math.hypot(delta_x, delta_y)
        step_size: float = max(1.0, self._radius * 0.5)
        steps: int = max(1, math.ceil(distance / step_size))

        removed_total: list[Stroke] = []
        for step_index in range(1, steps + 1):
            fraction: float = step_index / steps
            sample_point: QPoint = QPoint(
                round(start.x() + delta_x * fraction),
                round(start.y() + delta_y * fraction),
            )
            removed_total.extend(self._erase_at_point(sample_point))

        if removed_total and self._on_strokes_removed is not None:
            self._on_strokes_removed(tuple(removed_total))

    def _commit_active_batch(self) -> EraseStrokesCommand | None:
        """Commit all strokes removed during the active gesture as one EraseStrokesCommand."""
        if not self._active_erased_entries:
            return None

        entries: tuple[tuple[int, Stroke], ...] = tuple(self._active_erased_entries)
        self._active_erased_entries.clear()
        command: EraseStrokesCommand | None = self._history.erase_strokes(
            removed_entries=entries
        )
        if command is not None and self._on_command_committed is not None:
            self._on_command_committed(command)
        return command

    def handle_mouse_press(self, position: QPoint) -> None:
        """Begin an erase gesture and immediately remove strokes within radius of ``position``."""
        point: QPoint = QPoint(position)
        self._is_erasing = True
        self._cursor_position = point
        self._last_erase_position = point
        self._active_erased_entries.clear()

        removed: list[Stroke] = self._erase_at_point(point)
        if removed and self._on_strokes_removed is not None:
            self._on_strokes_removed(tuple(removed))

    def handle_mouse_move(self, position: QPoint) -> None:
        """Track eraser cursor and remove strokes swept during an active drag."""
        point: QPoint = QPoint(position)
        self._cursor_position = point
        if not self._is_erasing:
            return

        previous_point: QPoint = (
            self._last_erase_position
            if self._last_erase_position is not None
            else point
        )
        self._erase_along_segment(previous_point, point)
        self._last_erase_position = point

    def handle_mouse_release(self, position: QPoint) -> None:
        """Finish the erase gesture and commit an EraseStrokesCommand to UndoRedoHistory."""
        point: QPoint = QPoint(position)
        self._cursor_position = point
        if not self._is_erasing:
            return

        if self._last_erase_position is not None and self._last_erase_position != point:
            self._erase_along_segment(self._last_erase_position, point)

        self._is_erasing = False
        self._last_erase_position = None
        self._commit_active_batch()

    def cancel(self) -> None:
        """End any active erase gesture, committing already-removed strokes to preserve undo."""
        if self._is_erasing:
            self._is_erasing = False
            self._last_erase_position = None
            self._commit_active_batch()

    def render_active_preview(self, painter: QPainter) -> None:
        """Render a circular outline indicating the eraser radius around the cursor."""
        if self._cursor_position is None:
            return

        painter.setPen(self._pen_cursor_ring)
        painter.setBrush(QColor(239, 68, 68, 28))
        radius_int: int = round(self._radius)
        painter.drawEllipse(self._cursor_position, radius_int, radius_int)
