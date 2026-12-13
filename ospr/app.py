"""Application bootstrap and top-level coordinator for OSPR."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from ospr.history.history_manager import HistoryManager
from ospr.overlay.screen_drawing_overlay_window import (
    OverlayMode,
    ScreenDrawingOverlayWindow,
)
from ospr.toolbar.floating_toolbar_window import FloatingToolbarWindow


class OsprApplication:
    """Coordinates lifecycle, main windows, and event loop for the OSPR application."""

    def __init__(self, command_line_arguments: list[str] | None = None) -> None:
        """Initialize the Qt application context, history manager, and top-level windows.

        Args:
            command_line_arguments: Optional command line argument list.
        """
        arguments: list[str] = (
            command_line_arguments if command_line_arguments is not None else sys.argv
        )
        self._qt_application: QApplication = QApplication.instance() or QApplication(
            arguments
        )
        self._qt_application.setApplicationName("OSPR")
        self._qt_application.setApplicationDisplayName("OSPR")

        self._history_manager: HistoryManager = HistoryManager()
        self._screen_drawing_overlay_window: ScreenDrawingOverlayWindow = (
            ScreenDrawingOverlayWindow(history_manager=self._history_manager)
        )
        self._floating_toolbar_window: FloatingToolbarWindow = FloatingToolbarWindow()

        self._connect_windows()

    def _connect_windows(self) -> None:
        """Wire signals between the floating toolbar and the drawing overlay window."""
        self._floating_toolbar_window.tool_changed.connect(
            self._screen_drawing_overlay_window.set_active_tool
        )
        self._floating_toolbar_window.undo_requested.connect(
            self._screen_drawing_overlay_window.undo
        )
        self._floating_toolbar_window.redo_requested.connect(
            self._screen_drawing_overlay_window.redo
        )
        self._floating_toolbar_window.clear_all_requested.connect(
            self._screen_drawing_overlay_window.clear_all
        )
        self._screen_drawing_overlay_window.history_state_changed.connect(
            self._floating_toolbar_window.set_history_state
        )
        self._screen_drawing_overlay_window.mode_changed.connect(
            self._on_overlay_mode_changed
        )
        self._floating_toolbar_window.set_history_state(
            can_undo=self._history_manager.can_undo,
            can_redo=self._history_manager.can_redo,
        )

    def _on_overlay_mode_changed(self, mode: OverlayMode) -> None:
        """Keep the floating toolbar stacked above the overlay when interactive."""
        if mode is OverlayMode.INTERACTIVE and self._floating_toolbar_window.isVisible():
            self._floating_toolbar_window.raise_()

    @property
    def history_manager(self) -> HistoryManager:
        """Return the shared stroke history manager."""
        return self._history_manager

    @property
    def screen_drawing_overlay_window(self) -> ScreenDrawingOverlayWindow:
        """Return the screen drawing overlay window instance."""
        return self._screen_drawing_overlay_window

    @property
    def floating_toolbar_window(self) -> FloatingToolbarWindow:
        """Return the floating toolbar window instance."""
        return self._floating_toolbar_window

    def run(self) -> int:
        """Display the application windows and start the Qt event loop.

        Returns:
            The exit code returned by the Qt event loop.
        """
        self._screen_drawing_overlay_window.show()
        self._floating_toolbar_window.show()
        self._floating_toolbar_window.raise_()
        return self._qt_application.exec()


def main() -> None:
    """Entry point function for launching OSPR."""
    application: OsprApplication = OsprApplication()
    sys.exit(application.run())
