"""Shared left-anchored right-click flyout menu for OSPR toolbar tools (ADRs 12 & 13)."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QKeyEvent, QScreen
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ospr.models.stroke import (
    DEFAULT_STROKE_LINE_WIDTH,
    MAX_STROKE_LINE_WIDTH,
    MIN_STROKE_LINE_WIDTH,
)
from ospr.tools.fullscreen_crosshair_tool import DEFAULT_CROSSHAIR_OPACITY
from ospr.tools.section_eraser_tool import (
    DEFAULT_SECTION_ERASER_RADIUS,
    MAX_SECTION_ERASER_RADIUS,
    MIN_SECTION_ERASER_RADIUS,
)

_DEFAULT_POPUP_GAP: int = 8
_DEFAULT_SCREEN_MARGIN: int = 8
_SLIDER_POPUP_MIN_WIDTH: int = 216
_CHECKBOX_ONLY_POPUP_MIN_WIDTH: int = 176
_OPACITY_LABEL_MIN_WIDTH: int = 44
_RADIUS_LABEL_MIN_WIDTH: int = 50


def compute_left_anchored_popup_position(
    button_global_rect: QRect,
    toolbar_frame_rect: QRect,
    popup_size: QSize,
    screen_bounds: QRect,
    *,
    gap: int = _DEFAULT_POPUP_GAP,
    margin: int = _DEFAULT_SCREEN_MARGIN,
) -> QPoint:
    """Compute a screen-clamped position anchored to the left of a toolbar button.

    Places the popup directly to the left of ``toolbar_frame_rect`` and vertically
    centered on ``button_global_rect``. When the toolbar sits near the left edge of
    ``screen_bounds``, flips horizontally to the right side of the toolbar and clamps
    both axes inside ``screen_bounds`` with ``margin`` (supporting negative multi-monitor
    offsets).
    """
    popup_width: int = max(1, popup_size.width())
    popup_height: int = max(1, popup_size.height())

    bounds_left: int = screen_bounds.left()
    bounds_right: int = screen_bounds.left() + screen_bounds.width()
    bounds_top: int = screen_bounds.top()
    bounds_bottom: int = screen_bounds.top() + screen_bounds.height()

    popup_x: int = toolbar_frame_rect.left() - gap - popup_width
    if popup_x < bounds_left + margin:
        popup_x = toolbar_frame_rect.right() + 1 + gap

    min_x: int = bounds_left + margin
    max_x: int = bounds_right - margin - popup_width
    if max_x >= min_x:
        popup_x = max(min_x, min(popup_x, max_x))
    else:
        popup_x = bounds_left

    button_center_y: int = button_global_rect.top() + (button_global_rect.height() // 2)
    popup_y: int = button_center_y - (popup_height // 2)

    min_y: int = bounds_top + margin
    max_y: int = bounds_bottom - margin - popup_height
    if max_y >= min_y:
        popup_y = max(min_y, min(popup_y, max_y))
    else:
        popup_y = bounds_top

    return QPoint(popup_x, popup_y)


def _build_popup_stylesheet(
    *,
    bg_color: str = "rgba(24, 24, 30, 242)",
    border_color: str = "rgba(255, 255, 255, 42)",
    text_color: str = "#f3f4f6",
    muted_text_color: str = "#9ca3af",
    accent_color: str = "#a855f7",
    divider_color: str = "rgba(255, 255, 255, 28)",
    slider_groove_color: str = "rgba(255, 255, 255, 35)",
    slider_handle_bg: str = "#ffffff",
    slider_handle_hover_bg: str = "#f5f3ff",
    checkbox_border_color: str = "rgba(255, 255, 255, 90)",
    checkbox_bg_color: str = "rgba(255, 255, 255, 16)",
) -> str:
    """Build the QSS stylesheet for ``ToolContextPopup`` (ADR 7 theme updates)."""
    return f"""
QFrame#toolContextPopupContainer {{
    background-color: {bg_color};
    border: 1px solid {border_color};
    border-radius: 10px;
}}
QLabel {{
    color: {text_color};
    font-size: 12px;
    font-weight: 600;
    background: transparent;
}}
QLabel#opacityValueLabel {{
    color: {text_color};
    font-size: 12px;
    font-weight: 700;
}}
QLabel#allHiddenNoteLabel {{
    color: {muted_text_color};
    font-size: 11px;
    font-weight: 500;
}}
QFrame#toolContextPopupDivider {{
    background-color: {divider_color};
    border: none;
}}
QSlider::groove:horizontal {{
    height: 6px;
    border-radius: 3px;
    background: {slider_groove_color};
}}
QSlider::sub-page:horizontal {{
    height: 6px;
    border-radius: 3px;
    background: {accent_color};
}}
QSlider::handle:horizontal {{
    background: {slider_handle_bg};
    border: 2px solid {accent_color};
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 8px;
}}
QSlider::handle:horizontal:hover {{
    background: {slider_handle_hover_bg};
}}
QCheckBox {{
    color: {text_color};
    font-size: 12px;
    font-weight: 500;
    spacing: 8px;
    background: transparent;
}}
QCheckBox::indicator {{
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1px solid {checkbox_border_color};
    background-color: {checkbox_bg_color};
}}
QCheckBox::indicator:hover {{
    border-color: {accent_color};
}}
QCheckBox::indicator:checked {{
    background-color: {accent_color};
    border-color: {accent_color};
}}
"""


class ToolContextPopup(QFrame):
    """Frameless left-anchored right-click flyout menu for OSPR toolbar tools.

    Hosts per-tool visibility checkboxes (ADR 13) on Draw, Ruler, and Crosshair
    buttons, and optionally hosts the live ``0``–``100%`` crosshair opacity slider
    (ADR 12) on the Crosshair button.
    """

    opacity_changed: Signal = Signal(int)
    size_changed: Signal = Signal(int)
    hide_toggled: Signal = Signal(bool)

    def __init__(
        self,
        hide_checkbox_label: str,
        *,
        include_opacity_slider: bool = False,
        initial_opacity: int = DEFAULT_CROSSHAIR_OPACITY,
        include_size_slider: bool = False,
        size_slider_title: str = "Line Width",
        initial_size: int = DEFAULT_STROKE_LINE_WIDTH,
        min_size: int = MIN_STROKE_LINE_WIDTH,
        max_size: int = MAX_STROKE_LINE_WIDTH,
        accent_color: str = "#a855f7",
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the frameless tool context popup.

        Args:
            hide_checkbox_label: Label for the category visibility checkbox
                (e.g., ``"Hide Crosshairs (F8)"``).
            include_opacity_slider: When True, include the ``0``–``100%`` crosshair
                opacity slider above the visibility checkbox.
            initial_opacity: Starting opacity percentage in ``[0, 100]``.
            include_size_slider: When True, include a stroke-width ``QSlider`` above
                the visibility checkbox (ADR 16).
            size_slider_title: Header label for the size slider (e.g., ``"Pen Size"``).
            initial_size: Starting integer stroke width in ``[min_size, max_size]``.
            min_size: Minimum allowed integer stroke width.
            max_size: Maximum allowed integer stroke width.
            accent_color: Theme accent hex color for slider and checkbox indicators.
            parent: Optional parent widget.
        """
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._include_opacity_slider: bool = include_opacity_slider
        self._opacity_percent: int = max(0, min(100, int(initial_opacity)))
        self._opacity_slider: QSlider | None = None
        self._opacity_value_label: QLabel | None = None

        self._include_size_slider: bool = include_size_slider
        self._min_size: int = int(min_size)
        self._max_size: int = int(max_size)
        self._stroke_size: int = max(
            self._min_size, min(self._max_size, round(float(initial_size)))
        )
        self._size_slider: QSlider | None = None
        self._size_value_label: QLabel | None = None
        self._accent_color: str = accent_color

        outer_layout: QVBoxLayout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        self._container: QFrame = QFrame(self)
        self._container.setObjectName("toolContextPopupContainer")
        self._container.setMinimumWidth(
            _SLIDER_POPUP_MIN_WIDTH
            if (include_opacity_slider or include_size_slider)
            else _CHECKBOX_ONLY_POPUP_MIN_WIDTH
        )
        outer_layout.addWidget(self._container)

        content_layout: QVBoxLayout = QVBoxLayout(self._container)
        content_layout.setContentsMargins(12, 10, 12, 10)
        content_layout.setSpacing(8)

        if include_opacity_slider:
            header_row: QHBoxLayout = QHBoxLayout()
            header_row.setContentsMargins(0, 0, 0, 0)
            header_row.setSpacing(8)

            title_label: QLabel = QLabel("Crosshair Opacity", self._container)
            self._opacity_value_label = QLabel(
                f"{self._opacity_percent}%",
                self._container,
            )
            self._opacity_value_label.setObjectName("opacityValueLabel")
            self._opacity_value_label.setMinimumWidth(_OPACITY_LABEL_MIN_WIDTH)
            self._opacity_value_label.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )

            header_row.addWidget(title_label)
            header_row.addStretch(1)
            header_row.addWidget(self._opacity_value_label)
            content_layout.addLayout(header_row)

            self._opacity_slider = QSlider(Qt.Orientation.Horizontal, self._container)
            self._opacity_slider.setRange(0, 100)
            self._opacity_slider.setSingleStep(1)
            self._opacity_slider.setPageStep(10)
            self._opacity_slider.setTracking(True)
            self._opacity_slider.setValue(self._opacity_percent)
            self._opacity_slider.setAccessibleName("Crosshair Opacity")
            self._opacity_slider.valueChanged.connect(self._on_slider_value_changed)
            content_layout.addWidget(self._opacity_slider)

            divider: QFrame = QFrame(self._container)
            divider.setObjectName("toolContextPopupDivider")
            divider.setFrameShape(QFrame.Shape.HLine)
            divider.setFixedHeight(1)
            content_layout.addWidget(divider)

        if include_size_slider:
            size_header_row: QHBoxLayout = QHBoxLayout()
            size_header_row.setContentsMargins(0, 0, 0, 0)
            size_header_row.setSpacing(8)

            size_title_label: QLabel = QLabel(size_slider_title, self._container)
            self._size_value_label = QLabel(
                f"{self._stroke_size} px",
                self._container,
            )
            self._size_value_label.setObjectName("opacityValueLabel")
            self._size_value_label.setMinimumWidth(_RADIUS_LABEL_MIN_WIDTH)
            self._size_value_label.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )

            size_header_row.addWidget(size_title_label)
            size_header_row.addStretch(1)
            size_header_row.addWidget(self._size_value_label)
            content_layout.addLayout(size_header_row)

            self._size_slider = QSlider(Qt.Orientation.Horizontal, self._container)
            self._size_slider.setRange(self._min_size, self._max_size)
            self._size_slider.setSingleStep(1)
            self._size_slider.setPageStep(5)
            self._size_slider.setTracking(True)
            self._size_slider.setValue(self._stroke_size)
            self._size_slider.setAccessibleName(size_slider_title)
            self._size_slider.valueChanged.connect(self._on_size_slider_value_changed)
            content_layout.addWidget(self._size_slider)

            size_divider: QFrame = QFrame(self._container)
            size_divider.setObjectName("toolContextPopupDivider")
            size_divider.setFrameShape(QFrame.Shape.HLine)
            size_divider.setFixedHeight(1)
            content_layout.addWidget(size_divider)

        self._hide_checkbox: QCheckBox = QCheckBox(hide_checkbox_label, self._container)
        self._hide_checkbox.setAccessibleName(hide_checkbox_label)
        self._hide_checkbox.toggled.connect(self._on_hide_checkbox_toggled)
        content_layout.addWidget(self._hide_checkbox)

        self._all_hidden_note_label: QLabel = QLabel(
            "All markings hidden (F5)",
            self._container,
        )
        self._all_hidden_note_label.setObjectName("allHiddenNoteLabel")
        self._all_hidden_note_label.setVisible(False)
        content_layout.addWidget(self._all_hidden_note_label)

        self.apply_theme(accent_color=self._accent_color)
        self.adjustSize()

    @property
    def opacity_slider(self) -> QSlider | None:
        """Return the crosshair opacity QSlider when present, or None."""
        return self._opacity_slider

    @property
    def opacity_value_label(self) -> QLabel | None:
        """Return the percentage readout QLabel when present, or None."""
        return self._opacity_value_label

    @property
    def size_slider(self) -> QSlider | None:
        """Return the stroke-width QSlider when present, or None."""
        return self._size_slider

    @property
    def size_value_label(self) -> QLabel | None:
        """Return the pixel-width readout QLabel when present, or None."""
        return self._size_value_label

    @property
    def stroke_size(self) -> int:
        """Return the currently displayed integer stroke width in logical px."""
        return self._stroke_size

    @property
    def hide_checkbox(self) -> QCheckBox:
        """Return the per-category hide QCheckBox."""
        return self._hide_checkbox

    @property
    def all_hidden_note_label(self) -> QLabel:
        """Return the muted notice label shown when Hide All is active."""
        return self._all_hidden_note_label

    @property
    def opacity(self) -> int:
        """Return the currently displayed opacity percentage (``0..100``)."""
        return self._opacity_percent

    @property
    def is_category_hidden(self) -> bool:
        """Return True when the category hide checkbox is checked."""
        return self._hide_checkbox.isChecked()

    def apply_theme(
        self,
        *,
        bg_color: str = "rgba(24, 24, 30, 242)",
        border_color: str = "rgba(255, 255, 255, 42)",
        text_color: str = "#f3f4f6",
        muted_text_color: str = "#9ca3af",
        accent_color: str = "#a855f7",
        divider_color: str = "rgba(255, 255, 255, 28)",
        slider_groove_color: str = "rgba(255, 255, 255, 35)",
        slider_handle_bg: str = "#ffffff",
        slider_handle_hover_bg: str = "#f5f3ff",
        checkbox_border_color: str = "rgba(255, 255, 255, 90)",
        checkbox_bg_color: str = "rgba(255, 255, 255, 16)",
    ) -> None:
        """Apply chrome colors to the popup container (ADR 7 ThemePalette hook)."""
        self._container.setStyleSheet(
            _build_popup_stylesheet(
                bg_color=bg_color,
                border_color=border_color,
                text_color=text_color,
                muted_text_color=muted_text_color,
                accent_color=accent_color,
                divider_color=divider_color,
                slider_groove_color=slider_groove_color,
                slider_handle_bg=slider_handle_bg,
                slider_handle_hover_bg=slider_handle_hover_bg,
                checkbox_border_color=checkbox_border_color,
                checkbox_bg_color=checkbox_bg_color,
            )
        )

    def set_opacity(self, opacity_percent: int) -> None:
        """Synchronize the slider and percentage readout without emitting signals."""
        clamped: int = max(0, min(100, int(opacity_percent)))
        self._opacity_percent = clamped
        if self._opacity_value_label is not None:
            self._opacity_value_label.setText(f"{clamped}%")
        if self._opacity_slider is not None and self._opacity_slider.value() != clamped:
            self._opacity_slider.blockSignals(True)
            self._opacity_slider.setValue(clamped)
            self._opacity_slider.blockSignals(False)

    def set_stroke_size(self, size: int | float) -> None:
        """Synchronize the size slider and pixel readout without emitting signals."""
        clamped: int = max(self._min_size, min(self._max_size, round(float(size))))
        self._stroke_size = clamped
        if self._size_value_label is not None:
            self._size_value_label.setText(f"{clamped} px")
        if self._size_slider is not None and self._size_slider.value() != clamped:
            self._size_slider.blockSignals(True)
            self._size_slider.setValue(clamped)
            self._size_slider.blockSignals(False)

    def set_category_hidden(self, hidden: bool) -> None:
        """Synchronize the category hide checkbox without emitting signals."""
        should_check: bool = bool(hidden)
        if self._hide_checkbox.isChecked() != should_check:
            self._hide_checkbox.blockSignals(True)
            self._hide_checkbox.setChecked(should_check)
            self._hide_checkbox.blockSignals(False)

    def set_hide_checkbox_label(self, label: str) -> None:
        """Update the category hide checkbox text and accessible name (ADR 17)."""
        self._hide_checkbox.setText(label)
        self._hide_checkbox.setAccessibleName(label)
        self.adjustSize()

    def set_all_hidden_note_text(self, text: str) -> None:
        """Update the muted 'All markings hidden' label text (ADR 17)."""
        self._all_hidden_note_label.setText(text)
        self.adjustSize()

    def set_all_hidden_note_visible(self, visible: bool) -> None:
        """Show or hide the muted 'All markings hidden (F5)' notice."""
        should_show: bool = bool(visible)
        if self._all_hidden_note_label.isHidden() == should_show:
            self._all_hidden_note_label.setVisible(should_show)
            container_layout = self._container.layout()
            if container_layout is not None:
                container_layout.invalidate()
                container_layout.activate()
            self._container.adjustSize()
            self.adjustSize()
            hint: QSize = self.sizeHint()
            if hint.isValid():
                self.resize(hint)

    def show_anchored_to(
        self,
        anchor_button: QWidget,
        toolbar_widget: QWidget,
    ) -> None:
        """Position the popup to the left of ``anchor_button`` and show it on top."""
        self.adjustSize()
        popup_size: QSize = self.sizeHint()
        if popup_size.isValid():
            self.resize(popup_size)
        else:
            popup_size = self.size()

        button_top_left: QPoint = anchor_button.mapToGlobal(QPoint(0, 0))
        button_global_rect: QRect = QRect(button_top_left, anchor_button.size())
        toolbar_frame_rect: QRect = toolbar_widget.frameGeometry()

        screen: QScreen | None = (
            QApplication.screenAt(button_global_rect.center())
            or toolbar_widget.screen()
            or QApplication.primaryScreen()
        )
        screen_bounds: QRect = (
            screen.geometry() if screen is not None else QRect(0, 0, 1920, 1080)
        )

        target_pos: QPoint = compute_left_anchored_popup_position(
            button_global_rect=button_global_rect,
            toolbar_frame_rect=toolbar_frame_rect,
            popup_size=popup_size,
            screen_bounds=screen_bounds,
        )
        self.move(target_pos)
        self.show()
        self.raise_()

    def _on_slider_value_changed(self, value: int) -> None:
        """Clamp slider ticks, refresh percentage readout, and emit ``opacity_changed``."""
        clamped: int = max(0, min(100, int(value)))
        self._opacity_percent = clamped
        if self._opacity_value_label is not None:
            self._opacity_value_label.setText(f"{clamped}%")
        self.opacity_changed.emit(clamped)

    def _on_size_slider_value_changed(self, value: int) -> None:
        """Clamp slider ticks, refresh pixel readout, and emit ``size_changed``."""
        clamped: int = max(self._min_size, min(self._max_size, int(value)))
        self._stroke_size = clamped
        if self._size_value_label is not None:
            self._size_value_label.setText(f"{clamped} px")
        self.size_changed.emit(clamped)

    def _on_hide_checkbox_toggled(self, checked: bool) -> None:
        """Forward user visibility checkbox changes via ``hide_toggled``."""
        self.hide_toggled.emit(bool(checked))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Dismiss the popup cleanly on Escape."""
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            event.accept()
            return
        super().keyPressEvent(event)


class SectionEraserPopup(QFrame):
    """Frameless left-anchored right-click flyout slider for Section Eraser radius (ADR 4).

    Follows the same layout, QSS theme hook, positioning, and Escape-dismissal
    pattern as ``ToolContextPopup``.
    """

    radius_changed: Signal = Signal(int)

    def __init__(
        self,
        *,
        initial_radius: float = DEFAULT_SECTION_ERASER_RADIUS,
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the section-eraser radius slider flyout popup."""
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._min_radius: int = int(MIN_SECTION_ERASER_RADIUS)
        self._max_radius: int = int(MAX_SECTION_ERASER_RADIUS)
        self._radius: int = max(
            self._min_radius,
            min(self._max_radius, round(float(initial_radius))),
        )

        outer_layout: QVBoxLayout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        self._container: QFrame = QFrame(self)
        self._container.setObjectName("toolContextPopupContainer")
        self._container.setMinimumWidth(_SLIDER_POPUP_MIN_WIDTH)
        outer_layout.addWidget(self._container)

        content_layout: QVBoxLayout = QVBoxLayout(self._container)
        content_layout.setContentsMargins(12, 10, 12, 10)
        content_layout.setSpacing(8)

        header_row: QHBoxLayout = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(8)

        title_label: QLabel = QLabel("Section Eraser Radius", self._container)
        self._radius_value_label: QLabel = QLabel(
            f"{self._radius} px",
            self._container,
        )
        self._radius_value_label.setObjectName("opacityValueLabel")
        self._radius_value_label.setMinimumWidth(_RADIUS_LABEL_MIN_WIDTH)
        self._radius_value_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        header_row.addWidget(title_label)
        header_row.addStretch(1)
        header_row.addWidget(self._radius_value_label)
        content_layout.addLayout(header_row)

        self._radius_slider: QSlider = QSlider(
            Qt.Orientation.Horizontal, self._container
        )
        self._radius_slider.setRange(self._min_radius, self._max_radius)
        self._radius_slider.setSingleStep(1)
        self._radius_slider.setPageStep(10)
        self._radius_slider.setTracking(True)
        self._radius_slider.setValue(self._radius)
        self._radius_slider.setAccessibleName("Section Eraser Radius")
        self._radius_slider.valueChanged.connect(self._on_slider_value_changed)
        content_layout.addWidget(self._radius_slider)

        self.apply_theme()
        self.adjustSize()

    @property
    def radius_slider(self) -> QSlider:
        """Return the section-eraser radius QSlider."""
        return self._radius_slider

    @property
    def radius_value_label(self) -> QLabel:
        """Return the pixel readout QLabel for the section-eraser radius."""
        return self._radius_value_label

    @property
    def radius(self) -> int:
        """Return the currently displayed integer radius in logical pixels."""
        return self._radius

    def apply_theme(
        self,
        *,
        bg_color: str = "rgba(24, 24, 30, 242)",
        border_color: str = "rgba(255, 255, 255, 42)",
        text_color: str = "#f3f4f6",
        muted_text_color: str = "#9ca3af",
        accent_color: str = "#f59e0b",
        divider_color: str = "rgba(255, 255, 255, 28)",
        slider_groove_color: str = "rgba(255, 255, 255, 35)",
        slider_handle_bg: str = "#ffffff",
        slider_handle_hover_bg: str = "#f5f3ff",
        checkbox_border_color: str = "rgba(255, 255, 255, 90)",
        checkbox_bg_color: str = "rgba(255, 255, 255, 16)",
    ) -> None:
        """Apply chrome colors to the popup container (ADR 7 ThemePalette hook)."""
        self._container.setStyleSheet(
            _build_popup_stylesheet(
                bg_color=bg_color,
                border_color=border_color,
                text_color=text_color,
                muted_text_color=muted_text_color,
                accent_color=accent_color,
                divider_color=divider_color,
                slider_groove_color=slider_groove_color,
                slider_handle_bg=slider_handle_bg,
                slider_handle_hover_bg=slider_handle_hover_bg,
                checkbox_border_color=checkbox_border_color,
                checkbox_bg_color=checkbox_bg_color,
            )
        )

    def set_radius(self, radius: float) -> None:
        """Synchronize the slider and pixel readout without emitting signals."""
        clamped: int = max(
            self._min_radius,
            min(self._max_radius, round(float(radius))),
        )
        self._radius = clamped
        self._radius_value_label.setText(f"{clamped} px")
        if self._radius_slider.value() != clamped:
            self._radius_slider.blockSignals(True)
            self._radius_slider.setValue(clamped)
            self._radius_slider.blockSignals(False)

    def show_anchored_to(
        self,
        anchor_button: QWidget,
        toolbar_widget: QWidget,
    ) -> None:
        """Position the popup to the left of ``anchor_button`` and show it on top."""
        self.adjustSize()
        popup_size: QSize = self.sizeHint()
        if popup_size.isValid():
            self.resize(popup_size)
        else:
            popup_size = self.size()

        button_top_left: QPoint = anchor_button.mapToGlobal(QPoint(0, 0))
        button_global_rect: QRect = QRect(button_top_left, anchor_button.size())
        toolbar_frame_rect: QRect = toolbar_widget.frameGeometry()

        screen: QScreen | None = (
            QApplication.screenAt(button_global_rect.center())
            or toolbar_widget.screen()
            or QApplication.primaryScreen()
        )
        screen_bounds: QRect = (
            screen.geometry() if screen is not None else QRect(0, 0, 1920, 1080)
        )

        target_pos: QPoint = compute_left_anchored_popup_position(
            button_global_rect=button_global_rect,
            toolbar_frame_rect=toolbar_frame_rect,
            popup_size=popup_size,
            screen_bounds=screen_bounds,
        )
        self.move(target_pos)
        self.show()
        self.raise_()

    def _on_slider_value_changed(self, value: int) -> None:
        """Clamp slider ticks, refresh pixel readout, and emit ``radius_changed``."""
        clamped: int = max(self._min_radius, min(self._max_radius, int(value)))
        self._radius = clamped
        self._radius_value_label.setText(f"{clamped} px")
        self.radius_changed.emit(clamped)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Dismiss the popup cleanly on Escape."""
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            event.accept()
            return
        super().keyPressEvent(event)
