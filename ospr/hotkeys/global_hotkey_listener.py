"""Global keyboard hotkey listener for OSPR using pynput and PySide6 signals."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal


class GlobalHotkeyListener(QObject):
    """Listens for system-wide keyboard shortcuts and dispatches Qt signals to the application."""

    toggle_drawing_mode_requested: Signal = Signal()
    toggle_ruler_mode_requested: Signal = Signal()
    toggle_crosshair_mode_requested: Signal = Signal()
    clear_canvas_requested: Signal = Signal()

    def __init__(self, parent_object: QObject | None = None) -> None:
        """Initialize the global hotkey listener.

        Args:
            parent_object: Optional parent QObject.
        """
        super().__init__(parent_object)
        self._is_listening: bool = False

    @property
    def is_listening(self) -> bool:
        """Check whether the hotkey listener is actively running."""
        return self._is_listening

    def start(self) -> None:
        """Start listening for global keyboard events."""
        self._is_listening = True

    def stop(self) -> None:
        """Stop listening for global keyboard events."""
        self._is_listening = False
