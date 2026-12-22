"""Command-pattern canvas history commands for OSPR."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ospr.models.stroke import Stroke


class HistoryCommand(ABC):
    """Abstract command representing an executable and reversible canvas stroke mutation."""

    @abstractmethod
    def execute(self) -> None:
        """Apply this command's mutation to the target stroke collection."""

    @abstractmethod
    def undo(self) -> None:
        """Revert this command's mutation on the target stroke collection."""

    @property
    @abstractmethod
    def affected_strokes(self) -> tuple[Stroke, ...]:
        """Return the strokes affected by this command for dirty-rect repainting."""


class AddStrokeCommand(HistoryCommand):
    """Command that adds a single stroke to the active canvas stroke list."""

    def __init__(self, strokes: list[Stroke], stroke: Stroke) -> None:
        """Initialize an AddStrokeCommand.

        Args:
            strokes: Mutable list holding active canvas strokes.
            stroke: The stroke to append on execute and remove on undo.
        """
        self._strokes: list[Stroke] = strokes
        self._stroke: Stroke = stroke

    @property
    def stroke(self) -> Stroke:
        """Return the stroke managed by this command."""
        return self._stroke

    @property
    def affected_strokes(self) -> tuple[Stroke, ...]:
        """Return the added stroke."""
        return (self._stroke,)

    def execute(self) -> None:
        """Append the stroke to the canvas stroke list."""
        self._strokes.append(self._stroke)

    def undo(self) -> None:
        """Remove the most recently added matching stroke from the canvas stroke list."""
        for index in range(len(self._strokes) - 1, -1, -1):
            if self._strokes[index] is self._stroke:
                del self._strokes[index]
                return
        if self._stroke in self._strokes:
            self._strokes.remove(self._stroke)


class EraseStrokesCommand(HistoryCommand):
    """Command that erases one or more strokes and stores them so undo restores them."""

    def __init__(
        self,
        strokes: list[Stroke],
        strokes_to_erase: Sequence[Stroke] = (),
        *,
        removed_entries: Sequence[tuple[int, Stroke]] | None = None,
    ) -> None:
        """Initialize an EraseStrokesCommand.

        Args:
            strokes: Mutable list holding active canvas strokes.
            strokes_to_erase: Strokes to remove when ``execute()`` runs.
            removed_entries: Optional pre-captured ``(index, stroke)`` pairs in
                chronological removal order when strokes were already removed
                progressively during an interactive eraser drag.
        """
        self._strokes: list[Stroke] = strokes
        self._target_strokes: tuple[Stroke, ...] = tuple(strokes_to_erase)
        self._removed_entries: list[tuple[int, Stroke]] = (
            list(removed_entries) if removed_entries is not None else []
        )

    @property
    def erased_strokes(self) -> tuple[Stroke, ...]:
        """Return the strokes removed (or scheduled to be removed) by this command."""
        if self._removed_entries:
            return tuple(stroke for _, stroke in self._removed_entries)
        return self._target_strokes

    @property
    def affected_strokes(self) -> tuple[Stroke, ...]:
        """Return all strokes affected by this erase command."""
        return self.erased_strokes

    def _remove_single_stroke(self, target: Stroke) -> int | None:
        """Remove a single stroke instance from the active list and return its index."""
        for index, candidate in enumerate(self._strokes):
            if candidate is target:
                del self._strokes[index]
                return index
        for index, candidate in enumerate(self._strokes):
            if candidate == target:
                del self._strokes[index]
                return index
        return None

    def execute(self) -> None:
        """Remove the targeted strokes while storing them and their indices for undo."""
        if not self._removed_entries:
            captured: list[tuple[int, Stroke]] = []
            for target in self._target_strokes:
                removed_index: int | None = self._remove_single_stroke(target)
                if removed_index is not None:
                    captured.append((removed_index, target))
            self._removed_entries = captured
            return

        # Re-applying on redo (or finalizing a progressive drag where items may
        # already have been removed from the active stroke list).
        for recorded_index, target in self._removed_entries:
            if (
                0 <= recorded_index < len(self._strokes)
                and self._strokes[recorded_index] is target
            ):
                del self._strokes[recorded_index]
            else:
                self._remove_single_stroke(target)

    def undo(self) -> None:
        """Restore all stored erased strokes back to their exact original positions."""
        for original_index, stroke in reversed(self._removed_entries):
            if any(existing is stroke for existing in self._strokes):
                continue
            clamped_index: int = max(0, min(original_index, len(self._strokes)))
            self._strokes.insert(clamped_index, stroke)


class ClearAllStrokesCommand(HistoryCommand):
    """Command that clears all active strokes and restores them on undo."""

    def __init__(self, strokes: list[Stroke]) -> None:
        """Initialize a ClearAllStrokesCommand.

        Args:
            strokes: Mutable list holding active canvas strokes.
        """
        self._strokes: list[Stroke] = strokes
        self._cleared_strokes: tuple[Stroke, ...] = ()
        self._has_captured_snapshot: bool = False

    @property
    def cleared_strokes(self) -> tuple[Stroke, ...]:
        """Return the snapshot of strokes cleared by this command."""
        return self._cleared_strokes

    @property
    def affected_strokes(self) -> tuple[Stroke, ...]:
        """Return all strokes cleared by this command."""
        return self._cleared_strokes

    def execute(self) -> None:
        """Snapshot the active strokes on first execution and clear the canvas list."""
        if not self._has_captured_snapshot:
            self._cleared_strokes = tuple(self._strokes)
            self._has_captured_snapshot = True
        self._strokes.clear()

    def undo(self) -> None:
        """Restore the previously cleared strokes in their original order."""
        self._strokes[:] = list(self._cleared_strokes)


class ReplaceStrokesCommand(HistoryCommand):
    """Command that atomically replaces the stroke list snapshot (ADR 1 / ADR 4)."""

    def __init__(
        self,
        strokes: list[Stroke],
        before_strokes: Sequence[Stroke],
        after_strokes: Sequence[Stroke],
        *,
        affected_strokes: Sequence[Stroke] | None = None,
    ) -> None:
        """Initialize a ReplaceStrokesCommand using immutable stroke reference tuples.

        Args:
            strokes: Mutable list holding active canvas strokes.
            before_strokes: Snapshot of active strokes before the mutation.
            after_strokes: Snapshot of active strokes after the mutation.
            affected_strokes: Optional explicit strokes for dirty-rect repainting.
                When omitted, computed by object identity as strokes removed from
                ``before_strokes`` plus strokes added in ``after_strokes``.
        """
        self._strokes: list[Stroke] = strokes
        self._before_strokes: tuple[Stroke, ...] = tuple(before_strokes)
        self._after_strokes: tuple[Stroke, ...] = tuple(after_strokes)
        if affected_strokes is not None:
            self._affected_strokes: tuple[Stroke, ...] = tuple(affected_strokes)
        else:
            before_ids: set[int] = {id(stroke) for stroke in self._before_strokes}
            after_ids: set[int] = {id(stroke) for stroke in self._after_strokes}
            removed: list[Stroke] = [
                stroke for stroke in self._before_strokes if id(stroke) not in after_ids
            ]
            added: list[Stroke] = [
                stroke for stroke in self._after_strokes if id(stroke) not in before_ids
            ]
            self._affected_strokes = tuple((*removed, *added))

    @property
    def before_strokes(self) -> tuple[Stroke, ...]:
        """Return the stroke list snapshot prior to replacement."""
        return self._before_strokes

    @property
    def after_strokes(self) -> tuple[Stroke, ...]:
        """Return the stroke list snapshot after replacement."""
        return self._after_strokes

    @property
    def affected_strokes(self) -> tuple[Stroke, ...]:
        """Return strokes removed or added by this replacement command."""
        return self._affected_strokes

    def execute(self) -> None:
        """Apply the ``after_strokes`` snapshot to the active canvas list."""
        self._strokes[:] = list(self._after_strokes)

    def undo(self) -> None:
        """Restore the ``before_strokes`` snapshot in exact original z-order."""
        self._strokes[:] = list(self._before_strokes)
