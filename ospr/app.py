"""Application bootstrap and top-level coordinator for OSPR."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from ospr.history.undo_redo_history import UndoRedoHistory
from ospr.hotkeys.global_hotkey_listener import GlobalHotkeyListener, HotkeyBindings
from ospr.overlay.screen_drawing_overlay_window import (
    OverlayMode,
    ScreenDrawingOverlayWindow,
)
from ospr.toolbar.floating_toolbar_window import FloatingToolbarWindow
from ospr.tools.drawing_tool import ToolType


class OsprApplication:
    """Coordinates lifecycle, main windows, history, hotkeys, and event loop for OSPR."""

    def __init__(
        self,
        command_line_arguments: list[str] | None = None,
        hotkey_bindings: HotkeyBindings | None = None,
        hotkey_listener: GlobalHotkeyListener | None = None,
    ) -> None:
        """Initialize the Qt application context, history, hotkeys, and top-level windows.

        Args:
            command_line_arguments: Optional command line argument list.
            hotkey_bindings: Optional configurable global hotkey bindings (F1–F4).
            hotkey_listener: Optional preconfigured GlobalHotkeyListener instance.
        """
        arguments: list[str] = (
            command_line_arguments if command_line_arguments is not None else sys.argv
        )
        existing_app = QApplication.instance()
        self._qt_application: QApplication = (
            existing_app
            if isinstance(existing_app, QApplication)
            else QApplication(arguments)
        )
        self._qt_application.setApplicationName("OSPR")
        self._qt_application.setApplicationDisplayName("OSPR")

        self._history: UndoRedoHistory = UndoRedoHistory()
        self._screen_drawing_overlay_window: ScreenDrawingOverlayWindow = (
            ScreenDrawingOverlayWindow(history=self._history)
        )
        self._floating_toolbar_window: FloatingToolbarWindow = FloatingToolbarWindow()
        self._global_hotkey_listener: GlobalHotkeyListener = (
            hotkey_listener
            if hotkey_listener is not None
            else GlobalHotkeyListener(bindings=hotkey_bindings)
        )

        self._connect_windows()
        self._connect_hotkeys()
        self._qt_application.aboutToQuit.connect(self._global_hotkey_listener.stop)

    def _connect_windows(self) -> None:
        """Wire signals between the floating toolbar and the drawing overlay window."""
        self._floating_toolbar_window.tool_changed.connect(
            self._screen_drawing_overlay_window.set_active_tool
        )
        # Strict constraint: Undo and Redo are triggered ONLY by FloatingToolbarWindow buttons.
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
            can_undo=self._history.can_undo,
            can_redo=self._history.can_redo,
        )

    def _connect_hotkeys(self) -> None:
        """Wire GlobalHotkeyListener Qt signals (F1–F4 only) to UI actions."""
        self._global_hotkey_listener.toggle_drawing_mode_requested.connect(
            self._toggle_drawing_tool
        )
        self._global_hotkey_listener.toggle_ruler_mode_requested.connect(
            self._toggle_ruler_tool
        )
        self._global_hotkey_listener.clear_canvas_requested.connect(
            self._screen_drawing_overlay_window.clear_all
        )
        self._global_hotkey_listener.toggle_crosshair_mode_requested.connect(
            self._toggle_crosshair_tool
        )

    def _toggle_drawing_tool(self) -> None:
        """Toggle Draw mode via the floating toolbar so UI and overlay stay synchronized."""
        self._floating_toolbar_window.toggle_tool(ToolType.DRAW)

    def _toggle_ruler_tool(self) -> None:
        """Toggle Ruler mode via the floating toolbar so UI and overlay stay synchronized."""
        self._floating_toolbar_window.toggle_tool(ToolType.RULER)

    def _toggle_crosshair_tool(self) -> None:
        """Toggle Crosshair mode via the floating toolbar so UI and overlay stay synchronized."""
        self._floating_toolbar_window.toggle_tool(ToolType.CROSSHAIR)

    def _on_overlay_mode_changed(self, mode: OverlayMode) -> None:
        """Keep the floating toolbar stacked above the overlay when interactive."""
        if (
            mode is OverlayMode.INTERACTIVE
            and self._floating_toolbar_window.isVisible()
        ):
            self._floating_toolbar_window.raise_()

    @property
    def history(self) -> UndoRedoHistory:
        """Return the shared command-pattern UndoRedoHistory."""
        return self._history

    @property
    def history_manager(self) -> UndoRedoHistory:
        """Return the shared UndoRedoHistory (compatibility alias)."""
        return self._history

    @property
    def global_hotkey_listener(self) -> GlobalHotkeyListener:
        """Return the global hotkey listener instance."""
        return self._global_hotkey_listener

    @property
    def screen_drawing_overlay_window(self) -> ScreenDrawingOverlayWindow:
        """Return the screen drawing overlay window instance."""
        return self._screen_drawing_overlay_window

    @property
    def floating_toolbar_window(self) -> FloatingToolbarWindow:
        """Return the floating toolbar window instance."""
        return self._floating_toolbar_window

    def run(self) -> int:
        """Start global hotkeys, display the windows, and run the Qt event loop.

        Returns:
            The exit code returned by the Qt event loop.
        """
        self._global_hotkey_listener.start()
        try:
            self._screen_drawing_overlay_window.show()
            self._floating_toolbar_window.show()
            self._floating_toolbar_window.raise_()
            return self._qt_application.exec()
        finally:
            self._global_hotkey_listener.stop()


def main() -> None:
    """Entry point function for launching OSPR."""
    application: OsprApplication = OsprApplication()
    sys.exit(application.run())
