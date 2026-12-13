"""Undo and redo history management for OSPR strokes."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ospr.models.stroke import Stroke


class HistoryActionType(Enum):
    """Enumerates the types of reversible canvas mutations."""

    ADD_STROKE = "add_stroke"
    REMOVE_STROKES = "remove_strokes"
    CLEAR_ALL = "clear_all"


@dataclass(frozen=True, slots=True)
class HistoryAction:
    """Immutable record describing a reversible stroke history mutation."""

    action_type: HistoryActionType
    strokes: tuple[Stroke, ...]


class HistoryManager:
    """Manages active canvas strokes along with undo and redo history stacks."""

    def __init__(self) -> None:
        """Initialize empty active stroke list and undo/redo history stacks."""
        self._strokes: list[Stroke] = []
        self._undo_stack: list[HistoryAction] = []
        self._redo_stack: list[HistoryAction] = []

    @property
    def strokes(self) -> tuple[Stroke, ...]:
        """Return an immutable snapshot of all active strokes on the canvas."""
        return tuple(self._strokes)

    @property
    def can_undo(self) -> bool:
        """Check whether there are actions available to undo."""
        return len(self._undo_stack) > 0

    @property
    def can_redo(self) -> bool:
        """Check whether there are actions available to redo."""
        return len(self._redo_stack) > 0

    def record_stroke(self, stroke: Stroke) -> None:
        """Add a stroke to the canvas, push it onto the undo stack, and clear redo.

        Args:
            stroke: The newly committed stroke.
        """
        self._strokes.append(stroke)
        self._undo_stack.append(
            HistoryAction(
                action_type=HistoryActionType.ADD_STROKE,
                strokes=(stroke,),
            )
        )
        self._redo_stack.clear()

    def remove_stroke_immediately(self, stroke: Stroke) -> bool:
        """Remove a stroke from the active list without pushing a history entry yet.

        Used during an active eraser drag so all strokes erased in one gesture can
        be committed together via ``record_erase_batch``.

        Args:
            stroke: The stroke to remove from the active canvas.

        Returns:
            True if the stroke was present and removed, False otherwise.
        """
        if stroke in self._strokes:
            self._strokes.remove(stroke)
            return True
        return False

    def record_erase_batch(self, erased_strokes: Sequence[Stroke]) -> None:
        """Record a batch of erased strokes as a single undoable history action.

        Args:
            erased_strokes: Strokes removed during an eraser gesture.
        """
        if not erased_strokes:
            return
        self._undo_stack.append(
            HistoryAction(
                action_type=HistoryActionType.REMOVE_STROKES,
                strokes=tuple(erased_strokes),
            )
        )
        self._redo_stack.clear()

    def clear_all_strokes(self) -> tuple[Stroke, ...]:
        """Clear all active strokes and record the clear as an undoable action.

        Returns:
            The tuple of strokes that were cleared (empty if canvas was already empty).
        """
        if not self._strokes:
            return ()
        previous_strokes: tuple[Stroke, ...] = tuple(self._strokes)
        self._strokes.clear()
        self._undo_stack.append(
            HistoryAction(
                action_type=HistoryActionType.CLEAR_ALL,
                strokes=previous_strokes,
            )
        )
        self._redo_stack.clear()
        return previous_strokes

    def undo(self) -> HistoryAction | None:
        """Revert the most recent history action and move it to the redo stack.

        Returns:
            The undone HistoryAction, or None if the undo stack is empty.
        """
        if not self._undo_stack:
            return None

        action: HistoryAction = self._undo_stack.pop()
        self._redo_stack.append(action)

        if action.action_type is HistoryActionType.ADD_STROKE:
            for stroke in action.strokes:
                if stroke in self._strokes:
                    self._strokes.remove(stroke)
        elif action.action_type is HistoryActionType.REMOVE_STROKES:
            self._strokes.extend(action.strokes)
        elif action.action_type is HistoryActionType.CLEAR_ALL:
            self._strokes = list(action.strokes)

        return action

    def redo(self) -> HistoryAction | None:
        """Reapply the most recently undone action and move it to the undo stack.

        Returns:
            The redone HistoryAction, or None if the redo stack is empty.
        """
        if not self._redo_stack:
            return None

        action: HistoryAction = self._redo_stack.pop()
        self._undo_stack.append(action)

        if action.action_type is HistoryActionType.ADD_STROKE:
            self._strokes.extend(action.strokes)
        elif action.action_type is HistoryActionType.REMOVE_STROKES:
            for stroke in action.strokes:
                if stroke in self._strokes:
                    self._strokes.remove(stroke)
        elif action.action_type is HistoryActionType.CLEAR_ALL:
            self._strokes.clear()

        return action

    def clear(self) -> None:
        """Reset active strokes and all undo and redo history."""
        self._strokes.clear()
        self._undo_stack.clear()
        self._redo_stack.clear()
