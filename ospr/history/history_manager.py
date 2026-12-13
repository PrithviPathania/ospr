"""Undo and redo history management for OSPR strokes."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ospr.models.stroke import Stroke


class HistoryManager:
    """Manages undo and redo stacks for user drawing actions."""

    def __init__(self) -> None:
        """Initialize empty undo and redo history stacks."""
        self._undo_stack: list[Stroke] = []
        self._redo_stack: list[Stroke] = []

    @property
    def can_undo(self) -> bool:
        """Check whether there are actions available to undo."""
        return len(self._undo_stack) > 0

    @property
    def can_redo(self) -> bool:
        """Check whether there are actions available to redo."""
        return len(self._redo_stack) > 0

    def record_stroke(self, stroke: Stroke) -> None:
        """Record a newly added stroke to the undo stack and clear the redo stack.

        Args:
            stroke: The stroke added to the canvas.
        """
        self._undo_stack.append(stroke)
        self._redo_stack.clear()

    def clear(self) -> None:
        """Clear all undo and redo history."""
        self._undo_stack.clear()
        self._redo_stack.clear()
