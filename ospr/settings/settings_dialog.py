"""Modeless single-instance SettingsDialog for OSPR (ADRs 5, 6, 7 & 8)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent, QHideEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ospr.hotkeys.global_hotkey_listener import HotkeyBindings
from ospr.settings.about_info import (
    APP_NAME,
    format_config_dir_display,
)
from ospr.settings.about_tab import AboutTab
from ospr.settings.keybinds_tab import KeybindsTab
from ospr.settings.manager import SettingsManager
from ospr.settings.models import (
    MAX_TOOLBAR_SCALE_PERCENT,
    MIN_TOOLBAR_SCALE_PERCENT,
    AppSettings,
    ThemeMode,
    ToolbarSize,
)
from ospr.settings.theme import (
    ThemePalette,
    build_dialog_stylesheet,
    get_theme_palette,
)
from ospr.settings.toolbar_size import (
    TOOLBAR_SIZE_ALL_OPTIONS,
    TOOLBAR_SIZE_LABELS,
    TOOLBAR_SIZE_SHORT_LABELS,
    clamp_toolbar_scale_percent,
    format_toolbar_size_label,
    is_toolbar_size_smaller,
    toolbar_size_to_percent,
)
from ospr.version import BuildInfo, get_build_info

_THEME_LABELS: dict[ThemeMode, str] = {
    ThemeMode.DARK: "Dark",
    ThemeMode.LIGHT: "Light",
}


class SettingsDialog(QDialog):
    """Modeless, instant-apply Settings dialog hosting General, Keybinds, and About.

    Subscribes to ``SettingsManager.settings_changed`` to stay synchronized with
    programmatic updates and resets. Stays on top of the overlay in Standby mode.
    """

    keybind_recording_changed: Signal = Signal(bool)

    def __init__(
        self,
        settings_manager: SettingsManager,
        hotkey_bindings: HotkeyBindings | None = None,
        parent: QWidget | None = None,
        *,
        effective_toolbar_size: ToolbarSize | None = None,
        requested_scale_percent: int | None = None,
        effective_scale_percent: int | None = None,
        log_dir: Path | None = None,
        build_info: BuildInfo | None = None,
        debug_log_override: bool = False,
        on_prepare_modal_dialog: Callable[[], None] | None = None,
        on_flush_logs: Callable[[], None] | None = None,
        on_clear_logs: Callable[[], int] | None = None,
        save_support_bundle_dialog: Callable[[QWidget, str], str] | None = None,
    ) -> None:
        """Initialize the modeless Settings dialog.

        Args:
            settings_manager: Shared ``SettingsManager`` coordinating persistence.
            hotkey_bindings: Optional ``HotkeyBindings`` shown on the Keybinds tab.
            parent: Optional parent widget.
            effective_toolbar_size: Optional active clamped ``ToolbarSize`` for
                displaying the automatic step-down hint when smaller than requested.
            requested_scale_percent: Optional requested custom scale percentage.
            effective_scale_percent: Optional active clamped scale percentage.
            log_dir: Optional resolved diagnostic log directory (ADR 11).
            build_info: Optional pre-collected ``BuildInfo`` snapshot (ADR 9).
            debug_log_override: True when ``--debug-log`` forced verbose logging.
            on_prepare_modal_dialog: Optional callback ensuring STANDBY before file dialogs.
            on_flush_logs: Optional callback flushing log handlers prior to export.
            on_clear_logs: Optional callback flushing/deleting local logs.
            save_support_bundle_dialog: Optional injectable save-dialog callback for tests.
        """
        super().__init__(parent)
        self._settings_manager: SettingsManager = settings_manager
        self._build_info: BuildInfo = (
            build_info if build_info is not None else get_build_info()
        )
        self._current_palette: ThemePalette = get_theme_palette(
            self._settings_manager.settings.theme
        )
        self._effective_toolbar_size: ToolbarSize | None = effective_toolbar_size
        self._requested_scale_percent: int | None = requested_scale_percent
        self._effective_scale_percent: int | None = effective_scale_percent

        self.setObjectName("osprSettingsDialog")
        self.setWindowTitle("OSPR Settings")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        # Overlay and toolbar use Qt.WindowType.Tool (excluded from Qt's
        # quitOnLastWindowClosed count), so closing this Dialog would otherwise
        # emit lastWindowClosed and terminate the entire OSPR process.
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setModal(False)
        self.setMinimumSize(740, 580)
        self.resize(780, 620)

        root_layout: QVBoxLayout = QVBoxLayout(self)
        root_layout.setContentsMargins(14, 14, 14, 12)
        root_layout.setSpacing(10)

        self._tab_widget: QTabWidget = QTabWidget(self)
        self._tab_widget.setObjectName("settingsMainTabs")

        self._general_tab: QWidget = self._build_general_tab()
        self._keybinds_tab: KeybindsTab = KeybindsTab(
            hotkey_bindings=hotkey_bindings,
            settings_manager=self._settings_manager,
            parent=self,
        )
        self._keybinds_tab.recording_state_changed.connect(
            self.keybind_recording_changed.emit
        )
        self._about_tab: AboutTab = AboutTab(
            config_dir=self._settings_manager.config_dir,
            parent=self,
            settings_manager=self._settings_manager,
            log_dir=log_dir,
            build_info=self._build_info,
            debug_log_override=debug_log_override,
            on_prepare_modal_dialog=on_prepare_modal_dialog,
            on_flush_logs=on_flush_logs,
            on_clear_logs=on_clear_logs,
            save_support_bundle_dialog=save_support_bundle_dialog,
        )

        self._tab_widget.addTab(self._general_tab, "General")
        self._tab_widget.addTab(self._keybinds_tab, "Keybinds")
        self._tab_widget.addTab(self._about_tab, "About")
        root_layout.addWidget(self._tab_widget, 1)

        footer_layout: QHBoxLayout = QHBoxLayout()
        footer_layout.setContentsMargins(2, 2, 2, 0)
        footer_layout.setSpacing(8)

        self._version_footer_label: QLabel = QLabel(
            f"{APP_NAME} {self._build_info.short_label()}",
            self,
        )
        self._version_footer_label.setObjectName("footerVersionLabel")

        self._close_button: QPushButton = QPushButton("Close", self)
        self._close_button.setObjectName("primaryButton")
        self._close_button.setAccessibleName("Close Settings")
        self._close_button.clicked.connect(self.close)

        footer_layout.addWidget(self._version_footer_label)
        footer_layout.addStretch(1)
        footer_layout.addWidget(self._close_button)
        root_layout.addLayout(footer_layout)

        self._tab_widget.currentChanged.connect(self._on_main_tab_changed)
        self._settings_manager.settings_changed.connect(self._on_settings_changed)
        self.apply_theme(self._current_palette)
        self._sync_from_settings(self._settings_manager.settings)

    @property
    def current_palette(self) -> ThemePalette:
        """Return the active ``ThemePalette`` applied to the dialog."""
        return self._current_palette

    @property
    def tab_widget(self) -> QTabWidget:
        """Return the top-level QTabWidget (General, Keybinds, About)."""
        return self._tab_widget

    @property
    def general_tab(self) -> QWidget:
        """Return the General / Appearance tab widget."""
        return self._general_tab

    @property
    def keybinds_tab(self) -> KeybindsTab:
        """Return the read-only Keybinds reference tab widget."""
        return self._keybinds_tab

    @property
    def about_tab(self) -> AboutTab:
        """Return the offline About / License / Deployment / PIPA tab widget."""
        return self._about_tab

    @property
    def theme_value_label(self) -> QLabel:
        """Return the label showing the persisted Theme preference."""
        return self._theme_value_label

    @property
    def toolbar_size_value_label(self) -> QLabel:
        """Return the label showing the persisted Toolbar Size preference."""
        return self._toolbar_size_value_label

    @property
    def theme_buttons(self) -> dict[ThemeMode, QPushButton]:
        """Return the Dark / Light segmented toggle buttons."""
        return dict(self._theme_buttons)

    @property
    def toolbar_size_buttons(self) -> dict[ToolbarSize, QPushButton]:
        """Return the Toolbar Size segmented selector buttons (4 presets + Custom)."""
        return dict(self._toolbar_size_buttons)

    @property
    def toolbar_size_slider(self) -> QSlider:
        """Return the smooth 50%–250% custom toolbar scale slider."""
        return self._toolbar_size_slider

    @property
    def toolbar_scale_percent_label(self) -> QLabel:
        """Return the live percentage readout label next to the scale slider."""
        return self._toolbar_scale_percent_label

    @property
    def size_clamp_note_label(self) -> QLabel:
        """Return the inline note shown when effective size steps down below requested."""
        return self._size_clamp_note_label

    @property
    def reset_defaults_button(self) -> QPushButton:
        """Return the 'Reset to Defaults' button."""
        return self._reset_defaults_button

    @property
    def reset_feedback_label(self) -> QLabel:
        """Return the subtle feedback label shown after resetting defaults."""
        return self._reset_feedback_label

    @property
    def version_footer_label(self) -> QLabel:
        """Return the compact version QLabel in the bottom-left footer."""
        return self._version_footer_label

    @property
    def close_button(self) -> QPushButton:
        """Return the Close button in the bottom-right footer."""
        return self._close_button

    def apply_theme(self, palette: ThemePalette) -> None:
        """Apply ``palette`` to this dialog and its About tab (ADR 7)."""
        self._current_palette = palette
        self.setStyleSheet(build_dialog_stylesheet(palette))
        self._about_tab.apply_theme(palette)

    def set_effective_toolbar_size(
        self,
        requested: ToolbarSize,
        effective: ToolbarSize,
        *,
        requested_scale_percent: int | None = None,
        effective_scale_percent: int | None = None,
    ) -> None:
        """Update the effective-size clamping hint inside the Appearance card (ADR 8)."""
        self._effective_toolbar_size = effective
        if requested_scale_percent is not None:
            self._requested_scale_percent = requested_scale_percent
        if effective_scale_percent is not None:
            self._effective_scale_percent = effective_scale_percent
        self._sync_size_clamp_note(
            requested,
            effective,
            requested_scale_percent=self._requested_scale_percent,
            effective_scale_percent=self._effective_scale_percent,
        )

    def _build_general_tab(self) -> QWidget:
        """Build the General / Appearance tab with live theme and toolbar-size controls."""
        page: QWidget = QWidget(self)
        layout: QVBoxLayout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        # Appearance card (ADRs 7 & 8)
        appearance_card: QFrame = QFrame(page)
        appearance_card.setObjectName("settingsCard")
        appearance_layout: QVBoxLayout = QVBoxLayout(appearance_card)
        appearance_layout.setContentsMargins(14, 12, 14, 12)
        appearance_layout.setSpacing(10)

        appearance_title: QLabel = QLabel("Appearance", appearance_card)
        appearance_title.setObjectName("sectionTitleLabel")
        appearance_layout.addWidget(appearance_title)

        appearance_desc: QLabel = QLabel(
            "Preferences are saved locally in settings.json and apply "
            "immediately without restarting OSPR or altering canvas annotations.",
            appearance_card,
        )
        appearance_desc.setObjectName("mutedLabel")
        appearance_desc.setWordWrap(True)
        appearance_layout.addWidget(appearance_desc)

        grid: QGridLayout = QGridLayout()
        grid.setContentsMargins(0, 4, 0, 2)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)

        # Theme row (binary Dark / Light segmented toggle)
        theme_label: QLabel = QLabel("Theme:", appearance_card)
        theme_label.setObjectName("fieldLabel")

        theme_row: QHBoxLayout = QHBoxLayout()
        theme_row.setContentsMargins(0, 0, 0, 0)
        theme_row.setSpacing(6)

        self._theme_button_group: QButtonGroup = QButtonGroup(appearance_card)
        self._theme_button_group.setExclusive(True)
        self._theme_buttons: dict[ThemeMode, QPushButton] = {}
        for mode in (ThemeMode.DARK, ThemeMode.LIGHT):
            button: QPushButton = QPushButton(_THEME_LABELS[mode], appearance_card)
            button.setObjectName("segmentedButton")
            button.setCheckable(True)
            button.setAccessibleName(f"{_THEME_LABELS[mode]} Theme")
            button.setToolTip(f"Switch OSPR chrome to {_THEME_LABELS[mode]} mode")
            button.clicked.connect(
                lambda _checked, target=mode: self._on_theme_selected(target)
            )
            self._theme_button_group.addButton(button)
            self._theme_buttons[mode] = button
            theme_row.addWidget(button)

        theme_row.addStretch(1)
        self._theme_value_label: QLabel = QLabel("", appearance_card)
        self._theme_value_label.setObjectName("valuePill")
        self._theme_value_label.setAccessibleName("Active Theme")
        self._theme_value_label.setMinimumWidth(64)
        self._theme_value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        theme_row.addWidget(self._theme_value_label)

        # Toolbar Size row (4 presets + Custom segmented selector)
        size_label: QLabel = QLabel("Toolbar Size:", appearance_card)
        size_label.setObjectName("fieldLabel")

        size_row: QHBoxLayout = QHBoxLayout()
        size_row.setContentsMargins(0, 0, 0, 0)
        size_row.setSpacing(6)

        self._toolbar_size_button_group: QButtonGroup = QButtonGroup(appearance_card)
        self._toolbar_size_button_group.setExclusive(True)
        self._toolbar_size_buttons: dict[ToolbarSize, QPushButton] = {}
        for size in TOOLBAR_SIZE_ALL_OPTIONS:
            short_label: str = TOOLBAR_SIZE_SHORT_LABELS[size]
            full_label: str = (
                f"Custom ({MIN_TOOLBAR_SCALE_PERCENT}%–{MAX_TOOLBAR_SCALE_PERCENT}%)"
                if size is ToolbarSize.CUSTOM
                else TOOLBAR_SIZE_LABELS[size]
            )
            size_button: QPushButton = QPushButton(short_label, appearance_card)
            size_button.setObjectName("segmentedButton")
            size_button.setCheckable(True)
            size_button.setAccessibleName(f"Toolbar Size {full_label}")
            size_button.setToolTip(f"Set floating toolbar size to {full_label}")
            size_button.clicked.connect(
                lambda _checked, target=size: self._on_toolbar_size_selected(target)
            )
            self._toolbar_size_button_group.addButton(size_button)
            self._toolbar_size_buttons[size] = size_button
            size_row.addWidget(size_button)

        size_row.addStretch(1)
        self._toolbar_size_value_label: QLabel = QLabel("", appearance_card)
        self._toolbar_size_value_label.setObjectName("valuePill")
        self._toolbar_size_value_label.setAccessibleName("Active Toolbar Size")
        self._toolbar_size_value_label.setMinimumWidth(124)
        self._toolbar_size_value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        size_row.addWidget(self._toolbar_size_value_label)

        # Smooth Custom Scale slider row (50%–250%)
        slider_label: QLabel = QLabel("Custom Scale:", appearance_card)
        slider_label.setObjectName("fieldLabel")

        slider_row: QHBoxLayout = QHBoxLayout()
        slider_row.setContentsMargins(0, 0, 0, 0)
        slider_row.setSpacing(8)

        min_label: QLabel = QLabel(f"{MIN_TOOLBAR_SCALE_PERCENT}%", appearance_card)
        min_label.setObjectName("mutedLabel")

        self._toolbar_size_slider: QSlider = QSlider(
            Qt.Orientation.Horizontal,
            appearance_card,
        )
        self._toolbar_size_slider.setRange(
            MIN_TOOLBAR_SCALE_PERCENT,
            MAX_TOOLBAR_SCALE_PERCENT,
        )
        self._toolbar_size_slider.setSingleStep(1)
        self._toolbar_size_slider.setPageStep(5)
        self._toolbar_size_slider.setTickInterval(25)
        self._toolbar_size_slider.setTickPosition(QSlider.TickPosition.TicksBelow)
        self._toolbar_size_slider.setTracking(True)
        self._toolbar_size_slider.setAccessibleName("Custom Toolbar Size Percentage")
        self._toolbar_size_slider.setToolTip(
            "Drag to scale the floating toolbar smoothly from "
            f"{MIN_TOOLBAR_SCALE_PERCENT}% to {MAX_TOOLBAR_SCALE_PERCENT}%"
        )
        self._toolbar_size_slider.valueChanged.connect(
            self._on_toolbar_scale_slider_changed
        )

        max_label: QLabel = QLabel(f"{MAX_TOOLBAR_SCALE_PERCENT}%", appearance_card)
        max_label.setObjectName("mutedLabel")

        self._toolbar_scale_percent_label: QLabel = QLabel("", appearance_card)
        self._toolbar_scale_percent_label.setObjectName("valuePill")
        self._toolbar_scale_percent_label.setMinimumWidth(52)
        self._toolbar_scale_percent_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        slider_row.addWidget(min_label)
        slider_row.addWidget(self._toolbar_size_slider, 1)
        slider_row.addWidget(max_label)
        slider_row.addWidget(self._toolbar_scale_percent_label)

        grid.addWidget(theme_label, 0, 0)
        grid.addLayout(theme_row, 0, 1)
        grid.addWidget(size_label, 1, 0)
        grid.addLayout(size_row, 1, 1)
        grid.addWidget(slider_label, 2, 0)
        grid.addLayout(slider_row, 2, 1)
        appearance_layout.addLayout(grid)

        self._size_clamp_note_label: QLabel = QLabel("", appearance_card)
        self._size_clamp_note_label.setObjectName("warningLabel")
        self._size_clamp_note_label.setWordWrap(True)
        self._size_clamp_note_label.setVisible(False)
        appearance_layout.addWidget(self._size_clamp_note_label)

        size_hint_note: QLabel = QLabel(
            "Theme changes affect UI chrome and HUD pills only—original blue toolbar "
            "icons and annotation ink stay unchanged. Toolbar scaling spans "
            f"{MIN_TOOLBAR_SCALE_PERCENT}%–{MAX_TOOLBAR_SCALE_PERCENT}% and "
            "automatically clamps to fit your display so every button stays reachable.",
            appearance_card,
        )
        size_hint_note.setObjectName("mutedLabel")
        size_hint_note.setWordWrap(True)
        appearance_layout.addWidget(size_hint_note)
        layout.addWidget(appearance_card)

        # Local persistence & Reset card
        storage_card: QFrame = QFrame(page)
        storage_card.setObjectName("settingsCard")
        storage_layout: QVBoxLayout = QVBoxLayout(storage_card)
        storage_layout.setContentsMargins(14, 12, 14, 12)
        storage_layout.setSpacing(8)

        storage_title: QLabel = QLabel("Configuration & Defaults", storage_card)
        storage_title.setObjectName("sectionTitleLabel")
        storage_layout.addWidget(storage_title)

        config_text: str = (
            str(self._settings_manager.config_path)
            if self._settings_manager.config_path is not None
            else format_config_dir_display(None)
        )
        config_label: QLabel = QLabel(
            f"Settings file: {config_text}",
            storage_card,
        )
        config_label.setObjectName("mutedLabel")
        config_label.setWordWrap(True)
        config_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        storage_layout.addWidget(config_label)

        reset_row: QHBoxLayout = QHBoxLayout()
        reset_row.setContentsMargins(0, 4, 0, 0)
        reset_row.setSpacing(10)

        self._reset_defaults_button: QPushButton = QPushButton(
            "Reset to Defaults",
            storage_card,
        )
        self._reset_defaults_button.setObjectName("dangerButton")
        self._reset_defaults_button.setAccessibleName("Reset to Defaults")
        self._reset_defaults_button.setToolTip(
            "Restore default application preferences in settings.json"
        )
        self._reset_defaults_button.clicked.connect(self._on_reset_defaults_clicked)

        self._reset_feedback_label: QLabel = QLabel("", storage_card)
        self._reset_feedback_label.setObjectName("statusFeedbackLabel")
        self._reset_feedback_label.setVisible(False)

        reset_row.addWidget(self._reset_defaults_button)
        reset_row.addWidget(self._reset_feedback_label)
        reset_row.addStretch(1)
        storage_layout.addLayout(reset_row)

        reset_hint: QLabel = QLabel(
            "Restores preferences in settings.json to defaults (Dark theme, "
            "Medium toolbar size, F1–F8 global hotkeys). Canvas strokes, "
            "Undo/Redo history, and saved preset slots are preserved.",
            storage_card,
        )
        reset_hint.setObjectName("mutedLabel")
        reset_hint.setWordWrap(True)
        storage_layout.addWidget(reset_hint)

        layout.addWidget(storage_card)
        layout.addStretch(1)
        return page

    def _sync_size_clamp_note(
        self,
        requested: ToolbarSize,
        effective: ToolbarSize | None,
        *,
        requested_scale_percent: int | None = None,
        effective_scale_percent: int | None = None,
    ) -> None:
        """Show a subtle note whenever effective size/scale clamps below requested."""
        if (
            requested is ToolbarSize.CUSTOM
            and requested_scale_percent is not None
            and effective_scale_percent is not None
            and effective_scale_percent < requested_scale_percent
        ):
            self._size_clamp_note_label.setText(
                f"Currently displaying at {effective_scale_percent}% to fit "
                f"this screen's dimensions. Your requested Custom "
                f"({requested_scale_percent}%) preference is saved and will restore "
                "automatically on a larger display."
            )
            self._size_clamp_note_label.setVisible(True)
            return

        if effective is not None and is_toolbar_size_smaller(effective, requested):
            self._size_clamp_note_label.setText(
                f"Currently displaying at {TOOLBAR_SIZE_LABELS[effective]} to fit "
                f"this screen's dimensions. Your requested "
                f"{TOOLBAR_SIZE_LABELS[requested]} preference is saved and will "
                "restore automatically on a larger display."
            )
            self._size_clamp_note_label.setVisible(True)
            return

        self._size_clamp_note_label.setText("")
        self._size_clamp_note_label.setVisible(False)

    def _sync_from_settings(self, settings: AppSettings) -> None:
        """Refresh displayed preference controls to match ``settings``."""
        self._theme_value_label.setText(_THEME_LABELS[settings.theme])
        self._toolbar_size_value_label.setText(
            format_toolbar_size_label(
                settings.toolbar_size,
                settings.custom_toolbar_scale_percent,
            )
        )

        slider_percent: int = toolbar_size_to_percent(
            settings.toolbar_size,
            settings.custom_toolbar_scale_percent,
        )
        self._toolbar_scale_percent_label.setText(f"{slider_percent}%")
        if self._toolbar_size_slider.value() != slider_percent:
            self._toolbar_size_slider.blockSignals(True)
            self._toolbar_size_slider.setValue(slider_percent)
            self._toolbar_size_slider.blockSignals(False)

        self._theme_button_group.blockSignals(True)
        for mode, button in self._theme_buttons.items():
            button.setChecked(mode is settings.theme)
        self._theme_button_group.blockSignals(False)

        self._toolbar_size_button_group.blockSignals(True)
        for size, button in self._toolbar_size_buttons.items():
            button.setChecked(size is settings.toolbar_size)
        self._toolbar_size_button_group.blockSignals(False)

        self._sync_size_clamp_note(
            settings.toolbar_size,
            self._effective_toolbar_size,
            requested_scale_percent=self._requested_scale_percent,
            effective_scale_percent=self._effective_scale_percent,
        )
        self._about_tab.sync_diagnostic_logging(settings.diagnostic_logging_enabled)

    def _on_theme_selected(self, mode: ThemeMode) -> None:
        """Persist and broadcast the selected ``ThemeMode`` immediately."""
        self._reset_feedback_label.setVisible(False)
        self._settings_manager.update(theme=mode)

    def _on_toolbar_size_selected(self, size: ToolbarSize) -> None:
        """Persist and broadcast the selected preset or Custom ``ToolbarSize``."""
        self._reset_feedback_label.setVisible(False)
        if size is ToolbarSize.CUSTOM:
            self._settings_manager.update(
                toolbar_size=ToolbarSize.CUSTOM,
                custom_toolbar_scale_percent=clamp_toolbar_scale_percent(
                    self._toolbar_size_slider.value()
                ),
            )
            return
        self._settings_manager.update(toolbar_size=size)

    def _on_toolbar_scale_slider_changed(self, value: int) -> None:
        """Switch to Custom toolbar scale and resize live as the slider moves."""
        clamped: int = clamp_toolbar_scale_percent(value)
        self._reset_feedback_label.setVisible(False)
        self._toolbar_scale_percent_label.setText(f"{clamped}%")
        self._settings_manager.update(
            toolbar_size=ToolbarSize.CUSTOM,
            custom_toolbar_scale_percent=clamped,
        )

    def _on_settings_changed(self, settings: object) -> None:
        """Keep dialog theme and controls synchronized whenever ``SettingsManager`` updates."""
        if not isinstance(settings, AppSettings):
            return
        target_palette: ThemePalette = get_theme_palette(settings.theme)
        if target_palette != self._current_palette:
            self.apply_theme(target_palette)
        self._sync_from_settings(settings)

    def _on_main_tab_changed(self, _index: int) -> None:
        """Stop keybind recording when switching away from the Keybinds tab."""
        self._keybinds_tab.cancel_recording()

    def set_hotkey_bindings(self, bindings: HotkeyBindings) -> None:
        """Synchronize the Keybinds tab labels with active ``HotkeyBindings``."""
        self._keybinds_tab.set_bindings(bindings)

    def _on_reset_defaults_clicked(self) -> None:
        """Restore default preferences immediately via ``SettingsManager``."""
        self._keybinds_tab.cancel_recording()
        self._settings_manager.reset_to_defaults()
        self._reset_feedback_label.setText("Preferences restored to defaults.")
        self._reset_feedback_label.setVisible(True)

    def hideEvent(self, event: QHideEvent) -> None:
        """Ensure keybind capture always stops when SettingsDialog is hidden."""
        self._keybinds_tab.cancel_recording()
        super().hideEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Ensure keybind capture always stops when SettingsDialog closes."""
        self._keybinds_tab.cancel_recording()
        super().closeEvent(event)
