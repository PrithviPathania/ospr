"""Backwards-compatible HistoryManager facade backed by UndoRedoHistory."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from ospr.history.commands import HistoryCommand
from ospr.history.undo_redo_history import UndoRedoHistory

if TYPE_CHECKING:
    from ospr.models.stroke import Stroke


class HistoryManager(UndoRedoHistory):
    """Compatibility subclass of UndoRedoHistory preserving earlier helper method names."""

    def record_stroke(self, stroke: Stroke) -> None:
        """Add a stroke via AddStrokeCommand."""
        self.add_stroke(stroke)

    def remove_stroke_immediately(self, stroke: Stroke) -> bool:
        """Remove a stroke from the active list without pushing a command yet."""
        return self.remove_stroke_live(stroke) is not None

    def record_erase_batch(self, erased_strokes: Sequence[Stroke]) -> None:
        """Record an already-removed batch of strokes as an EraseStrokesCommand."""
        if not erased_strokes:
            return
        entries: tuple[tuple[int, Stroke], ...] = tuple(
            (len(self._strokes) + offset, stroke)
            for offset, stroke in enumerate(erased_strokes)
        )
        self.erase_strokes(removed_entries=entries)

    def clear_all_strokes(self) -> tuple[Stroke, ...]:
        """Clear all active strokes via ClearAllStrokesCommand and return them."""
        command = self.clear_all()
        return command.cleared_strokes if command is not None else ()

    def undo(self) -> HistoryCommand | None:
        """Revert the most recent command."""
        return super().undo()

    def redo(self) -> HistoryCommand | None:
        """Reapply the most recently undone command."""
        return super().redo()
