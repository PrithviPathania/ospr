"""Command-pattern undo and redo history manager for OSPR."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from ospr.history.commands import (
    AddStrokeCommand,
    ClearAllStrokesCommand,
    EraseStrokesCommand,
    HistoryCommand,
    ReplaceStrokesCommand,
)

if TYPE_CHECKING:
    from ospr.models.stroke import Stroke


class UndoRedoHistory:
    """Manages active canvas strokes via reversible Command-pattern undo/redo stacks."""

    def __init__(self) -> None:
        """Initialize an empty stroke collection and empty undo/redo command stacks."""
        self._strokes: list[Stroke] = []
        self._undo_stack: list[HistoryCommand] = []
        self._redo_stack: list[HistoryCommand] = []

    @property
    def strokes(self) -> tuple[Stroke, ...]:
        """Return an immutable snapshot of all active strokes on the canvas."""
        return tuple(self._strokes)

    @property
    def stroke_list(self) -> list[Stroke]:
        """Return the underlying mutable stroke list for constructing HistoryCommands."""
        return self._strokes

    @property
    def can_undo(self) -> bool:
        """Return True when at least one command is available to undo."""
        return len(self._undo_stack) > 0

    @property
    def can_redo(self) -> bool:
        """Return True when at least one command is available to redo."""
        return len(self._redo_stack) > 0

    @property
    def undo_count(self) -> int:
        """Return the number of commands currently on the undo stack."""
        return len(self._undo_stack)

    @property
    def redo_count(self) -> int:
        """Return the number of commands currently on the redo stack."""
        return len(self._redo_stack)

    def clear_redo_stack(self) -> bool:
        """Clear the redo stack when starting a new action.

        Returns:
            True if the redo stack had entries that were cleared, False otherwise.
        """
        if not self._redo_stack:
            return False
        self._redo_stack.clear()
        return True

    def execute(self, command: HistoryCommand) -> None:
        """Execute a command, push it onto the undo stack, and clear the redo stack.

        Args:
            command: Concrete HistoryCommand to execute.
        """
        command.execute()
        self._undo_stack.append(command)
        self._redo_stack.clear()

    def add_stroke(self, stroke: Stroke) -> AddStrokeCommand:
        """Create and execute an AddStrokeCommand for the given stroke.

        Args:
            stroke: The stroke to add to the canvas.

        Returns:
            The executed AddStrokeCommand.
        """
        command: AddStrokeCommand = AddStrokeCommand(self._strokes, stroke)
        self.execute(command)
        return command

    def remove_stroke_live(self, stroke: Stroke) -> tuple[int, Stroke] | None:
        """Remove a stroke from the active list during an interactive eraser drag.

        The caller collects the returned ``(index, stroke)`` pairs and commits
        them as a single ``EraseStrokesCommand`` when the gesture finishes.

        Args:
            stroke: The stroke to remove from the active canvas.

        Returns:
            The ``(removed_index, stroke)`` pair if removed, or None if not found.
        """
        for index, candidate in enumerate(self._strokes):
            if candidate is stroke:
                del self._strokes[index]
                return (index, stroke)
        for index, candidate in enumerate(self._strokes):
            if candidate == stroke:
                del self._strokes[index]
                return (index, stroke)
        return None

    def erase_strokes(
        self,
        strokes_to_erase: Sequence[Stroke] = (),
        *,
        removed_entries: Sequence[tuple[int, Stroke]] | None = None,
    ) -> EraseStrokesCommand | None:
        """Create and execute an EraseStrokesCommand.

        Args:
            strokes_to_erase: Strokes to remove from the active canvas.
            removed_entries: Optional pre-captured ``(index, stroke)`` pairs from
                an interactive drag-erase gesture.

        Returns:
            The executed EraseStrokesCommand, or None if no strokes were erased.
        """
        if not strokes_to_erase and not removed_entries:
            return None

        command: EraseStrokesCommand = EraseStrokesCommand(
            self._strokes,
            strokes_to_erase,
            removed_entries=removed_entries,
        )
        command.execute()
        if not command.erased_strokes:
            return None

        self._undo_stack.append(command)
        self._redo_stack.clear()
        return command

    def replace_strokes_live(self, updated_strokes: Sequence[Stroke]) -> None:
        """Replace active strokes live during an interactive section-eraser drag.

        The caller snapshots ``strokes`` prior to the first mutation and commits
        a single ``ReplaceStrokesCommand`` via ``replace_strokes()`` on release
        or ``cancel()``.
        """
        self._strokes[:] = list(updated_strokes)

    def replace_strokes(
        self,
        before_strokes: Sequence[Stroke],
        after_strokes: Sequence[Stroke],
        *,
        affected_strokes: Sequence[Stroke] | None = None,
    ) -> ReplaceStrokesCommand | None:
        """Create and push a ``ReplaceStrokesCommand`` unless both snapshots match.

        Returns:
            The executed ``ReplaceStrokesCommand``, or None if no stroke changed.
        """
        if len(before_strokes) == len(after_strokes) and all(
            a is b for a, b in zip(before_strokes, after_strokes)
        ):
            return None

        command: ReplaceStrokesCommand = ReplaceStrokesCommand(
            self._strokes,
            before_strokes,
            after_strokes,
            affected_strokes=affected_strokes,
        )
        command.execute()
        self._undo_stack.append(command)
        self._redo_stack.clear()
        return command

    def clear_all(self) -> ClearAllStrokesCommand | None:
        """Create and execute a ClearAllStrokesCommand if any strokes exist.

        Returns:
            The executed ClearAllStrokesCommand, or None if the canvas is already empty.
        """
        if not self._strokes:
            return None
        command: ClearAllStrokesCommand = ClearAllStrokesCommand(self._strokes)
        self.execute(command)
        return command

    def undo(self) -> HistoryCommand | None:
        """Undo the most recent command and move it to the redo stack.

        Returns:
            The undone HistoryCommand, or None if the undo stack is empty.
        """
        if not self._undo_stack:
            return None
        command: HistoryCommand = self._undo_stack.pop()
        command.undo()
        self._redo_stack.append(command)
        return command

    def redo(self) -> HistoryCommand | None:
        """Redo the most recently undone command and move it back to the undo stack.

        Returns:
            The redone HistoryCommand, or None if the redo stack is empty.
        """
        if not self._redo_stack:
            return None
        command: HistoryCommand = self._redo_stack.pop()
        command.execute()
        self._undo_stack.append(command)
        return command

    def clear(self) -> None:
        """Reset all active strokes and both undo and redo stacks."""
        self._strokes.clear()
        self._undo_stack.clear()
        self._redo_stack.clear()
