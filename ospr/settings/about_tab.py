"""Strictly offline native Qt About tab for SettingsDialog (ADR 6)."""

from __future__ import annotations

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

from ospr.settings.about_info import (
    APP_DESCRIPTION,
    APP_DISPLAY_TITLE,
    COPYRIGHT_NOTICE,
    DEPLOYMENT_AND_PLATFORM_TEXT,
    HOME_PAGE_URL,
    LICENSE_NAME,
    LICENSE_SPDX_ID,
    SOURCE_REPOSITORY_URL,
    build_privacy_and_pipa_text,
    format_config_dir_display,
    format_runtime_summary,
    format_version_label,
    load_license_text,
    load_third_party_notices_text,
)
from ospr.settings.theme import (
    DARK_PALETTE,
    LIGHT_PALETTE,
    ThemePalette,
    parse_css_color_rgba,
)

_LOGO_LOGICAL_SIZE: QSize = QSize(64, 64)
_DARK_LOGO_TINT: QColor = QColor(*parse_css_color_rgba(DARK_PALETTE.logo_tint))
_LIGHT_LOGO_TINT: QColor = QColor(*parse_css_color_rgba(LIGHT_PALETTE.logo_tint))
_COPY_FEEDBACK_MS: int = 1800
_ALLOWED_EXTERNAL_URLS: frozenset[str] = frozenset(
    {HOME_PAGE_URL, SOURCE_REPOSITORY_URL}
)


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
    except OSError:
        pass

    pixmap.setDevicePixelRatio(scale)
    return pixmap


class AboutTab(QWidget):
    """Native offline About panel showing identity, links, license, deployment & PIPA.

    Uses strictly native Qt widgets (zero ``QWebEngineView``, zero automatic or
    background network requests). External URLs open via ``QDesktopServices.openUrl``
    exclusively when explicitly clicked by the user and remain selectable as plain text.
    """

    def __init__(
        self,
        config_dir: Path | None,
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the About tab.

        Args:
            config_dir: Resolved per-user OSPR configuration directory, or ``None``
                when operating in memory-only mode.
            parent: Optional parent widget.
        """
        super().__init__(parent)
        self._config_dir: Path | None = config_dir
        self._runtime_summary: str = format_runtime_summary()
        self._feedback_timers: dict[QPushButton, QTimer] = {}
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
        root_layout.addWidget(self._sub_tabs, 1)

    @property
    def logo_label(self) -> QLabel:
        """Return the QLabel displaying the 64x64 OSPR logo."""
        return self._logo_label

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
        """Return the nested QTabWidget hosting the 4 legal/info sub-tabs."""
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
        """Build the About header with high-contrast 64x64 logo, links, and version."""
        card: QFrame = QFrame(self)
        card.setObjectName("settingsCard")

        outer_layout: QHBoxLayout = QHBoxLayout(card)
        outer_layout.setContentsMargins(14, 12, 14, 12)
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
        info_layout.setSpacing(5)

        title_row: QHBoxLayout = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(8)

        title_label: QLabel = QLabel(APP_DISPLAY_TITLE, card)
        title_label.setObjectName("aboutTitleLabel")
        version_pill: QLabel = QLabel(format_version_label(), card)
        version_pill.setObjectName("versionPill")

        self._copy_build_info_button: QPushButton = QPushButton("Copy Build Info", card)
        self._copy_build_info_button.setObjectName("secondaryButton")
        self._copy_build_info_button.setAccessibleName("Copy Build Info")
        self._copy_build_info_button.setToolTip(
            "Copy non-identifying OSPR version and runtime info to clipboard"
        )
        self._copy_build_info_button.clicked.connect(self._copy_build_info)

        title_row.addWidget(title_label)
        title_row.addWidget(version_pill)
        title_row.addStretch(1)
        title_row.addWidget(self._copy_build_info_button)
        info_layout.addLayout(title_row)

        desc_label: QLabel = QLabel(APP_DESCRIPTION, card)
        desc_label.setObjectName("mutedLabel")
        desc_label.setWordWrap(True)
        info_layout.addWidget(desc_label)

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
        info_layout.addWidget(self._home_page_label)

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
        info_layout.addWidget(self._source_link_label)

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
            DEPLOYMENT_AND_PLATFORM_TEXT,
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

        path_row.addWidget(path_label)
        path_row.addWidget(self._config_path_edit, 1)
        path_row.addWidget(self._copy_path_button)
        layout.addLayout(path_row)

        self._privacy_text_edit: QPlainTextEdit = self._create_monospace_viewer(
            build_privacy_and_pipa_text(self._config_dir),
            "Privacy and PIPA Disclosure",
        )
        layout.addWidget(self._privacy_text_edit, 1)
        return page

    def _copy_build_info(self) -> None:
        """Copy the non-identifying version and runtime summary to the clipboard."""
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._runtime_summary)
            self._flash_button_text(self._copy_build_info_button, "Copied")

    def _copy_config_path(self) -> None:
        """Copy the resolved configuration directory path to the clipboard."""
        if self._config_dir is None:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(str(self._config_dir))
            self._flash_button_text(self._copy_path_button, "Copied")

    def _flash_button_text(self, button: QPushButton, feedback: str) -> None:
        """Temporarily replace ``button`` label with ``feedback`` after copying."""
        original_text: str = (
            "Copy Path" if button is self._copy_path_button else "Copy Build Info"
        )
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
