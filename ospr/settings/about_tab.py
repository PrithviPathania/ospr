"""Strictly offline native Qt About & Diagnostics tab (ADRs 6, 9, 10 & 11)."""

from __future__ import annotations

import logging
import stat
from collections.abc import Callable
from importlib.resources import as_file, files
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QFontDatabase,
    QPainter,
    QPixmap,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import Shiboken

from ospr.diagnostics.log_exporter import (
    export_support_bundle,
    suggest_support_bundle_filename,
)
from ospr.diagnostics.logging_setup import is_ospr_log_filename, log_once
from ospr.settings.about_info import (
    APP_DESCRIPTION,
    APP_DISPLAY_TITLE,
    COPYRIGHT_NOTICE,
    HOME_PAGE_URL,
    LICENSE_NAME,
    LICENSE_SPDX_ID,
    SOURCE_REPOSITORY_URL,
    build_deployment_and_platform_text,
    build_privacy_and_pipa_text,
    format_config_dir_display,
    format_log_dir_display,
    load_license_text,
    load_third_party_notices_text,
)
from ospr.settings.manager import SettingsManager
from ospr.settings.models import AppSettings
from ospr.settings.theme import (
    DARK_PALETTE,
    LIGHT_PALETTE,
    ThemePalette,
    parse_css_color_rgba,
)
from ospr.version import BuildInfo, get_build_info

_LOGGER: logging.Logger = logging.getLogger(__name__)
_LOGO_LOGICAL_SIZE: QSize = QSize(64, 64)
_DARK_LOGO_TINT: QColor = QColor(*parse_css_color_rgba(DARK_PALETTE.logo_tint))
_LIGHT_LOGO_TINT: QColor = QColor(*parse_css_color_rgba(LIGHT_PALETTE.logo_tint))
_COPY_FEEDBACK_MS: int = 1800
_ALLOWED_EXTERNAL_URLS: frozenset[str] = frozenset(
    {HOME_PAGE_URL, SOURCE_REPOSITORY_URL}
)
_SUPPORT_BUNDLE_FILTER: str = "ZIP Archives (*.zip)"


def render_tinted_logo_pixmap(
    logical_size: QSize = _LOGO_LOGICAL_SIZE,
    device_pixel_ratio: float = 1.0,
    tint_color: QColor | None = _DARK_LOGO_TINT,
) -> QPixmap:
    """Render ``ospr/assets/OSPR LOGO.svg`` at HiDPI scale with optional contrast tint."""
    scale: float = max(1.0, float(device_pixel_ratio))
    pixel_width: int = max(1, round(logical_size.width() * scale))
    pixel_height: int = max(1, round(logical_size.height() * scale))

    pixmap: QPixmap = QPixmap(pixel_width, pixel_height)
    pixmap.fill(Qt.GlobalColor.transparent)

    try:
        resource = files("ospr").joinpath("assets", "OSPR LOGO.svg")
        if resource.is_file():
            with as_file(resource) as svg_path:
                renderer: QSvgRenderer = QSvgRenderer(str(svg_path))
                if renderer.isValid():
                    painter: QPainter = QPainter(pixmap)
                    try:
                        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                        renderer.render(painter)
                        if tint_color is not None:
                            painter.setCompositionMode(
                                QPainter.CompositionMode.CompositionMode_SourceIn
                            )
                            painter.fillRect(pixmap.rect(), tint_color)
                    finally:
                        painter.end()
                else:
                    log_once(
                        _LOGGER,
                        logging.WARNING,
                        "invalid_logo_svg",
                        "Bundled OSPR LOGO.svg failed SVG validation.",
                        event="asset_load_failed",
                        fields={"asset": "OSPR LOGO.svg", "reason": "invalid_svg"},
                    )
        else:
            log_once(
                _LOGGER,
                logging.WARNING,
                "missing_logo_svg",
                "Bundled OSPR LOGO.svg asset is missing.",
                event="asset_load_failed",
                fields={"asset": "OSPR LOGO.svg", "reason": "not_found"},
            )
    except OSError as exc:
        log_once(
            _LOGGER,
            logging.WARNING,
            "logo_svg_oserror",
            "Failed to read bundled OSPR LOGO.svg asset.",
            event="asset_load_failed",
            fields={"asset": "OSPR LOGO.svg", "error_type": type(exc).__name__},
        )

    pixmap.setDevicePixelRatio(scale)
    return pixmap


class AboutTab(QWidget):
    """Native offline About panel showing build info, links, license, PIPA & Diagnostics.

    Uses strictly native Qt widgets (zero ``QWebEngineView``, zero automatic or
    background network requests). External URLs open via ``QDesktopServices.openUrl``
    exclusively when explicitly clicked by the user and remain selectable as plain text.
    """

    def __init__(
        self,
        config_dir: Path | None,
        parent: QWidget | None = None,
        *,
        settings_manager: SettingsManager | None = None,
        log_dir: Path | None = None,
        build_info: BuildInfo | None = None,
        debug_log_override: bool = False,
        on_prepare_modal_dialog: Callable[[], None] | None = None,
        on_flush_logs: Callable[[], None] | None = None,
        on_clear_logs: Callable[[], int] | None = None,
        save_support_bundle_dialog: Callable[[QWidget, str], str] | None = None,
    ) -> None:
        """Initialize the About tab.

        Args:
            config_dir: Resolved per-user OSPR configuration directory, or ``None``
                when operating in memory-only mode.
            parent: Optional parent widget.
            settings_manager: Optional shared ``SettingsManager`` for toggling
                ``diagnostic_logging_enabled`` live from the Diagnostics sub-tab.
            log_dir: Resolved per-user diagnostic log directory, or ``None``.
            build_info: Optional pre-collected ``BuildInfo`` snapshot (ADR 9).
            debug_log_override: True when ``--debug-log`` forced verbose logging
                for this session without mutating ``settings.json``.
            on_prepare_modal_dialog: Optional callback ensuring the overlay is in
                ``OverlayMode.STANDBY`` before opening a modal ``QFileDialog``.
            on_flush_logs: Optional callback flushing active log handlers before export.
            on_clear_logs: Optional callback flushing/closing handlers and clearing logs.
            save_support_bundle_dialog: Optional injectable file dialog hook for tests.
        """
        super().__init__(parent)
        self._config_dir: Path | None = config_dir
        self._settings_manager: SettingsManager | None = settings_manager
        self._log_dir: Path | None = log_dir
        self._build_info: BuildInfo = (
            build_info if build_info is not None else get_build_info()
        )
        self._debug_log_override: bool = bool(debug_log_override)
        self._on_prepare_modal_dialog = on_prepare_modal_dialog
        self._on_flush_logs = on_flush_logs
        self._on_clear_logs = on_clear_logs
        self._save_support_bundle_dialog = save_support_bundle_dialog

        self._feedback_timers: dict[QPushButton, QTimer] = {}
        self._button_default_labels: dict[QPushButton, str] = {}
        self._link_color: str = DARK_PALETTE.dialog_link
        self._logo_tint: QColor = QColor(_DARK_LOGO_TINT)

        root_layout: QVBoxLayout = QVBoxLayout(self)
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(10)

        root_layout.addWidget(self._build_header_card())

        self._sub_tabs: QTabWidget = QTabWidget(self)
        self._sub_tabs.setObjectName("aboutSubTabs")
        self._sub_tabs.addTab(self._build_license_subtab(), "License")
        self._sub_tabs.addTab(self._build_third_party_subtab(), "Third-Party")
        self._sub_tabs.addTab(self._build_deployment_subtab(), "Deployment && Platform")
        self._sub_tabs.addTab(self._build_privacy_subtab(), "Privacy && PIPA")
        self._sub_tabs.addTab(self._build_diagnostics_subtab(), "Diagnostics")
        root_layout.addWidget(self._sub_tabs, 1)

        if self._settings_manager is not None:
            self.sync_diagnostic_logging(
                self._settings_manager.settings.diagnostic_logging_enabled
            )

    @property
    def build_info(self) -> BuildInfo:
        """Return the ``BuildInfo`` displayed in the About header."""
        return self._build_info

    @property
    def logo_label(self) -> QLabel:
        """Return the QLabel displaying the 64x64 OSPR logo."""
        return self._logo_label

    @property
    def version_pill_label(self) -> QLabel:
        """Return the concise version/build badge QLabel in the About header."""
        return self._version_pill

    @property
    def build_info_label(self) -> QLabel:
        """Return the selectable multi-line build & runtime summary QLabel."""
        return self._build_info_label

    @property
    def home_page_label(self) -> QLabel:
        """Return the header QLabel displaying the Home Page link."""
        return self._home_page_label

    @property
    def source_link_label(self) -> QLabel:
        """Return the header QLabel displaying the Source Code link."""
        return self._source_link_label

    @property
    def copy_build_info_button(self) -> QPushButton:
        """Return the 'Copy Build Info' button."""
        return self._copy_build_info_button

    @property
    def sub_tabs(self) -> QTabWidget:
        """Return the nested QTabWidget hosting the 5 info/diagnostics sub-tabs."""
        return self._sub_tabs

    @property
    def legal_notice_label(self) -> QLabel:
        """Return the GPLv3 Appropriate Legal Notices label on the License sub-tab."""
        return self._legal_notice_label

    @property
    def license_text_edit(self) -> QPlainTextEdit:
        """Return the read-only QPlainTextEdit displaying bundled GPLv3 LICENSE.txt."""
        return self._license_text_edit

    @property
    def third_party_text_edit(self) -> QPlainTextEdit:
        """Return the read-only QPlainTextEdit displaying THIRD_PARTY_NOTICES.txt."""
        return self._third_party_text_edit

    @property
    def deployment_text_edit(self) -> QPlainTextEdit:
        """Return the read-only QPlainTextEdit displaying Deployment & Platform notes."""
        return self._deployment_text_edit

    @property
    def config_path_edit(self) -> QLineEdit:
        """Return the read-only QLineEdit displaying the resolved config directory."""
        return self._config_path_edit

    @property
    def copy_path_button(self) -> QPushButton:
        """Return the 'Copy Path' button on the Privacy & PIPA sub-tab."""
        return self._copy_path_button

    @property
    def privacy_text_edit(self) -> QPlainTextEdit:
        """Return the read-only QPlainTextEdit displaying the Privacy & PIPA notice."""
        return self._privacy_text_edit

    @property
    def diagnostics_logging_checkbox(self) -> QCheckBox:
        """Return the 'Enable Diagnostic Logging (Verbose)' toggle checkbox."""
        return self._diagnostics_logging_checkbox

    @property
    def diagnostics_cli_note_label(self) -> QLabel:
        """Return the session-override indicator shown when ``--debug-log`` is active."""
        return self._diagnostics_cli_note_label

    @property
    def log_path_edit(self) -> QLineEdit:
        """Return the read-only QLineEdit displaying the resolved log directory."""
        return self._log_path_edit

    @property
    def copy_log_path_button(self) -> QPushButton:
        """Return the 'Copy Path' button on the Diagnostics sub-tab."""
        return self._copy_log_path_button

    @property
    def export_logs_button(self) -> QPushButton:
        """Return the 'Export Support Logs...' button on the Diagnostics sub-tab."""
        return self._export_logs_button

    @property
    def clear_logs_button(self) -> QPushButton:
        """Return the 'Clear Logs' button on the Diagnostics sub-tab."""
        return self._clear_logs_button

    @property
    def diagnostics_feedback_label(self) -> QLabel:
        """Return the inline confirmation/error feedback label on Diagnostics."""
        return self._diagnostics_feedback_label

    def sync_diagnostic_logging(self, enabled: bool) -> None:
        """Synchronize the verbose diagnostic logging checkbox without emitting signals."""
        target: bool = bool(enabled)
        if self._diagnostics_logging_checkbox.isChecked() != target:
            self._diagnostics_logging_checkbox.blockSignals(True)
            self._diagnostics_logging_checkbox.setChecked(target)
            self._diagnostics_logging_checkbox.blockSignals(False)

    def _format_home_page_html(self) -> str:
        """Return rich-text HTML for the Home Page link using the active link color."""
        return (
            f'<b>Home Page:</b> <a href="{HOME_PAGE_URL}" '
            f'style="color: {self._link_color}; text-decoration: none;">'
            f"{HOME_PAGE_URL}</a>"
        )

    def _format_source_link_html(self) -> str:
        """Return rich-text HTML for the Source Code link."""
        return (
            f'<b>Source Code:</b> <a href="{SOURCE_REPOSITORY_URL}" '
            f'style="color: {self._link_color}; text-decoration: none;">'
            f"{SOURCE_REPOSITORY_URL}</a>"
        )

    def _format_legal_notice_html(self) -> str:
        """Return rich-text HTML for the GPLv3 legal notice box."""
        return (
            f"<b>{COPYRIGHT_NOTICE}</b><br>"
            f"Licensed under the <b>{LICENSE_NAME} ({LICENSE_SPDX_ID})</b>.<br>"
            "This program comes with <b>ABSOLUTELY NO WARRANTY</b> (GPLv3 Sections "
            "15–16). This is free software, and you are welcome to redistribute and/or "
            "modify it under the terms of the GNU General Public License v3.0.<br>"
            f'Home Page: <a href="{HOME_PAGE_URL}" style="color: {self._link_color};">'
            f"{HOME_PAGE_URL}</a> &nbsp;|&nbsp; "
            f'Source Code: <a href="{SOURCE_REPOSITORY_URL}" '
            f'style="color: {self._link_color};">{SOURCE_REPOSITORY_URL}</a>'
        )

    def _format_header_build_lines(self) -> str:
        """Format the Build, Runtime, and Platform summary lines for the About header."""
        info = self._build_info
        return (
            f"Build: {info.build_number} (commit: {info.git_commit}, "
            f"channel: {info.build_channel}, date: {info.build_date}, "
            f"mode: {info.distribution})\n"
            f"Runtime: Python {info.python_version} | PySide6 {info.pyside6_version} "
            f"(Qt {info.qt_version}) | pynput {info.pynput_version} | "
            f"Platform: {info.platform_summary}"
        )

    def apply_theme(self, palette: ThemePalette) -> None:
        """Re-tint ``OSPR LOGO.svg`` and update rich-text link colors (ADR 7)."""
        self._link_color = palette.dialog_link
        self._logo_tint = QColor(*parse_css_color_rgba(palette.logo_tint))
        self._logo_label.setPixmap(
            render_tinted_logo_pixmap(
                logical_size=_LOGO_LOGICAL_SIZE,
                device_pixel_ratio=self.devicePixelRatioF(),
                tint_color=self._logo_tint,
            )
        )
        self._home_page_label.setText(self._format_home_page_html())
        self._source_link_label.setText(self._format_source_link_html())
        self._legal_notice_label.setText(self._format_legal_notice_html())

    def refresh_logo(self, *, dark_mode: bool = True) -> None:
        """Re-render the 64x64 OSPR logo tinted for dark or light dialog surfaces."""
        palette: ThemePalette = DARK_PALETTE if dark_mode else LIGHT_PALETTE
        self._logo_tint = QColor(*parse_css_color_rgba(palette.logo_tint))
        self._logo_label.setPixmap(
            render_tinted_logo_pixmap(
                logical_size=_LOGO_LOGICAL_SIZE,
                device_pixel_ratio=self.devicePixelRatioF(),
                tint_color=self._logo_tint,
            )
        )

    @staticmethod
    def _open_external_url(url_text: str) -> None:
        """Open an allowlisted, user-activated HTTPS URL via the OS default browser."""
        if url_text not in _ALLOWED_EXTERNAL_URLS:
            return
        parsed: QUrl = QUrl(url_text)
        if parsed.isValid() and parsed.scheme() == "https":
            QDesktopServices.openUrl(parsed)

    @staticmethod
    def _create_monospace_viewer(text: str, accessible_name: str) -> QPlainTextEdit:
        """Create a read-only monospace QPlainTextEdit for legal/reference text."""
        viewer: QPlainTextEdit = QPlainTextEdit()
        viewer.setReadOnly(True)
        viewer.setPlainText(text)
        viewer.setAccessibleName(accessible_name)
        mono_font: QFont = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        mono_font.setPointSize(9)
        viewer.setFont(mono_font)
        return viewer

    def _build_header_card(self) -> QFrame:
        """Build the About header with logo, build/runtime summary, Copy Build Info & links."""
        card: QFrame = QFrame(self)
        card.setObjectName("settingsCard")

        outer_layout: QHBoxLayout = QHBoxLayout(card)
        outer_layout.setContentsMargins(14, 10, 14, 10)
        outer_layout.setSpacing(14)

        logo_badge: QFrame = QFrame(card)
        logo_badge.setObjectName("logoBadge")
        logo_badge.setFixedSize(76, 76)
        badge_layout: QVBoxLayout = QVBoxLayout(logo_badge)
        badge_layout.setContentsMargins(6, 6, 6, 6)
        badge_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._logo_label: QLabel = QLabel(logo_badge)
        self._logo_label.setFixedSize(_LOGO_LOGICAL_SIZE)
        self._logo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._logo_label.setAccessibleName("OSPR Logo")
        self.refresh_logo(dark_mode=True)
        badge_layout.addWidget(self._logo_label)
        outer_layout.addWidget(logo_badge, 0, Qt.AlignmentFlag.AlignTop)

        info_layout: QVBoxLayout = QVBoxLayout()
        info_layout.setContentsMargins(0, 0, 0, 0)
        info_layout.setSpacing(4)

        title_row: QHBoxLayout = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(8)

        title_label: QLabel = QLabel(APP_DISPLAY_TITLE, card)
        title_label.setObjectName("aboutTitleLabel")
        self._version_pill: QLabel = QLabel(self._build_info.short_label(), card)
        self._version_pill.setObjectName("versionPill")

        self._copy_build_info_button: QPushButton = QPushButton("Copy Build Info", card)
        self._copy_build_info_button.setObjectName("secondaryButton")
        self._copy_build_info_button.setAccessibleName("Copy Build Info")
        self._copy_build_info_button.setToolTip(
            "Copy non-identifying OSPR version, build, and runtime info to clipboard"
        )
        self._copy_build_info_button.clicked.connect(self._copy_build_info)
        self._button_default_labels[self._copy_build_info_button] = "Copy Build Info"

        title_row.addWidget(title_label)
        title_row.addWidget(self._version_pill)
        title_row.addStretch(1)
        title_row.addWidget(self._copy_build_info_button)
        info_layout.addLayout(title_row)

        desc_label: QLabel = QLabel(APP_DESCRIPTION, card)
        desc_label.setObjectName("mutedLabel")
        desc_label.setWordWrap(True)
        info_layout.addWidget(desc_label)

        self._build_info_label: QLabel = QLabel(
            self._format_header_build_lines(),
            card,
        )
        self._build_info_label.setObjectName("mutedLabel")
        self._build_info_label.setTextFormat(Qt.TextFormat.PlainText)
        self._build_info_label.setWordWrap(True)
        self._build_info_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self._build_info_label.setAccessibleName("OSPR Build and Runtime Summary")
        info_layout.addWidget(self._build_info_label)

        links_row: QHBoxLayout = QHBoxLayout()
        links_row.setContentsMargins(0, 2, 0, 0)
        links_row.setSpacing(14)

        self._home_page_label: QLabel = QLabel(
            self._format_home_page_html(),
            card,
        )
        self._home_page_label.setObjectName("aboutLinkLabel")
        self._home_page_label.setTextFormat(Qt.TextFormat.RichText)
        self._home_page_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextBrowserInteraction
        )
        self._home_page_label.setOpenExternalLinks(False)
        self._home_page_label.linkActivated.connect(self._open_external_url)
        self._home_page_label.setAccessibleName(f"Home Page {HOME_PAGE_URL}")

        self._source_link_label: QLabel = QLabel(
            self._format_source_link_html(),
            card,
        )
        self._source_link_label.setObjectName("aboutLinkLabel")
        self._source_link_label.setTextFormat(Qt.TextFormat.RichText)
        self._source_link_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextBrowserInteraction
        )
        self._source_link_label.setOpenExternalLinks(False)
        self._source_link_label.linkActivated.connect(self._open_external_url)
        self._source_link_label.setAccessibleName(
            f"Source Code {SOURCE_REPOSITORY_URL}"
        )

        links_row.addWidget(self._home_page_label)
        links_row.addWidget(self._source_link_label)
        links_row.addStretch(1)
        info_layout.addLayout(links_row)

        outer_layout.addLayout(info_layout, 1)
        return card

    def _build_license_subtab(self) -> QWidget:
        """Build the License sub-tab with GPLv3 Appropriate Legal Notices and full text."""
        page: QWidget = QWidget(self)
        layout: QVBoxLayout = QVBoxLayout(page)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        notice_card: QFrame = QFrame(page)
        notice_card.setObjectName("settingsNoticeBox")
        notice_layout: QVBoxLayout = QVBoxLayout(notice_card)
        notice_layout.setContentsMargins(10, 8, 10, 8)
        notice_layout.setSpacing(4)

        self._legal_notice_label: QLabel = QLabel(
            self._format_legal_notice_html(),
            notice_card,
        )
        self._legal_notice_label.setTextFormat(Qt.TextFormat.RichText)
        self._legal_notice_label.setWordWrap(True)
        self._legal_notice_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextBrowserInteraction
        )
        self._legal_notice_label.setOpenExternalLinks(False)
        self._legal_notice_label.linkActivated.connect(self._open_external_url)
        notice_layout.addWidget(self._legal_notice_label)
        layout.addWidget(notice_card)

        self._license_text_edit: QPlainTextEdit = self._create_monospace_viewer(
            load_license_text(),
            "GNU General Public License v3.0 Full Text",
        )
        layout.addWidget(self._license_text_edit, 1)
        return page

    def _build_third_party_subtab(self) -> QWidget:
        """Build the Third-Party Notices sub-tab."""
        page: QWidget = QWidget(self)
        layout: QVBoxLayout = QVBoxLayout(page)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        note: QLabel = QLabel(
            "Bundled third-party attribution notices for OSPR runtime dependencies. "
            "Use 'Copy Build Info' above to inspect exact installed runtime versions.",
            page,
        )
        note.setObjectName("mutedLabel")
        note.setWordWrap(True)
        layout.addWidget(note)

        self._third_party_text_edit: QPlainTextEdit = self._create_monospace_viewer(
            load_third_party_notices_text(),
            "Third-Party Software Notices",
        )
        layout.addWidget(self._third_party_text_edit, 1)
        return page

    def _build_deployment_subtab(self) -> QWidget:
        """Build the Deployment & Platform sub-tab."""
        page: QWidget = QWidget(self)
        layout: QVBoxLayout = QVBoxLayout(page)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        self._deployment_text_edit: QPlainTextEdit = self._create_monospace_viewer(
            build_deployment_and_platform_text(self._build_info),
            "Deployment and Platform Requirements",
        )
        layout.addWidget(self._deployment_text_edit, 1)
        return page

    def _build_privacy_subtab(self) -> QWidget:
        """Build the Privacy & PIPA sub-tab with resolved config path and Copy Path."""
        page: QWidget = QWidget(self)
        layout: QVBoxLayout = QVBoxLayout(page)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        path_row: QHBoxLayout = QHBoxLayout()
        path_row.setContentsMargins(0, 0, 0, 0)
        path_row.setSpacing(8)

        path_label: QLabel = QLabel("Config Folder:", page)
        path_label.setObjectName("fieldLabel")

        config_display: str = format_config_dir_display(self._config_dir)
        self._config_path_edit: QLineEdit = QLineEdit(config_display, page)
        self._config_path_edit.setReadOnly(True)
        self._config_path_edit.setAccessibleName("Local Configuration Directory")

        self._copy_path_button: QPushButton = QPushButton("Copy Path", page)
        self._copy_path_button.setObjectName("secondaryButton")
        self._copy_path_button.setAccessibleName("Copy Path")
        self._copy_path_button.setEnabled(self._config_dir is not None)
        self._copy_path_button.clicked.connect(self._copy_config_path)
        self._button_default_labels[self._copy_path_button] = "Copy Path"

        path_row.addWidget(path_label)
        path_row.addWidget(self._config_path_edit, 1)
        path_row.addWidget(self._copy_path_button)
        layout.addLayout(path_row)

        self._privacy_text_edit: QPlainTextEdit = self._create_monospace_viewer(
            build_privacy_and_pipa_text(self._config_dir, self._log_dir),
            "Privacy and PIPA Disclosure",
        )
        layout.addWidget(self._privacy_text_edit, 1)
        return page

    def _build_diagnostics_subtab(self) -> QWidget:
        """Build the Diagnostics sub-tab for verbose logging, export & clear (ADR 11)."""
        page: QWidget = QWidget(self)
        layout: QVBoxLayout = QVBoxLayout(page)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        # Card 1: Opt-in verbose logging toggle
        toggle_card: QFrame = QFrame(page)
        toggle_card.setObjectName("settingsCard")
        toggle_layout: QVBoxLayout = QVBoxLayout(toggle_card)
        toggle_layout.setContentsMargins(12, 10, 12, 10)
        toggle_layout.setSpacing(6)

        toggle_title: QLabel = QLabel("Diagnostic Logging", toggle_card)
        toggle_title.setObjectName("sectionTitleLabel")
        toggle_layout.addWidget(toggle_title)

        self._diagnostics_logging_checkbox: QCheckBox = QCheckBox(
            "Enable Diagnostic Logging (Verbose)",
            toggle_card,
        )
        self._diagnostics_logging_checkbox.setAccessibleName(
            "Enable Diagnostic Logging (Verbose)"
        )
        self._diagnostics_logging_checkbox.setToolTip(
            "Enable verbose DEBUG diagnostic logging and native crash capture locally"
        )
        self._diagnostics_logging_checkbox.toggled.connect(
            self._on_diagnostic_logging_toggled
        )
        toggle_layout.addWidget(self._diagnostics_logging_checkbox)

        privacy_caption: QLabel = QLabel(
            "Records detailed technical events locally for troubleshooting "
            "(turn off afterward to minimize disk activity). Keystrokes, drawings, "
            "preset names, and screen contents are never logged.",
            toggle_card,
        )
        privacy_caption.setObjectName("mutedLabel")
        privacy_caption.setWordWrap(True)
        toggle_layout.addWidget(privacy_caption)

        self._diagnostics_cli_note_label: QLabel = QLabel(
            "Verbose logging is active for this session via --debug-log "
            "(settings.json was not modified).",
            toggle_card,
        )
        self._diagnostics_cli_note_label.setObjectName("settingsNoticeLabel")
        self._diagnostics_cli_note_label.setWordWrap(True)
        self._diagnostics_cli_note_label.setVisible(self._debug_log_override)
        toggle_layout.addWidget(self._diagnostics_cli_note_label)

        layout.addWidget(toggle_card)

        # Card 2: Log directory, Export Support Logs..., and Clear Logs
        storage_card: QFrame = QFrame(page)
        storage_card.setObjectName("settingsCard")
        storage_layout: QVBoxLayout = QVBoxLayout(storage_card)
        storage_layout.setContentsMargins(12, 10, 12, 10)
        storage_layout.setSpacing(8)

        storage_title: QLabel = QLabel("Local Logs & Support Bundle", storage_card)
        storage_title.setObjectName("sectionTitleLabel")
        storage_layout.addWidget(storage_title)

        log_path_row: QHBoxLayout = QHBoxLayout()
        log_path_row.setContentsMargins(0, 0, 0, 0)
        log_path_row.setSpacing(8)

        log_path_label: QLabel = QLabel("Log Folder:", storage_card)
        log_path_label.setObjectName("fieldLabel")

        self._log_path_edit: QLineEdit = QLineEdit(
            format_log_dir_display(self._log_dir),
            storage_card,
        )
        self._log_path_edit.setReadOnly(True)
        self._log_path_edit.setAccessibleName("Local Diagnostic Log Directory")

        self._copy_log_path_button: QPushButton = QPushButton("Copy Path", storage_card)
        self._copy_log_path_button.setObjectName("secondaryButton")
        self._copy_log_path_button.setAccessibleName("Copy Log Folder Path")
        self._copy_log_path_button.setEnabled(self._log_dir is not None)
        self._copy_log_path_button.clicked.connect(self._copy_log_path)
        self._button_default_labels[self._copy_log_path_button] = "Copy Path"

        log_path_row.addWidget(log_path_label)
        log_path_row.addWidget(self._log_path_edit, 1)
        log_path_row.addWidget(self._copy_log_path_button)
        storage_layout.addLayout(log_path_row)

        retention_note: QLabel = QLabel(
            "Bounded to 4 MiB total (1 MiB × 4 rotating files) with automatic "
            "14-day cleanup. Normal warning-free sessions create zero log files. "
            "Exported ZIP archives contain human-readable redacted text and "
            "system-info.txt so you can inspect everything before sharing.",
            storage_card,
        )
        retention_note.setObjectName("mutedLabel")
        retention_note.setWordWrap(True)
        storage_layout.addWidget(retention_note)

        actions_row: QHBoxLayout = QHBoxLayout()
        actions_row.setContentsMargins(0, 2, 0, 0)
        actions_row.setSpacing(10)

        self._export_logs_button: QPushButton = QPushButton(
            "Export Support Logs…",
            storage_card,
        )
        self._export_logs_button.setObjectName("primaryButton")
        self._export_logs_button.setAccessibleName("Export Support Logs")
        self._export_logs_button.setToolTip(
            "Export a redacted ZIP bundle with system-info.txt and any local log files"
        )
        self._export_logs_button.setEnabled(True)
        self._export_logs_button.clicked.connect(self._on_export_support_logs_clicked)

        self._clear_logs_button: QPushButton = QPushButton("Clear Logs", storage_card)
        self._clear_logs_button.setObjectName("dangerButton")
        self._clear_logs_button.setAccessibleName("Clear Logs")
        self._clear_logs_button.setToolTip(
            "Flush and delete all local diagnostic log files"
        )
        self._clear_logs_button.setEnabled(self._log_dir is not None)
        self._clear_logs_button.clicked.connect(self._on_clear_logs_clicked)

        self._diagnostics_feedback_label: QLabel = QLabel("", storage_card)
        self._diagnostics_feedback_label.setObjectName("statusFeedbackLabel")
        self._diagnostics_feedback_label.setTextFormat(Qt.TextFormat.PlainText)
        self._diagnostics_feedback_label.setVisible(False)

        actions_row.addWidget(self._export_logs_button)
        actions_row.addWidget(self._clear_logs_button)
        actions_row.addWidget(self._diagnostics_feedback_label)
        actions_row.addStretch(1)
        storage_layout.addLayout(actions_row)

        layout.addWidget(storage_card)
        layout.addStretch(1)
        return page

    def _show_diagnostics_feedback(
        self, message: str, *, is_error: bool = False
    ) -> None:
        """Display inline status or error feedback inside the Diagnostics sub-tab."""
        self._diagnostics_feedback_label.setObjectName(
            "warningLabel" if is_error else "statusFeedbackLabel"
        )
        self._diagnostics_feedback_label.setText(message)
        self._diagnostics_feedback_label.setVisible(True)
        style = self._diagnostics_feedback_label.style()
        if style is not None:
            style.unpolish(self._diagnostics_feedback_label)
            style.polish(self._diagnostics_feedback_label)

    def _on_diagnostic_logging_toggled(self, checked: bool) -> None:
        """Persist opt-in verbose diagnostic logging immediately via SettingsManager."""
        self._diagnostics_feedback_label.setVisible(False)
        if self._settings_manager is not None:
            self._settings_manager.update(diagnostic_logging_enabled=bool(checked))

    def _on_export_support_logs_clicked(self) -> None:
        """Transition overlay to STANDBY, prompt for ZIP path, and export support bundle."""
        if self._on_prepare_modal_dialog is not None:
            self._on_prepare_modal_dialog()

        suggested_name: str = suggest_support_bundle_filename()
        if self._save_support_bundle_dialog is not None:
            chosen: str = self._save_support_bundle_dialog(self, suggested_name)
        else:
            chosen, _ = QFileDialog.getSaveFileName(
                self,
                "Export OSPR Support Logs",
                suggested_name,
                _SUPPORT_BUNDLE_FILTER,
            )

        if not chosen:
            return

        current_settings: AppSettings = (
            self._settings_manager.settings
            if self._settings_manager is not None
            else AppSettings()
        )
        try:
            saved_path: Path = export_support_bundle(
                Path(chosen),
                log_dir=self._log_dir,
                settings=current_settings,
                build_info=self._build_info,
                flush_callback=self._on_flush_logs,
            )
        except OSError as exc:
            self._show_diagnostics_feedback(
                f"Export failed ({type(exc).__name__}).",
                is_error=True,
            )
            return

        self._show_diagnostics_feedback(f"Support bundle exported: {saved_path.name}")

    def _on_clear_logs_clicked(self) -> None:
        """Flush/close log handles, delete log files, and display inline confirmation."""
        if self._on_clear_logs is not None:
            self._on_clear_logs()
        elif self._log_dir is not None and self._log_dir.is_dir():
            try:
                entries = list(self._log_dir.iterdir())
            except OSError:
                entries = []
            for entry in entries:
                if not is_ospr_log_filename(entry.name):
                    continue
                try:
                    st = entry.lstat()
                    if stat.S_ISREG(st.st_mode):
                        entry.unlink()
                except OSError:
                    continue

        self._show_diagnostics_feedback("Logs cleared")

    def _copy_build_info(self) -> None:
        """Copy the non-identifying version, build, and runtime summary to clipboard."""
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._build_info.detailed_text())
            self._flash_button_text(self._copy_build_info_button, "Copied")

    def _copy_config_path(self) -> None:
        """Copy the resolved configuration directory path to the clipboard."""
        if self._config_dir is None:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(str(self._config_dir))
            self._flash_button_text(self._copy_path_button, "Copied")

    def _copy_log_path(self) -> None:
        """Copy the resolved diagnostic log directory path to the clipboard."""
        if self._log_dir is None:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(str(self._log_dir))
            self._flash_button_text(self._copy_log_path_button, "Copied")

    def _flash_button_text(self, button: QPushButton, feedback: str) -> None:
        """Temporarily replace ``button`` label with ``feedback`` after copying."""
        original_text: str = self._button_default_labels.get(button, button.text())
        button.setText(feedback)
        timer: QTimer | None = self._feedback_timers.get(button)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(
                lambda btn=button, label=original_text: (
                    btn.setText(label) if Shiboken.isValid(btn) else None
                )
            )
            self._feedback_timers[button] = timer
        timer.start(_COPY_FEEDBACK_MS)
