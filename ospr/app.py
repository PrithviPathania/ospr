"""Application bootstrap and top-level coordinator for OSPR."""

from __future__ import annotations

import sys
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QWindow
from PySide6.QtWidgets import QApplication, QWidget
from shiboken6 import Shiboken

from ospr.history.undo_redo_history import UndoRedoHistory
from ospr.hotkeys.global_hotkey_listener import GlobalHotkeyListener, HotkeyBindings
from ospr.overlay.screen_drawing_overlay_window import (
    OverlayMode,
    ScreenDrawingOverlayWindow,
)
from ospr.presets.manager import PresetManager
from ospr.presets.models import CanvasReference, Preset, ToolConfig
from ospr.presets.presets_panel_window import PresetsPanelWindow
from ospr.presets.store import PresetStore
from ospr.settings.manager import SettingsManager
from ospr.settings.models import AppSettings, KeybindSettings, ToolbarSize
from ospr.settings.settings_dialog import SettingsDialog
from ospr.settings.theme import ThemePalette, get_theme_palette
from ospr.toolbar.floating_toolbar_window import FloatingToolbarWindow
from ospr.tools.drawing_tool import ToolType


class _WindowStackingEventFilter(QObject):
    """Re-synchronizes transient window ownership whenever a native handle is recreated."""

    def __init__(
        self,
        on_handle_changed: Callable[[], None],
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_handle_changed: Callable[[], None] = on_handle_changed
        self._is_shutting_down: bool = False

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Re-apply transient parent pairing when WinIdChange creates a new handle."""
        event_type: QEvent.Type = event.type()
        if event_type == QEvent.Type.Destroy:
            self._is_shutting_down = True
        elif (
            event_type == QEvent.Type.WinIdChange
            and not self._is_shutting_down
            and isinstance(watched, QWidget)
            and watched.testAttribute(Qt.WidgetAttribute.WA_WState_Created)
        ):
            self._on_handle_changed()
        return super().eventFilter(watched, event)


class OsprApplication:
    """Coordinates lifecycle, main windows, history, hotkeys, and event loop for OSPR."""

    def __init__(
        self,
        command_line_arguments: list[str] | None = None,
        hotkey_bindings: HotkeyBindings | None = None,
        hotkey_listener: GlobalHotkeyListener | None = None,
        settings_manager: SettingsManager | None = None,
        presets_manager: PresetManager | None = None,
    ) -> None:
        """Initialize the Qt application context, settings, presets, history, and windows.

        Args:
            command_line_arguments: Optional command line argument list.
            hotkey_bindings: Optional override for global hotkey bindings.
            hotkey_listener: Optional preconfigured GlobalHotkeyListener instance.
            settings_manager: Optional preconfigured SettingsManager instance (ADR 5).
            presets_manager: Optional preconfigured PresetManager instance (ADR 1).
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
        # Keep organizationName unset so AppConfigLocation resolves to <config_root>/OSPR/.
        self._qt_application.setApplicationName("OSPR")
        self._qt_application.setApplicationDisplayName("OSPR")

        self._settings_manager: SettingsManager = (
            settings_manager if settings_manager is not None else SettingsManager()
        )
        self._settings_dialog: SettingsDialog | None = None
        initial_settings: AppSettings = self._settings_manager.settings

        if presets_manager is not None:
            self._presets_manager: PresetManager = presets_manager
        else:
            config_dir = self._settings_manager.config_dir
            default_presets_dir = (
                config_dir / "presets" if config_dir is not None else None
            )
            self._presets_manager = PresetManager(
                store=PresetStore(presets_dir=default_presets_dir)
            )
        self._presets_panel: PresetsPanelWindow | None = None

        persisted_bindings: HotkeyBindings = (
            initial_settings.keybinds.to_hotkey_bindings()
        )
        if hotkey_listener is not None:
            self._global_hotkey_listener: GlobalHotkeyListener = hotkey_listener
            if hotkey_bindings is not None:
                self._global_hotkey_listener.update_bindings(hotkey_bindings)
            elif initial_settings.keybinds != KeybindSettings():
                self._global_hotkey_listener.update_bindings(persisted_bindings)
        else:
            resolved_bindings: HotkeyBindings = (
                hotkey_bindings if hotkey_bindings is not None else persisted_bindings
            )
            self._global_hotkey_listener = GlobalHotkeyListener(
                bindings=resolved_bindings
            )

        self._history: UndoRedoHistory = UndoRedoHistory()
        self._screen_drawing_overlay_window: ScreenDrawingOverlayWindow = (
            ScreenDrawingOverlayWindow(history=self._history)
        )
        self._floating_toolbar_window: FloatingToolbarWindow = FloatingToolbarWindow(
            theme=initial_settings.theme,
            toolbar_size=initial_settings.toolbar_size,
            custom_toolbar_scale_percent=(
                initial_settings.custom_toolbar_scale_percent
            ),
            hotkey_bindings=self._global_hotkey_listener.bindings,
        )
        self._screen_drawing_overlay_window.apply_theme(
            get_theme_palette(initial_settings.theme)
        )

        self._window_stacking_filter: _WindowStackingEventFilter = (
            _WindowStackingEventFilter(
                on_handle_changed=self._sync_toolbar_transient_parent,
                parent=self._floating_toolbar_window,
            )
        )
        self._screen_drawing_overlay_window.installEventFilter(
            self._window_stacking_filter
        )
        self._floating_toolbar_window.installEventFilter(self._window_stacking_filter)

        self._connect_windows()
        self._settings_manager.settings_changed.connect(self._on_settings_changed)
        self._floating_toolbar_window.effective_size_changed.connect(
            self._on_effective_toolbar_size_changed
        )
        self._sync_toolbar_transient_parent(ensure_handles=True)
        self._connect_hotkeys()
        self._qt_application.aboutToQuit.connect(self._on_about_to_quit)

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
        self._floating_toolbar_window.presets_requested.connect(self.open_presets_panel)
        self._floating_toolbar_window.settings_requested.connect(
            self.open_settings_dialog
        )
        self._presets_manager.preset_loaded.connect(self._on_preset_loaded)
        self._floating_toolbar_window.crosshair_opacity_changed.connect(
            self._screen_drawing_overlay_window.set_crosshair_opacity
        )
        self._screen_drawing_overlay_window.crosshair_opacity_changed.connect(
            self._floating_toolbar_window.set_crosshair_opacity
        )
        self._floating_toolbar_window.pen_size_changed.connect(
            self._screen_drawing_overlay_window.set_pen_line_width
        )
        self._screen_drawing_overlay_window.pen_size_changed.connect(
            self._floating_toolbar_window.set_pen_size
        )
        self._floating_toolbar_window.ruler_size_changed.connect(
            self._screen_drawing_overlay_window.set_ruler_line_width
        )
        self._screen_drawing_overlay_window.ruler_size_changed.connect(
            self._floating_toolbar_window.set_ruler_size
        )
        self._floating_toolbar_window.section_eraser_radius_changed.connect(
            self._screen_drawing_overlay_window.set_section_eraser_radius
        )
        self._screen_drawing_overlay_window.section_eraser_radius_changed.connect(
            self._floating_toolbar_window.set_section_eraser_radius
        )
        self._floating_toolbar_window.hide_all_toggled.connect(
            self._screen_drawing_overlay_window.set_hide_all
        )
        self._floating_toolbar_window.hide_pen_toggled.connect(
            self._screen_drawing_overlay_window.set_hide_pen
        )
        self._floating_toolbar_window.hide_rulers_toggled.connect(
            self._screen_drawing_overlay_window.set_hide_rulers
        )
        self._floating_toolbar_window.hide_crosshairs_toggled.connect(
            self._screen_drawing_overlay_window.set_hide_crosshairs
        )
        self._screen_drawing_overlay_window.visibility_changed.connect(
            self._floating_toolbar_window.set_visibility_state
        )
        self._screen_drawing_overlay_window.history_state_changed.connect(
            self._floating_toolbar_window.set_history_state
        )
        self._screen_drawing_overlay_window.mode_changed.connect(
            self._on_overlay_mode_changed
        )
        self._screen_drawing_overlay_window.interaction_activated.connect(
            self._ensure_toolbar_on_top
        )
        self._screen_drawing_overlay_window.display_geometry_changed.connect(
            self._ensure_toolbar_on_top
        )
        self._floating_toolbar_window.set_history_state(
            can_undo=self._history.can_undo,
            can_redo=self._history.can_redo,
        )
        self._floating_toolbar_window.set_crosshair_opacity(
            self._screen_drawing_overlay_window.crosshair_opacity
        )
        self._floating_toolbar_window.set_pen_size(
            self._screen_drawing_overlay_window.pen_line_width
        )
        self._floating_toolbar_window.set_ruler_size(
            self._screen_drawing_overlay_window.ruler_line_width
        )
        self._floating_toolbar_window.set_section_eraser_radius(
            self._screen_drawing_overlay_window.section_eraser_radius
        )
        self._floating_toolbar_window.set_visibility_state(
            self._screen_drawing_overlay_window.visibility
        )

    def _connect_hotkeys(self) -> None:
        """Wire GlobalHotkeyListener Qt signals (F1–F8 only) to UI actions."""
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
        self._global_hotkey_listener.toggle_hide_all_requested.connect(
            self._screen_drawing_overlay_window.toggle_hide_all
        )
        self._global_hotkey_listener.toggle_hide_pen_requested.connect(
            self._screen_drawing_overlay_window.toggle_hide_pen
        )
        self._global_hotkey_listener.toggle_hide_ruler_requested.connect(
            self._screen_drawing_overlay_window.toggle_hide_rulers
        )
        self._global_hotkey_listener.toggle_hide_crosshair_requested.connect(
            self._screen_drawing_overlay_window.toggle_hide_crosshairs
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

    def _sync_toolbar_transient_parent(self, *, ensure_handles: bool = False) -> None:
        """Attach the toolbar's QWindow to the overlay's QWindow without widget parenting."""
        if not (
            Shiboken.isValid(self._screen_drawing_overlay_window)
            and Shiboken.isValid(self._floating_toolbar_window)
        ):
            return

        if ensure_handles:
            self._screen_drawing_overlay_window.winId()
            self._floating_toolbar_window.winId()

        overlay_handle: QWindow | None = (
            self._screen_drawing_overlay_window.windowHandle()
        )
        toolbar_handle: QWindow | None = self._floating_toolbar_window.windowHandle()
        if (
            overlay_handle is not None
            and toolbar_handle is not None
            and toolbar_handle.transientParent() is not overlay_handle
        ):
            toolbar_handle.setTransientParent(overlay_handle)

    def _ensure_toolbar_on_top(self) -> None:
        """Raise the floating toolbar above the overlay without stealing keyboard focus."""
        if self._floating_toolbar_window.isVisible():
            self._floating_toolbar_window.raise_()

    def _capture_canvas_snapshot(
        self,
    ) -> tuple[tuple, CanvasReference, ToolConfig]:
        """Return current overlay strokes, canvas reference, and tool config (ADR 1)."""
        return (
            self._history.strokes,
            self._screen_drawing_overlay_window.get_canvas_reference(),
            self._screen_drawing_overlay_window.get_tool_config(),
        )

    def _on_preset_loaded(self, preset: object, _slot: object) -> None:
        """Apply a hot-loaded or imported preset undoably onto the overlay canvas."""
        if not isinstance(preset, Preset):
            return
        self._screen_drawing_overlay_window.apply_preset(preset)
        if self._presets_panel is not None and Shiboken.isValid(self._presets_panel):
            self._presets_panel.notify_preset_loaded(preset)

    def _prepare_for_modal_dialog(self) -> None:
        """Switch overlay to STANDBY before opening modal QFileDialogs (ADR 1)."""
        self._floating_toolbar_window.select_tool(None)

    def open_presets_panel(self) -> PresetsPanelWindow:
        """Return the overlay to STANDBY and show/focus the single PresetsPanelWindow."""
        self._floating_toolbar_window.select_tool(None)

        if self._presets_panel is None or not Shiboken.isValid(self._presets_panel):
            self._presets_panel = PresetsPanelWindow(
                preset_manager=self._presets_manager,
                get_canvas_snapshot=self._capture_canvas_snapshot,
                get_canvas_reference=(
                    self._screen_drawing_overlay_window.get_canvas_reference
                ),
                on_prepare_modal_dialog=self._prepare_for_modal_dialog,
                palette=self._floating_toolbar_window.current_palette,
            )
        else:
            self._presets_panel.apply_theme(
                self._floating_toolbar_window.current_palette
            )

        self._presets_panel.show()
        self._presets_panel.raise_()
        self._presets_panel.activateWindow()
        return self._presets_panel

    def open_settings_dialog(self) -> SettingsDialog:
        """Return the overlay to STANDBY and show/focus the single SettingsDialog."""
        self._floating_toolbar_window.select_tool(None)

        if self._settings_dialog is None or not Shiboken.isValid(self._settings_dialog):
            self._settings_dialog = SettingsDialog(
                settings_manager=self._settings_manager,
                hotkey_bindings=self._global_hotkey_listener.bindings,
                effective_toolbar_size=(
                    self._floating_toolbar_window.effective_toolbar_size
                ),
                requested_scale_percent=(
                    self._floating_toolbar_window.requested_scale_percent
                ),
                effective_scale_percent=(
                    self._floating_toolbar_window.effective_scale_percent
                ),
            )
            self._settings_dialog.keybind_recording_changed.connect(
                self._global_hotkey_listener.set_suspended
            )
        else:
            self._settings_dialog.set_hotkey_bindings(
                self._global_hotkey_listener.bindings
            )
            self._settings_dialog.set_effective_toolbar_size(
                self._floating_toolbar_window.requested_toolbar_size,
                self._floating_toolbar_window.effective_toolbar_size,
                requested_scale_percent=(
                    self._floating_toolbar_window.requested_scale_percent
                ),
                effective_scale_percent=(
                    self._floating_toolbar_window.effective_scale_percent
                ),
            )

        self._settings_dialog.show()
        self._settings_dialog.raise_()
        self._settings_dialog.activateWindow()
        return self._settings_dialog

    def _on_settings_changed(self, settings: object) -> None:
        """Apply persisted theme, toolbar size, and keybind changes live (ADRs 7, 8 & 17)."""
        if not isinstance(settings, AppSettings):
            return
        palette: ThemePalette = get_theme_palette(settings.theme)
        theme_changed: bool = palette != self._floating_toolbar_window.current_palette
        size_changed: bool = (
            settings.toolbar_size
            is not self._floating_toolbar_window.requested_toolbar_size
            or (
                settings.toolbar_size is ToolbarSize.CUSTOM
                and settings.custom_toolbar_scale_percent
                != self._floating_toolbar_window.requested_scale_percent
            )
        )
        new_bindings: HotkeyBindings = settings.keybinds.to_hotkey_bindings()
        keybinds_changed: bool = new_bindings != self._global_hotkey_listener.bindings

        if keybinds_changed:
            self._global_hotkey_listener.update_bindings(new_bindings)
            self._floating_toolbar_window.set_hotkey_bindings(new_bindings)

        if theme_changed:
            self._floating_toolbar_window.apply_theme(palette)
            self._screen_drawing_overlay_window.apply_theme(palette)
            if self._presets_panel is not None and Shiboken.isValid(
                self._presets_panel
            ):
                self._presets_panel.apply_theme(palette)
        if size_changed:
            self._floating_toolbar_window.apply_size(
                settings.toolbar_size,
                custom_scale_percent=settings.custom_toolbar_scale_percent,
            )
        if self._settings_dialog is not None and Shiboken.isValid(
            self._settings_dialog
        ):
            if theme_changed or self._settings_dialog.current_palette != palette:
                self._settings_dialog.apply_theme(palette)
            if keybinds_changed:
                self._settings_dialog.set_hotkey_bindings(new_bindings)
            self._settings_dialog.set_effective_toolbar_size(
                self._floating_toolbar_window.requested_toolbar_size,
                self._floating_toolbar_window.effective_toolbar_size,
                requested_scale_percent=(
                    self._floating_toolbar_window.requested_scale_percent
                ),
                effective_scale_percent=(
                    self._floating_toolbar_window.effective_scale_percent
                ),
            )

    def _on_effective_toolbar_size_changed(
        self,
        requested: object,
        effective: object,
    ) -> None:
        """Forward display-clamped effective toolbar size to SettingsDialog if open."""
        if (
            isinstance(requested, ToolbarSize)
            and isinstance(effective, ToolbarSize)
            and self._settings_dialog is not None
            and Shiboken.isValid(self._settings_dialog)
        ):
            self._settings_dialog.set_effective_toolbar_size(
                requested,
                effective,
                requested_scale_percent=(
                    self._floating_toolbar_window.requested_scale_percent
                ),
                effective_scale_percent=(
                    self._floating_toolbar_window.effective_scale_percent
                ),
            )

    def _close_presets_panel(self) -> None:
        """Close the lazily instantiated PresetsPanelWindow cleanly if it exists."""
        if self._presets_panel is not None and Shiboken.isValid(self._presets_panel):
            self._presets_panel.close()

    def _close_settings_dialog(self) -> None:
        """Close the lazily instantiated SettingsDialog cleanly if it exists."""
        if self._settings_dialog is not None and Shiboken.isValid(
            self._settings_dialog
        ):
            self._settings_dialog.close()

    def _on_about_to_quit(self) -> None:
        """Stop global hotkeys and close utility dialogs cleanly on application exit."""
        self._close_presets_panel()
        self._close_settings_dialog()
        self._global_hotkey_listener.set_suspended(False)
        self._global_hotkey_listener.stop()

    def _on_overlay_mode_changed(self, mode: OverlayMode) -> None:
        """Keep toolbar above overlay and auto-hide utility panels in INTERACTIVE mode."""
        self._ensure_toolbar_on_top()
        if mode is OverlayMode.INTERACTIVE:
            if (
                self._settings_dialog is not None
                and Shiboken.isValid(self._settings_dialog)
                and self._settings_dialog.isVisible()
            ):
                self._settings_dialog.hide()
            if (
                self._presets_panel is not None
                and Shiboken.isValid(self._presets_panel)
                and self._presets_panel.isVisible()
            ):
                self._presets_panel.hide()

    @property
    def presets_manager(self) -> PresetManager:
        """Return the shared reactive PresetManager instance."""
        return self._presets_manager

    @property
    def presets_panel(self) -> PresetsPanelWindow | None:
        """Return the lazily instantiated PresetsPanelWindow, or None if unopened."""
        return self._presets_panel

    @property
    def settings_manager(self) -> SettingsManager:
        """Return the shared reactive SettingsManager instance."""
        return self._settings_manager

    @property
    def settings_dialog(self) -> SettingsDialog | None:
        """Return the lazily instantiated modeless SettingsDialog, or None if unopened."""
        return self._settings_dialog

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
            self._sync_toolbar_transient_parent(ensure_handles=True)
            self._screen_drawing_overlay_window.show()
            self._floating_toolbar_window.show()
            self._ensure_toolbar_on_top()
            return self._qt_application.exec()
        finally:
            self._close_presets_panel()
            self._close_settings_dialog()
            self._global_hotkey_listener.set_suspended(False)
            self._global_hotkey_listener.stop()


def main() -> None:
    """Entry point function for launching OSPR."""
    application: OsprApplication = OsprApplication()
    sys.exit(application.run())
