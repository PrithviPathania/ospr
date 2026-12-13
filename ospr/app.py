"""Application bootstrap and top-level coordinator for OSPR."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from ospr.overlay.screen_drawing_overlay_window import ScreenDrawingOverlayWindow
from ospr.toolbar.floating_toolbar_window import FloatingToolbarWindow


class OsprApplication:
    """Coordinates lifecycle, main windows, and event loop for the OSPR application."""

    def __init__(self, command_line_arguments: list[str] | None = None) -> None:
        """Initialize the Qt application context and top-level windows.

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

        self._screen_drawing_overlay_window: ScreenDrawingOverlayWindow = (
            ScreenDrawingOverlayWindow()
        )
        self._floating_toolbar_window: FloatingToolbarWindow = FloatingToolbarWindow()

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
        return self._qt_application.exec()


def main() -> None:
    """Entry point function for launching OSPR."""
    application: OsprApplication = OsprApplication()
    sys.exit(application.run())
