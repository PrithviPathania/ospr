"""Modeless single-instance SettingsDialog for OSPR (ADRs 5 & 6)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ospr.hotkeys.global_hotkey_listener import HotkeyBindings
from ospr.settings.about_info import (
    APP_NAME,
    format_config_dir_display,
    format_version_label,
)
from ospr.settings.about_tab import AboutTab
from ospr.settings.keybinds_tab import KeybindsTab
from ospr.settings.manager import SettingsManager
from ospr.settings.models import AppSettings, ThemeMode, ToolbarSize

_THEME_LABELS: dict[ThemeMode, str] = {
    ThemeMode.DARK: "Dark",
    ThemeMode.LIGHT: "Light",
}

_TOOLBAR_SIZE_LABELS: dict[ToolbarSize, str] = {
    ToolbarSize.SMALL: "Small (0.75×)",
    ToolbarSize.MEDIUM: "Medium (1.0×)",
    ToolbarSize.LARGE: "Large (1.25×)",
    ToolbarSize.EXTRA_LARGE: "Extra Large (1.5×)",
}

_SETTINGS_DIALOG_STYLESHEET: str = """
QDialog#osprSettingsDialog {
    background-color: #161822;
    color: #f3f4f6;
}
QTabWidget::pane {
    border: 1px solid rgba(255, 255, 255, 28);
    border-radius: 8px;
    background-color: #1c1f2b;
    top: -1px;
}
QTabBar::tab {
    background-color: #161822;
    color: #9ca3af;
    border: 1px solid rgba(255, 255, 255, 24);
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 7px 14px;
    margin-right: 4px;
    font-size: 12px;
    font-weight: 600;
}
QTabBar::tab:hover {
    color: #e5e7eb;
    background-color: #232736;
}
QTabBar::tab:selected {
    background-color: #1c1f2b;
    color: #ffffff;
    border-color: rgba(96, 165, 250, 140);
}
QTabWidget#aboutSubTabs::pane {
    background-color: #161822;
    border: 1px solid rgba(255, 255, 255, 22);
    border-radius: 6px;
}
QTabWidget#aboutSubTabs > QTabBar::tab {
    padding: 5px 11px;
    font-size: 11px;
}
QFrame#settingsCard {
    background-color: #232736;
    border: 1px solid rgba(255, 255, 255, 26);
    border-radius: 8px;
}
QFrame#settingsNoticeBox {
    background-color: #1f2536;
    border: 1px solid rgba(96, 165, 250, 75);
    border-radius: 6px;
}
QFrame#logoBadge {
    background-color: #161822;
    border: 1px solid rgba(147, 197, 253, 85);
    border-radius: 12px;
}
QFrame#settingsDivider {
    background-color: rgba(255, 255, 255, 24);
    border: none;
}
QLabel {
    color: #f3f4f6;
    font-size: 12px;
    background: transparent;
}
QLabel#sectionTitleLabel {
    color: #f8fafc;
    font-size: 13px;
    font-weight: 700;
}
QLabel#aboutTitleLabel {
    color: #f8fafc;
    font-size: 15px;
    font-weight: 700;
}
QLabel#mutedLabel {
    color: #9ca3af;
    font-size: 11px;
}
QLabel#fieldLabel {
    color: #cbd5e1;
    font-size: 12px;
    font-weight: 600;
}
QLabel#valuePill {
    background-color: #161822;
    color: #e2e8f0;
    border: 1px solid rgba(255, 255, 255, 32);
    border-radius: 5px;
    padding: 3px 10px;
    font-size: 12px;
    font-weight: 600;
}
QLabel#versionPill {
    background-color: rgba(37, 99, 235, 190);
    color: #ffffff;
    border: 1px solid #60a5fa;
    border-radius: 5px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}
QLabel#settingsNoticeLabel {
    background-color: #232736;
    color: #cbd5e1;
    border: 1px solid rgba(96, 165, 250, 70);
    border-radius: 6px;
    padding: 8px 10px;
    font-size: 11px;
}
QLabel#tableHeaderLabel {
    color: #94a3b8;
    font-size: 11px;
    font-weight: 700;
}
QLabel#keybindBadge {
    background-color: #161822;
    color: #93c5fd;
    border: 1px solid rgba(147, 197, 253, 95);
    border-radius: 5px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}
QLabel#keybindScopeLabel {
    color: #cbd5e1;
    font-size: 11px;
    font-weight: 600;
}
QLabel#keybindActionLabel {
    color: #e5e7eb;
    font-size: 11px;
}
QLabel#statusFeedbackLabel {
    color: #86efac;
    font-size: 11px;
    font-weight: 600;
}
QLabel#footerVersionLabel {
    color: #9ca3af;
    font-size: 11px;
    font-weight: 600;
}
QLineEdit {
    background-color: #161822;
    color: #e2e8f0;
    border: 1px solid rgba(255, 255, 255, 30);
    border-radius: 5px;
    padding: 4px 8px;
    font-size: 11px;
}
QPlainTextEdit {
    background-color: #12141d;
    color: #e2e8f0;
    border: 1px solid rgba(255, 255, 255, 24);
    border-radius: 6px;
    padding: 6px;
}
QScrollArea#keybindsScrollArea, QWidget#keybindsContent {
    background: transparent;
}
QPushButton#primaryButton {
    background-color: #2563eb;
    color: #ffffff;
    border: 1px solid #60a5fa;
    border-radius: 6px;
    padding: 6px 16px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#primaryButton:hover {
    background-color: #1d4ed8;
}
QPushButton#secondaryButton {
    background-color: #2d3346;
    color: #f3f4f6;
    border: 1px solid rgba(255, 255, 255, 36);
    border-radius: 6px;
    padding: 5px 12px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton#secondaryButton:hover {
    background-color: #394058;
    border-color: rgba(255, 255, 255, 70);
}
QPushButton#secondaryButton:disabled {
    background-color: rgba(45, 51, 70, 110);
    color: rgba(243, 244, 246, 90);
    border-color: rgba(255, 255, 255, 16);
}
QPushButton#dangerButton {
    background-color: rgba(185, 28, 28, 190);
    color: #ffffff;
    border: 1px solid rgba(248, 113, 113, 150);
    border-radius: 6px;
    padding: 6px 14px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#dangerButton:hover {
    background-color: rgba(220, 38, 38, 220);
}
QScrollBar:vertical {
    background: #161822;
    width: 10px;
    margin: 2px;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: #394058;
    min-height: 24px;
    border-radius: 5px;
}
QScrollBar::handle:vertical:hover {
    background: #4b5574;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
"""


class SettingsDialog(QDialog):
    """Modeless, instant-apply Settings dialog hosting General, Keybinds, and About.

    Subscribes to ``SettingsManager.settings_changed`` to stay synchronized with
    programmatic updates and resets. Stays on top of the overlay in Standby mode.
    """

    def __init__(
        self,
        settings_manager: SettingsManager,
        hotkey_bindings: HotkeyBindings | None = None,
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the modeless Settings dialog.

        Args:
            settings_manager: Shared ``SettingsManager`` coordinating persistence.
            hotkey_bindings: Optional ``HotkeyBindings`` shown on the Keybinds tab.
            parent: Optional parent widget.
        """
        super().__init__(parent)
        self._settings_manager: SettingsManager = settings_manager

        self.setObjectName("osprSettingsDialog")
        self.setWindowTitle("OSPR Settings")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        # Overlay and toolbar use Qt.WindowType.Tool (excluded from Qt's
        # quitOnLastWindowClosed count), so closing this Dialog would otherwise
        # emit lastWindowClosed and terminate the entire OSPR process.
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setModal(False)
        self.setMinimumSize(640, 520)
        self.resize(680, 560)
        self.setStyleSheet(_SETTINGS_DIALOG_STYLESHEET)

        root_layout: QVBoxLayout = QVBoxLayout(self)
        root_layout.setContentsMargins(14, 14, 14, 12)
        root_layout.setSpacing(10)

        self._tab_widget: QTabWidget = QTabWidget(self)
        self._tab_widget.setObjectName("settingsMainTabs")

        self._general_tab: QWidget = self._build_general_tab()
        self._keybinds_tab: KeybindsTab = KeybindsTab(
            hotkey_bindings=hotkey_bindings,
            parent=self,
        )
        self._about_tab: AboutTab = AboutTab(
            config_dir=self._settings_manager.config_dir,
            parent=self,
        )

        self._tab_widget.addTab(self._general_tab, "General")
        self._tab_widget.addTab(self._keybinds_tab, "Keybinds")
        self._tab_widget.addTab(self._about_tab, "About")
        root_layout.addWidget(self._tab_widget, 1)

        footer_layout: QHBoxLayout = QHBoxLayout()
        footer_layout.setContentsMargins(2, 2, 2, 0)
        footer_layout.setSpacing(8)

        self._version_footer_label: QLabel = QLabel(
            f"{APP_NAME} {format_version_label()}",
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

        self._settings_manager.settings_changed.connect(self._on_settings_changed)
        self._sync_from_settings(self._settings_manager.settings)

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

    def _build_general_tab(self) -> QWidget:
        """Build the General / Appearance tab with synced settings and Reset to Defaults."""
        page: QWidget = QWidget(self)
        layout: QVBoxLayout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        # Appearance card (persisted settings foundation ready for ADRs 7 & 8)
        appearance_card: QFrame = QFrame(page)
        appearance_card.setObjectName("settingsCard")
        appearance_layout: QVBoxLayout = QVBoxLayout(appearance_card)
        appearance_layout.setContentsMargins(14, 12, 14, 12)
        appearance_layout.setSpacing(8)

        appearance_title: QLabel = QLabel("Appearance", appearance_card)
        appearance_title.setObjectName("sectionTitleLabel")
        appearance_layout.addWidget(appearance_title)

        appearance_desc: QLabel = QLabel(
            "Preferences are persisted locally in settings.json and apply "
            "immediately without restarting OSPR.",
            appearance_card,
        )
        appearance_desc.setObjectName("mutedLabel")
        appearance_desc.setWordWrap(True)
        appearance_layout.addWidget(appearance_desc)

        grid: QGridLayout = QGridLayout()
        grid.setContentsMargins(0, 4, 0, 2)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)

        theme_label: QLabel = QLabel("Theme:", appearance_card)
        theme_label.setObjectName("fieldLabel")
        self._theme_value_label: QLabel = QLabel("", appearance_card)
        self._theme_value_label.setObjectName("valuePill")

        size_label: QLabel = QLabel("Toolbar Size:", appearance_card)
        size_label.setObjectName("fieldLabel")
        self._toolbar_size_value_label: QLabel = QLabel("", appearance_card)
        self._toolbar_size_value_label.setObjectName("valuePill")

        grid.addWidget(theme_label, 0, 0)
        grid.addWidget(self._theme_value_label, 0, 1, Qt.AlignmentFlag.AlignLeft)
        grid.addWidget(size_label, 1, 0)
        grid.addWidget(self._toolbar_size_value_label, 1, 1, Qt.AlignmentFlag.AlignLeft)
        appearance_layout.addLayout(grid)

        roadmap_note: QLabel = QLabel(
            "Interactive Dark/Light theme switching (ADR 7) and toolbar scaling "
            "(ADR 8) controls will appear here once implemented.",
            appearance_card,
        )
        roadmap_note.setObjectName("mutedLabel")
        roadmap_note.setWordWrap(True)
        appearance_layout.addWidget(roadmap_note)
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
            "Restores preferences in settings.json to defaults. Canvas strokes, "
            "Undo/Redo history, and any other files in the config folder are preserved.",
            storage_card,
        )
        reset_hint.setObjectName("mutedLabel")
        reset_hint.setWordWrap(True)
        storage_layout.addWidget(reset_hint)

        layout.addWidget(storage_card)
        layout.addStretch(1)
        return page

    def _sync_from_settings(self, settings: AppSettings) -> None:
        """Refresh displayed preference controls to match ``settings``."""
        self._theme_value_label.setText(_THEME_LABELS[settings.theme])
        self._toolbar_size_value_label.setText(
            _TOOLBAR_SIZE_LABELS[settings.toolbar_size]
        )

    def _on_settings_changed(self, settings: object) -> None:
        """Keep dialog controls synchronized whenever ``SettingsManager`` updates."""
        if isinstance(settings, AppSettings):
            self._sync_from_settings(settings)

    def _on_reset_defaults_clicked(self) -> None:
        """Restore default preferences immediately via ``SettingsManager``."""
        self._settings_manager.reset_to_defaults()
        self._reset_feedback_label.setText("Preferences restored to defaults.")
        self._reset_feedback_label.setVisible(True)
