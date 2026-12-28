"""Semantic ThemePalette definitions and scoped QSS builders for OSPR (ADR 7)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ospr.settings.models import ThemeMode
from ospr.settings.toolbar_size import ToolbarMetrics

_HEX_COLOR_RE: re.Pattern[str] = re.compile(r"^#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")
_RGBA_COLOR_RE: re.Pattern[str] = re.compile(
    r"^rgba\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)$"
)
_RGB_COLOR_RE: re.Pattern[str] = re.compile(
    r"^rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)$"
)


def parse_css_color_rgba(color: str) -> tuple[int, int, int, int]:
    """Parse ``#RRGGBB``, ``#RGB``, ``rgb(r,g,b)``, or QSS ``rgba(r,g,b,a)`` into bytes.

    Qt QSS treats integer alpha in ``rgba(r, g, b, a)`` as ``0..255``.
    """
    raw: str = color.strip()
    hex_match = _HEX_COLOR_RE.match(raw)
    if hex_match is not None:
        digits: str = hex_match.group(1)
        if len(digits) == 3:
            digits = "".join(ch * 2 for ch in digits)
        return (
            int(digits[0:2], 16),
            int(digits[2:4], 16),
            int(digits[4:6], 16),
            255,
        )

    rgba_match = _RGBA_COLOR_RE.match(raw)
    if rgba_match is not None:
        red, green, blue, alpha = (int(group) for group in rgba_match.groups())
        if all(0 <= ch <= 255 for ch in (red, green, blue, alpha)):
            return (red, green, blue, alpha)
        raise ValueError(f"RGBA channel out of 0..255 range: {color!r}")

    rgb_match = _RGB_COLOR_RE.match(raw)
    if rgb_match is not None:
        red, green, blue = (int(group) for group in rgb_match.groups())
        if all(0 <= ch <= 255 for ch in (red, green, blue)):
            return (red, green, blue, 255)
        raise ValueError(f"RGB channel out of 0..255 range: {color!r}")

    raise ValueError(f"Unsupported CSS/QSS color format: {color!r}")


@dataclass(frozen=True, slots=True)
class ThemePalette:
    """Centralized semantic color tokens for all OSPR UI chrome (never canvas ink)."""

    mode: ThemeMode

    # Toolbar buttons
    button_bg: str
    button_text: str
    button_border: str
    button_hover_bg: str
    button_hover_border: str
    button_checked_bg: str
    button_checked_hover_bg: str
    button_checked_text: str
    button_checked_border: str
    button_checked_hover_border: str
    button_disabled_bg: str
    button_disabled_text: str
    button_disabled_border: str

    # Standby / Pointer button (neutral slate highlight distinct from blue tools)
    standby_checked_bg: str
    standby_checked_hover_bg: str
    standby_checked_text: str
    standby_checked_border: str
    standby_checked_hover_border: str

    # Hide All Markings toggle button (purple when all markings are hidden)
    hide_all_checked_bg: str
    hide_all_checked_hover_bg: str
    hide_all_checked_text: str
    hide_all_checked_border: str
    hide_all_checked_hover_border: str

    # Drag handle & separators
    handle_bg: str
    handle_text: str
    handle_border: str
    separator_color: str

    # Dialogs & panels (SettingsDialog, future PresetsPanelWindow, AboutTab)
    dialog_bg: str
    dialog_surface: str
    dialog_card_bg: str
    dialog_notice_bg: str
    dialog_notice_border: str
    dialog_warning_bg: str
    dialog_warning_text: str
    dialog_warning_border: str
    dialog_text: str
    dialog_text_strong: str
    dialog_text_secondary: str
    dialog_text_muted: str
    dialog_table_header: str
    dialog_border: str
    dialog_input_bg: str
    dialog_accent: str
    dialog_accent_hover: str
    dialog_accent_border: str
    dialog_accent_text: str
    dialog_link: str
    dialog_badge_text: str
    dialog_badge_border: str
    dialog_secondary_bg: str
    dialog_secondary_hover_bg: str
    dialog_secondary_text: str
    dialog_secondary_border: str
    dialog_danger_bg: str
    dialog_danger_hover_bg: str
    dialog_danger_text: str
    dialog_danger_border: str
    dialog_success_text: str
    dialog_scrollbar_bg: str
    dialog_scrollbar_handle: str
    dialog_scrollbar_handle_hover: str
    dialog_checkbox_border: str
    dialog_checkbox_bg: str

    # Tooltips
    tooltip_bg: str
    tooltip_text: str
    tooltip_border: str

    # Overlay HUD pills (RulerTool measurement pill & Crosshair zoom badge)
    hud_bg: str
    hud_text: str
    hud_border: str

    # Right-click flyout popups (ToolContextPopup & SectionEraserPopup)
    popup_bg: str
    popup_border: str
    popup_text: str
    popup_muted_text: str
    popup_accent: str
    popup_draw_accent: str
    popup_ruler_accent: str
    popup_eraser_accent: str
    popup_divider: str
    popup_slider_groove: str
    popup_slider_handle_bg: str
    popup_slider_handle_hover_bg: str
    popup_checkbox_border: str
    popup_checkbox_bg: str

    # Brand mark tint (OSPR LOGO.svg inside About tab)
    logo_tint: str


DARK_PALETTE: ThemePalette = ThemePalette(
    mode=ThemeMode.DARK,
    # Toolbar buttons
    button_bg="rgba(30, 30, 35, 232)",
    button_text="#e2e8f0",
    button_border="rgba(255, 255, 255, 48)",
    button_hover_bg="rgba(50, 50, 62, 242)",
    button_hover_border="rgba(255, 255, 255, 96)",
    button_checked_bg="#2563eb",
    button_checked_hover_bg="#1d4ed8",
    button_checked_text="#ffffff",
    button_checked_border="#60a5fa",
    button_checked_hover_border="#93c5fd",
    button_disabled_bg="rgba(20, 20, 25, 118)",
    button_disabled_text="rgba(203, 213, 225, 95)",
    button_disabled_border="rgba(255, 255, 255, 18)",
    # Standby / Pointer button
    standby_checked_bg="rgba(71, 85, 105, 240)",
    standby_checked_hover_bg="rgba(82, 98, 120, 245)",
    standby_checked_text="#f8fafc",
    standby_checked_border="#94a3b8",
    standby_checked_hover_border="#cbd5e1",
    # Hide All Markings button
    hide_all_checked_bg="rgba(124, 58, 237, 235)",
    hide_all_checked_hover_bg="rgba(109, 40, 217, 242)",
    hide_all_checked_text="#ffffff",
    hide_all_checked_border="#c4b5fd",
    hide_all_checked_hover_border="#ddd6fe",
    # Drag handle & separators
    handle_bg="rgba(30, 30, 35, 216)",
    handle_text="#cbd5e1",
    handle_border="rgba(255, 255, 255, 42)",
    separator_color="rgba(255, 255, 255, 45)",
    # Dialogs & panels
    dialog_bg="#161822",
    dialog_surface="#1c1f2b",
    dialog_card_bg="#232736",
    dialog_notice_bg="#1f2536",
    dialog_notice_border="rgba(96, 165, 250, 90)",
    dialog_warning_bg="rgba(180, 83, 9, 58)",
    dialog_warning_text="#fcd34d",
    dialog_warning_border="rgba(251, 191, 36, 120)",
    dialog_text="#f3f4f6",
    dialog_text_strong="#f8fafc",
    dialog_text_secondary="#cbd5e1",
    dialog_text_muted="#9ca3af",
    dialog_table_header="#94a3b8",
    dialog_border="rgba(255, 255, 255, 36)",
    dialog_input_bg="#12141d",
    dialog_accent="#2563eb",
    dialog_accent_hover="#1d4ed8",
    dialog_accent_border="#60a5fa",
    dialog_accent_text="#ffffff",
    dialog_link="#60a5fa",
    dialog_badge_text="#93c5fd",
    dialog_badge_border="rgba(147, 197, 253, 110)",
    dialog_secondary_bg="#2d3346",
    dialog_secondary_hover_bg="#394058",
    dialog_secondary_text="#f3f4f6",
    dialog_secondary_border="rgba(255, 255, 255, 48)",
    dialog_danger_bg="rgba(185, 28, 28, 210)",
    dialog_danger_hover_bg="rgba(220, 38, 38, 235)",
    dialog_danger_text="#ffffff",
    dialog_danger_border="rgba(248, 113, 113, 165)",
    dialog_success_text="#86efac",
    dialog_scrollbar_bg="#161822",
    dialog_scrollbar_handle="#394058",
    dialog_scrollbar_handle_hover="#4b5574",
    dialog_checkbox_border="rgba(255, 255, 255, 95)",
    dialog_checkbox_bg="rgba(255, 255, 255, 16)",
    # Tooltips
    tooltip_bg="#111827",
    tooltip_text="#f9fafb",
    tooltip_border="rgba(255, 255, 255, 65)",
    # Overlay HUD pills
    hud_bg="rgba(17, 24, 39, 228)",
    hud_text="#f9fafb",
    hud_border="rgba(168, 85, 247, 200)",
    # Right-click flyout popups
    popup_bg="rgba(24, 24, 30, 244)",
    popup_border="rgba(255, 255, 255, 50)",
    popup_text="#f3f4f6",
    popup_muted_text="#9ca3af",
    popup_accent="#a855f7",
    popup_draw_accent="#ef4444",
    popup_ruler_accent="#0ea5e9",
    popup_eraser_accent="#f59e0b",
    popup_divider="rgba(255, 255, 255, 34)",
    popup_slider_groove="rgba(255, 255, 255, 42)",
    popup_slider_handle_bg="#ffffff",
    popup_slider_handle_hover_bg="#f5f3ff",
    popup_checkbox_border="rgba(255, 255, 255, 100)",
    popup_checkbox_bg="rgba(255, 255, 255, 18)",
    # Brand mark tint
    logo_tint="#93c5fd",
)

LIGHT_PALETTE: ThemePalette = ThemePalette(
    mode=ThemeMode.LIGHT,
    # Toolbar buttons: soft translucent slate-white with crisp dark border so the
    # frameless toolbar remains sharply visible even over pure-white windows.
    button_bg="rgba(248, 250, 252, 242)",
    button_text="#0f172a",
    button_border="rgba(15, 23, 42, 120)",
    button_hover_bg="rgba(226, 232, 240, 248)",
    button_hover_border="rgba(15, 23, 42, 155)",
    button_checked_bg="#2563eb",
    button_checked_hover_bg="#1d4ed8",
    button_checked_text="#ffffff",
    button_checked_border="#1e40af",
    button_checked_hover_border="#1e3a8a",
    button_disabled_bg="rgba(241, 245, 249, 212)",
    button_disabled_text="rgba(100, 116, 139, 150)",
    button_disabled_border="rgba(15, 23, 42, 62)",
    # Standby / Pointer button
    standby_checked_bg="#334155",
    standby_checked_hover_bg="#1e293b",
    standby_checked_text="#ffffff",
    standby_checked_border="#0f172a",
    standby_checked_hover_border="#020617",
    # Hide All Markings button
    hide_all_checked_bg="#6d28d9",
    hide_all_checked_hover_bg="#5b21b6",
    hide_all_checked_text="#ffffff",
    hide_all_checked_border="#4c1d95",
    hide_all_checked_hover_border="#3b0764",
    # Drag handle & separators
    handle_bg="rgba(241, 245, 249, 238)",
    handle_text="#334155",
    handle_border="rgba(15, 23, 42, 120)",
    separator_color="rgba(15, 23, 42, 108)",
    # Dialogs & panels
    dialog_bg="#f1f5f9",
    dialog_surface="#ffffff",
    dialog_card_bg="#f8fafc",
    dialog_notice_bg="#eff6ff",
    dialog_notice_border="#93c5fd",
    dialog_warning_bg="#fef3c7",
    dialog_warning_text="#92400e",
    dialog_warning_border="#d97706",
    dialog_text="#0f172a",
    dialog_text_strong="#020617",
    dialog_text_secondary="#334155",
    dialog_text_muted="#475569",
    dialog_table_header="#475569",
    dialog_border="rgba(15, 23, 42, 65)",
    dialog_input_bg="#ffffff",
    dialog_accent="#1d4ed8",
    dialog_accent_hover="#1e40af",
    dialog_accent_border="#1e3a8a",
    dialog_accent_text="#ffffff",
    dialog_link="#1d4ed8",
    dialog_badge_text="#1e3a8a",
    dialog_badge_border="rgba(30, 58, 138, 110)",
    dialog_secondary_bg="#e2e8f0",
    dialog_secondary_hover_bg="#cbd5e1",
    dialog_secondary_text="#0f172a",
    dialog_secondary_border="rgba(15, 23, 42, 95)",
    dialog_danger_bg="#b91c1c",
    dialog_danger_hover_bg="#991b1b",
    dialog_danger_text="#ffffff",
    dialog_danger_border="#7f1d1d",
    dialog_success_text="#166534",
    dialog_scrollbar_bg="#e2e8f0",
    dialog_scrollbar_handle="#94a3b8",
    dialog_scrollbar_handle_hover="#64748b",
    dialog_checkbox_border="rgba(15, 23, 42, 135)",
    dialog_checkbox_bg="#ffffff",
    # Tooltips
    tooltip_bg="#f8fafc",
    tooltip_text="#0f172a",
    tooltip_border="rgba(15, 23, 42, 130)",
    # Overlay HUD pills
    hud_bg="rgba(248, 250, 252, 242)",
    hud_text="#0f172a",
    hud_border="rgba(109, 40, 217, 215)",
    # Right-click flyout popups
    popup_bg="rgba(248, 250, 252, 246)",
    popup_border="rgba(15, 23, 42, 120)",
    popup_text="#0f172a",
    popup_muted_text="#475569",
    popup_accent="#7e22ce",
    popup_draw_accent="#dc2626",
    popup_ruler_accent="#0284c7",
    popup_eraser_accent="#d97706",
    popup_divider="rgba(15, 23, 42, 55)",
    popup_slider_groove="rgba(15, 23, 42, 65)",
    popup_slider_handle_bg="#ffffff",
    popup_slider_handle_hover_bg="#f1f5f9",
    popup_checkbox_border="rgba(15, 23, 42, 135)",
    popup_checkbox_bg="#ffffff",
    # Brand mark tint (matches original OSPR LOGO.svg dark navy)
    logo_tint="#1b365d",
)

THEME_PALETTES: dict[ThemeMode, ThemePalette] = {
    ThemeMode.DARK: DARK_PALETTE,
    ThemeMode.LIGHT: LIGHT_PALETTE,
}


def get_theme_palette(mode: ThemeMode) -> ThemePalette:
    """Return the semantic ``ThemePalette`` for ``mode``."""
    return THEME_PALETTES[mode]


def build_toolbar_button_stylesheet(
    palette: ThemePalette,
    metrics: ToolbarMetrics,
) -> str:
    """Compose semantic colors and ``ToolbarMetrics`` into button QSS."""
    return f"""
QPushButton {{
    background-color: {palette.button_bg};
    color: {palette.button_text};
    border: 1px solid {palette.button_border};
    border-radius: {metrics.button_border_radius}px;
    font-size: {metrics.button_font_size}px;
    font-weight: bold;
}}
QPushButton:hover {{
    background-color: {palette.button_hover_bg};
    border-color: {palette.button_hover_border};
}}
QPushButton:checked {{
    background-color: {palette.button_checked_bg};
    color: {palette.button_checked_text};
    border: 1px solid {palette.button_checked_border};
}}
QPushButton:checked:hover {{
    background-color: {palette.button_checked_hover_bg};
    color: {palette.button_checked_text};
    border: 1px solid {palette.button_checked_hover_border};
}}
QPushButton#standbyButton:checked {{
    background-color: {palette.standby_checked_bg};
    color: {palette.standby_checked_text};
    border: 1px solid {palette.standby_checked_border};
}}
QPushButton#standbyButton:checked:hover {{
    background-color: {palette.standby_checked_hover_bg};
    color: {palette.standby_checked_text};
    border: 1px solid {palette.standby_checked_hover_border};
}}
QPushButton#hideAllButton:checked {{
    background-color: {palette.hide_all_checked_bg};
    color: {palette.hide_all_checked_text};
    border: 1px solid {palette.hide_all_checked_border};
}}
QPushButton#hideAllButton:checked:hover {{
    background-color: {palette.hide_all_checked_hover_bg};
    color: {palette.hide_all_checked_text};
    border: 1px solid {palette.hide_all_checked_hover_border};
}}
QPushButton:disabled {{
    background-color: {palette.button_disabled_bg};
    color: {palette.button_disabled_text};
    border: 1px solid {palette.button_disabled_border};
}}
QToolTip {{
    background-color: {palette.tooltip_bg};
    color: {palette.tooltip_text};
    border: 1px solid {palette.tooltip_border};
    border-radius: 4px;
    padding: 4px 6px;
    font-size: 11px;
}}
"""


def build_drag_handle_stylesheet(
    palette: ThemePalette,
    metrics: ToolbarMetrics,
) -> str:
    """Compose semantic colors and ``ToolbarMetrics`` into drag-handle QSS."""
    return f"""
QLabel {{
    background-color: {palette.handle_bg};
    color: {palette.handle_text};
    border: 1px solid {palette.handle_border};
    border-radius: {metrics.handle_border_radius}px;
    font-size: {metrics.handle_font_size}px;
    padding: 0px;
}}
QToolTip {{
    background-color: {palette.tooltip_bg};
    color: {palette.tooltip_text};
    border: 1px solid {palette.tooltip_border};
    border-radius: 4px;
    padding: 4px 6px;
    font-size: 11px;
}}
"""


def build_separator_stylesheet(palette: ThemePalette) -> str:
    """Build QSS for horizontal toolbar separator ``QFrame`` lines."""
    return f"background-color: {palette.separator_color}; border: none;"


def build_dialog_stylesheet(palette: ThemePalette) -> str:
    """Build scoped QSS for ``SettingsDialog`` and panel windows."""
    return f"""
QDialog, QDialog#osprSettingsDialog, QDialog#osprPresetsPanel {{
    background-color: {palette.dialog_bg};
    color: {palette.dialog_text};
}}
QTabWidget::pane {{
    border: 1px solid {palette.dialog_border};
    border-radius: 8px;
    background-color: {palette.dialog_surface};
    top: -1px;
}}
QTabBar::tab {{
    background-color: {palette.dialog_bg};
    color: {palette.dialog_text_muted};
    border: 1px solid {palette.dialog_border};
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 7px 14px;
    margin-right: 4px;
    font-size: 12px;
    font-weight: 600;
}}
QTabBar::tab:hover {{
    color: {palette.dialog_text};
    background-color: {palette.dialog_card_bg};
}}
QTabBar::tab:selected {{
    background-color: {palette.dialog_surface};
    color: {palette.dialog_text_strong};
    border-color: {palette.dialog_accent_border};
}}
QTabWidget#aboutSubTabs::pane {{
    background-color: {palette.dialog_bg};
    border: 1px solid {palette.dialog_border};
    border-radius: 6px;
}}
QTabWidget#aboutSubTabs > QTabBar::tab {{
    padding: 5px 11px;
    font-size: 11px;
}}
QFrame#settingsCard {{
    background-color: {palette.dialog_card_bg};
    border: 1px solid {palette.dialog_border};
    border-radius: 8px;
}}
QFrame#settingsNoticeBox {{
    background-color: {palette.dialog_notice_bg};
    border: 1px solid {palette.dialog_notice_border};
    border-radius: 6px;
}}
QFrame#logoBadge {{
    background-color: {palette.dialog_bg};
    border: 1px solid {palette.dialog_badge_border};
    border-radius: 12px;
}}
QFrame#settingsDivider {{
    background-color: {palette.dialog_border};
    border: none;
}}
QLabel {{
    color: {palette.dialog_text};
    font-size: 12px;
    background: transparent;
}}
QLabel#sectionTitleLabel {{
    color: {palette.dialog_text_strong};
    font-size: 13px;
    font-weight: 700;
}}
QLabel#aboutTitleLabel {{
    color: {palette.dialog_text_strong};
    font-size: 15px;
    font-weight: 700;
}}
QLabel#mutedLabel {{
    color: {palette.dialog_text_muted};
    font-size: 11px;
}}
QLabel#fieldLabel {{
    color: {palette.dialog_text_secondary};
    font-size: 12px;
    font-weight: 600;
}}
QLabel#valuePill {{
    background-color: {palette.dialog_bg};
    color: {palette.dialog_text};
    border: 1px solid {palette.dialog_border};
    border-radius: 5px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
}}
QLabel#versionPill {{
    background-color: {palette.dialog_accent};
    color: {palette.dialog_accent_text};
    border: 1px solid {palette.dialog_accent_border};
    border-radius: 5px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}}
QLabel#settingsNoticeLabel {{
    background-color: {palette.dialog_card_bg};
    color: {palette.dialog_text_secondary};
    border: 1px solid {palette.dialog_notice_border};
    border-radius: 6px;
    padding: 8px 10px;
    font-size: 11px;
}}
QLabel#warningLabel {{
    background-color: {palette.dialog_warning_bg};
    color: {palette.dialog_warning_text};
    border: 1px solid {palette.dialog_warning_border};
    border-radius: 6px;
    padding: 6px 10px;
    font-size: 11px;
    font-weight: 500;
}}
QLabel#tableHeaderLabel {{
    color: {palette.dialog_table_header};
    font-size: 11px;
    font-weight: 700;
}}
QLabel#keybindBadge {{
    background-color: {palette.dialog_bg};
    color: {palette.dialog_badge_text};
    border: 1px solid {palette.dialog_badge_border};
    border-radius: 5px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}}
QLabel#keybindScopeLabel {{
    color: {palette.dialog_text_secondary};
    font-size: 11px;
    font-weight: 600;
}}
QLabel#keybindActionLabel {{
    color: {palette.dialog_text};
    font-size: 11px;
}}
QLabel#statusFeedbackLabel {{
    color: {palette.dialog_success_text};
    font-size: 11px;
    font-weight: 600;
}}
QLabel#footerVersionLabel {{
    color: {palette.dialog_text_muted};
    font-size: 11px;
    font-weight: 600;
}}
QLineEdit {{
    background-color: {palette.dialog_input_bg};
    color: {palette.dialog_text};
    border: 1px solid {palette.dialog_border};
    border-radius: 5px;
    padding: 4px 8px;
    font-size: 11px;
}}
QPlainTextEdit {{
    background-color: {palette.dialog_input_bg};
    color: {palette.dialog_text};
    border: 1px solid {palette.dialog_border};
    border-radius: 6px;
    padding: 6px;
}}
QScrollArea#keybindsScrollArea, QWidget#keybindsContent {{
    background: transparent;
}}
QSlider::groove:horizontal {{
    height: 6px;
    border-radius: 3px;
    background: {palette.dialog_border};
}}
QSlider::sub-page:horizontal {{
    height: 6px;
    border-radius: 3px;
    background: {palette.dialog_accent};
}}
QSlider::handle:horizontal {{
    background: {palette.dialog_surface};
    border: 2px solid {palette.dialog_accent};
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 8px;
}}
QCheckBox {{
    color: {palette.dialog_text};
    font-size: 12px;
    spacing: 8px;
    background: transparent;
}}
QCheckBox::indicator {{
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1px solid {palette.dialog_checkbox_border};
    background-color: {palette.dialog_checkbox_bg};
}}
QCheckBox::indicator:checked {{
    background-color: {palette.dialog_accent};
    border-color: {palette.dialog_accent};
}}
QPushButton {{
    background-color: {palette.dialog_secondary_bg};
    color: {palette.dialog_secondary_text};
    border: 1px solid {palette.dialog_secondary_border};
    border-radius: 6px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#primaryButton {{
    background-color: {palette.dialog_accent};
    color: {palette.dialog_accent_text};
    border: 1px solid {palette.dialog_accent_border};
    border-radius: 6px;
    padding: 6px 16px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#primaryButton:hover {{
    background-color: {palette.dialog_accent_hover};
}}
QPushButton#primaryButton:disabled {{
    background-color: {palette.button_disabled_bg};
    color: {palette.button_disabled_text};
    border-color: {palette.dialog_border};
}}
QPushButton#secondaryButton {{
    background-color: {palette.dialog_secondary_bg};
    color: {palette.dialog_secondary_text};
    border: 1px solid {palette.dialog_secondary_border};
    border-radius: 6px;
    padding: 5px 12px;
    font-size: 11px;
    font-weight: 600;
}}
QPushButton#secondaryButton:hover {{
    background-color: {palette.dialog_secondary_hover_bg};
    border-color: {palette.dialog_accent_border};
}}
QPushButton#secondaryButton:disabled {{
    background-color: {palette.button_disabled_bg};
    color: {palette.button_disabled_text};
    border-color: {palette.dialog_border};
}}
QPushButton#segmentedButton {{
    background-color: {palette.dialog_bg};
    color: {palette.dialog_text_secondary};
    border: 1px solid {palette.dialog_secondary_border};
    border-radius: 6px;
    padding: 5px 10px;
    font-size: 11px;
    font-weight: 600;
}}
QPushButton#segmentedButton:hover {{
    background-color: {palette.dialog_secondary_hover_bg};
    color: {palette.dialog_text_strong};
}}
QPushButton#segmentedButton:checked {{
    background-color: {palette.dialog_accent};
    color: {palette.dialog_accent_text};
    border: 1px solid {palette.dialog_accent_border};
}}
QPushButton#segmentedButton:checked:hover {{
    background-color: {palette.dialog_accent_hover};
    color: {palette.dialog_accent_text};
}}
QPushButton#dangerButton {{
    background-color: {palette.dialog_danger_bg};
    color: {palette.dialog_danger_text};
    border: 1px solid {palette.dialog_danger_border};
    border-radius: 6px;
    padding: 6px 14px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#dangerButton:hover {{
    background-color: {palette.dialog_danger_hover_bg};
}}
QPushButton#dangerButton:disabled {{
    background-color: {palette.button_disabled_bg};
    color: {palette.button_disabled_text};
    border-color: {palette.dialog_border};
}}
QPushButton#keyRecorderButton {{
    background-color: {palette.dialog_input_bg};
    color: {palette.dialog_badge_text};
    border: 1px solid {palette.dialog_badge_border};
    border-radius: 6px;
    padding: 5px 10px;
    font-size: 11px;
    font-weight: 700;
}}
QPushButton#keyRecorderButton:hover {{
    background-color: {palette.dialog_secondary_hover_bg};
    border-color: {palette.dialog_accent_border};
}}
QPushButton#keyRecorderButton:checked {{
    background-color: {palette.dialog_accent};
    color: {palette.dialog_accent_text};
    border: 1px solid {palette.dialog_accent_border};
}}
QFrame#presetSlotCard {{
    background-color: {palette.dialog_card_bg};
    border: 1px solid {palette.dialog_border};
    border-radius: 8px;
}}
QFrame#presetSlotCard[occupied="true"] {{
    border-color: {palette.dialog_badge_border};
}}
QFrame#presetConfirmBar {{
    background-color: {palette.dialog_warning_bg};
    border: 1px solid {palette.dialog_warning_border};
    border-radius: 6px;
}}
QLabel#slotNumberBadge {{
    background-color: {palette.dialog_accent};
    color: {palette.dialog_accent_text};
    border-radius: 4px;
    padding: 1px 6px;
    font-size: 11px;
    font-weight: 700;
}}
QLabel#slotNameLabel {{
    color: {palette.dialog_text_strong};
    font-size: 11px;
    font-weight: 700;
}}
QLabel#presetThumbnailLabel {{
    background-color: {palette.dialog_input_bg};
    border: 1px solid {palette.dialog_border};
    border-radius: 6px;
}}
QScrollBar:vertical {{
    background: {palette.dialog_scrollbar_bg};
    width: 10px;
    margin: 2px;
    border-radius: 5px;
}}
QScrollBar::handle:vertical {{
    background: {palette.dialog_scrollbar_handle};
    min-height: 24px;
    border-radius: 5px;
}}
QScrollBar::handle:vertical:hover {{
    background: {palette.dialog_scrollbar_handle_hover};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QToolTip {{
    background-color: {palette.tooltip_bg};
    color: {palette.tooltip_text};
    border: 1px solid {palette.tooltip_border};
    border-radius: 4px;
    padding: 4px 6px;
    font-size: 11px;
}}
"""


__all__: list[str] = [
    "DARK_PALETTE",
    "LIGHT_PALETTE",
    "THEME_PALETTES",
    "ThemeMode",
    "ThemePalette",
    "build_dialog_stylesheet",
    "build_drag_handle_stylesheet",
    "build_separator_stylesheet",
    "build_toolbar_button_stylesheet",
    "get_theme_palette",
    "parse_css_color_rgba",
]
