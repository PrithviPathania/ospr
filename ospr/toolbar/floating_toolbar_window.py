"""Floating draggable toolbar window for OSPR."""

from __future__ import annotations

import logging
from importlib.resources import as_file, files

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QIcon,
    QMouseEvent,
    QPainter,
    QPixmap,
    QScreen,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ospr.diagnostics.logging_setup import log_event, log_once
from ospr.hotkeys.global_hotkey_listener import HotkeyBindings
from ospr.models.stroke import (
    DEFAULT_STROKE_LINE_WIDTH,
    MAX_STROKE_LINE_WIDTH,
    MIN_STROKE_LINE_WIDTH,
)
from ospr.overlay.screen_drawing_overlay_window import MarkingVisibilityState
from ospr.settings.keybinds_info import format_hotkey_key
from ospr.settings.models import (
    DEFAULT_TOOLBAR_SCALE_PERCENT,
    ThemeMode,
    ToolbarSize,
)
from ospr.settings.theme import (
    ThemePalette,
    build_drag_handle_stylesheet,
    build_separator_stylesheet,
    build_toolbar_button_stylesheet,
    get_theme_palette,
)
from ospr.settings.toolbar_size import (
    TOOLBAR_SIZE_TO_PERCENT,
    ToolbarMetrics,
    clamp_toolbar_scale_percent,
    compute_clamped_position,
    compute_initial_toolbar_position,
    get_toolbar_metrics,
    resolve_effective_custom_scale_percent,
    resolve_effective_toolbar_size,
)
from ospr.toolbar.tool_context_popup import SectionEraserPopup, ToolContextPopup
from ospr.tools.drawing_tool import ToolType
from ospr.tools.fullscreen_crosshair_tool import DEFAULT_CROSSHAIR_OPACITY
from ospr.tools.section_eraser_tool import DEFAULT_SECTION_ERASER_RADIUS

_INITIAL_SCREEN_MARGIN: int = 12
_CLAMP_SCREEN_MARGIN: int = 8
_EFFECTIVE_HEIGHT_MARGIN: int = 16
_LOGGER: logging.Logger = logging.getLogger(__name__)


def _load_tinted_svg_pixmap(
    icon_filename: str,
    logical_size: QSize,
    device_pixel_ratio: float,
    tint_color: QColor | None = None,
) -> QPixmap:
    """Render an SVG asset from ``ospr/assets`` onto a tinted HiDPI ``QPixmap``."""
    resource = files("ospr").joinpath("assets", icon_filename)
    if not resource.is_file():
        log_once(
            _LOGGER,
            logging.WARNING,
            f"missing_svg_asset:{icon_filename}",
            f"Missing bundled toolbar SVG asset: {icon_filename}",
            event="asset_load_failed",
            fields={"asset": icon_filename, "reason": "not_found"},
        )
        raise FileNotFoundError(f"Missing toolbar SVG asset: {icon_filename}")

    scale: float = max(1.0, float(device_pixel_ratio))
    pixel_width: int = max(1, round(logical_size.width() * scale))
    pixel_height: int = max(1, round(logical_size.height() * scale))

    pixmap: QPixmap = QPixmap(pixel_width, pixel_height)
    pixmap.fill(Qt.GlobalColor.transparent)

    with as_file(resource) as svg_path:
        renderer: QSvgRenderer = QSvgRenderer(str(svg_path))
        if not renderer.isValid():
            log_once(
                _LOGGER,
                logging.WARNING,
                f"invalid_svg_asset:{icon_filename}",
                f"Invalid bundled toolbar SVG asset: {icon_filename}",
                event="asset_load_failed",
                fields={"asset": icon_filename, "reason": "invalid_svg"},
            )
            raise ValueError(f"Invalid toolbar SVG asset: {icon_filename}")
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

    pixmap.setDevicePixelRatio(scale)
    return pixmap


def _build_svg_icon(
    icon_filename: str,
    logical_size: QSize,
    device_pixel_ratio: float,
) -> QIcon:
    """Build a crisp HiDPI ``QIcon`` preserving the original SVG color (``#1E3A5F``)."""
    pixmap: QPixmap = _load_tinted_svg_pixmap(
        icon_filename,
        logical_size,
        device_pixel_ratio,
        tint_color=None,
    )
    return QIcon(pixmap)


class FloatingToolbarWindow(QWidget):
    """Floating draggable toolbar palette providing tool selection and canvas actions."""

    tool_changed: Signal = Signal(object)
    undo_requested: Signal = Signal()
    redo_requested: Signal = Signal()
    clear_all_requested: Signal = Signal()
    crosshair_opacity_changed: Signal = Signal(int)
    pen_size_changed: Signal = Signal(int)
    ruler_size_changed: Signal = Signal(int)
    section_eraser_radius_changed: Signal = Signal(int)
    hide_all_toggled: Signal = Signal(bool)
    hide_pen_toggled: Signal = Signal(bool)
    hide_rulers_toggled: Signal = Signal(bool)
    hide_crosshairs_toggled: Signal = Signal(bool)
    settings_requested: Signal = Signal()
    presets_requested: Signal = Signal()
    effective_size_changed: Signal = Signal(object, object)

    def __init__(
        self,
        parent_widget: QWidget | None = None,
        *,
        theme: ThemeMode = ThemeMode.DARK,
        toolbar_size: ToolbarSize = ToolbarSize.MEDIUM,
        custom_toolbar_scale_percent: int = DEFAULT_TOOLBAR_SCALE_PERCENT,
        hotkey_bindings: HotkeyBindings | None = None,
    ) -> None:
        """Initialize the floating toolbar window.

        Args:
            parent_widget: Optional parent widget.
            theme: Initial UI chrome ``ThemeMode`` (ADR 7).
            toolbar_size: Initial requested ``ToolbarSize`` preset or ``CUSTOM`` (ADR 8).
            custom_toolbar_scale_percent: Requested scale percentage in ``[50, 250]``
                used when ``toolbar_size`` is ``ToolbarSize.CUSTOM``.
            hotkey_bindings: Optional active ``HotkeyBindings`` for dynamic tooltips
                and flyout checkbox labels (ADR 17).
        """
        super().__init__(parent_widget)

        self.setWindowTitle("OSPR Toolbar")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._mouse_drag_start_position: QPoint = QPoint()
        self._tool_buttons: dict[ToolType, QPushButton] = {}
        self._all_buttons: list[QPushButton] = []
        self._button_icon_files: dict[QPushButton, str] = {}
        self._separators: list[QFrame] = []
        self._visibility_state: MarkingVisibilityState = MarkingVisibilityState()
        self._hotkey_bindings: HotkeyBindings = (
            hotkey_bindings if hotkey_bindings is not None else HotkeyBindings()
        )
        self._current_palette: ThemePalette = get_theme_palette(theme)
        self._current_size: ToolbarSize = toolbar_size
        self._requested_scale_percent: int = clamp_toolbar_scale_percent(
            custom_toolbar_scale_percent
        )
        self._effective_size: ToolbarSize = toolbar_size
        self._effective_scale_percent: int = (
            self._requested_scale_percent
            if toolbar_size is ToolbarSize.CUSTOM
            else TOOLBAR_SIZE_TO_PERCENT[toolbar_size]
        )
        self._last_dpr: float = max(1.0, float(self.devicePixelRatioF()))
        self._connected_screens: set[QScreen] = set()

        self._initialize_user_interface()
        self._effective_size, self._effective_scale_percent = (
            self._resolve_effective_state(
                self._current_size,
                self._requested_scale_percent,
                screen=QApplication.primaryScreen(),
            )
        )
        self._apply_appearance(
            self._current_palette,
            self.current_metrics,
        )
        self._position_toolbar_on_screen()
        self._connect_screen_signals()

    @property
    def current_palette(self) -> ThemePalette:
        """Return the active ``ThemePalette`` applied to the toolbar."""
        return self._current_palette

    @property
    def requested_toolbar_size(self) -> ToolbarSize:
        """Return the user's requested ``ToolbarSize`` preset or ``CUSTOM``."""
        return self._current_size

    @property
    def effective_toolbar_size(self) -> ToolbarSize:
        """Return the active screen-clamped ``ToolbarSize`` preset or ``CUSTOM``."""
        return self._effective_size

    @property
    def requested_scale_percent(self) -> int:
        """Return the requested custom scale percentage (clamped to ``[50, 250]``)."""
        return self._requested_scale_percent

    @property
    def effective_scale_percent(self) -> int:
        """Return the effective rendered toolbar scale percentage after clamping."""
        return self._effective_scale_percent

    @property
    def current_metrics(self) -> ToolbarMetrics:
        """Return the ``ToolbarMetrics`` currently applied to the toolbar."""
        return get_toolbar_metrics(
            self._effective_size,
            self._effective_scale_percent,
        )

    @property
    def separators(self) -> tuple[QFrame, ...]:
        """Return the horizontal separator frames on the toolbar."""
        return tuple(self._separators)

    @property
    def all_buttons(self) -> tuple[QPushButton, ...]:
        """Return all toolbar push buttons in vertical layout order."""
        return tuple(self._all_buttons)

    @property
    def drag_handle(self) -> QLabel:
        """Return the toolbar drag handle label."""
        return self._drag_handle

    @property
    def standby_button(self) -> QPushButton:
        """Return the Pointer / Standby toggle button."""
        return self._standby_button

    @property
    def draw_button(self) -> QPushButton:
        """Return the Draw toggle button."""
        return self._draw_button

    @property
    def ruler_button(self) -> QPushButton:
        """Return the Ruler toggle button."""
        return self._ruler_button

    @property
    def crosshair_button(self) -> QPushButton:
        """Return the Crosshair toggle button."""
        return self._crosshair_button

    @property
    def eraser_button(self) -> QPushButton:
        """Return the whole-stroke Eraser toggle button."""
        return self._eraser_button

    @property
    def section_eraser_button(self) -> QPushButton:
        """Return the partial-stroke Section Eraser toggle button."""
        return self._section_eraser_button

    @property
    def hide_all_button(self) -> QPushButton:
        """Return the global Hide All Markings eye toggle button."""
        return self._hide_all_button

    @property
    def undo_button(self) -> QPushButton:
        """Return the Undo action button."""
        return self._undo_button

    @property
    def redo_button(self) -> QPushButton:
        """Return the Redo action button."""
        return self._redo_button

    @property
    def clear_all_button(self) -> QPushButton:
        """Return the Clear All action button."""
        return self._clear_all_button

    @property
    def presets_button(self) -> QPushButton:
        """Return the non-checkable Presets button in the bottom utility group (ADR 1)."""
        return self._presets_button

    @property
    def settings_button(self) -> QPushButton:
        """Return the non-checkable Settings button in the bottom utility group."""
        return self._settings_button

    @property
    def draw_context_popup(self) -> ToolContextPopup:
        """Return the left-anchored right-click flyout popup for the Draw button."""
        return self._draw_context_popup

    @property
    def ruler_context_popup(self) -> ToolContextPopup:
        """Return the left-anchored right-click flyout popup for the Ruler button."""
        return self._ruler_context_popup

    @property
    def crosshair_context_popup(self) -> ToolContextPopup:
        """Return the left-anchored right-click flyout popup for the Crosshair button."""
        return self._crosshair_context_popup

    @property
    def section_eraser_context_popup(self) -> SectionEraserPopup:
        """Return the left-anchored right-click radius popup for Section Eraser."""
        return self._section_eraser_context_popup

    @property
    def visibility_state(self) -> MarkingVisibilityState:
        """Return the last synchronized MarkingVisibilityState."""
        return self._visibility_state

    @property
    def active_tool(self) -> ToolType | None:
        """Return the currently checked ToolType, or None if no tool is selected."""
        for tool_type, button in self._tool_buttons.items():
            if button.isChecked():
                return tool_type
        return None

    def _create_toolbar_button(
        self,
        icon_filename: str,
        accessible_name: str,
        tooltip_text: str,
        checkable: bool,
    ) -> QPushButton:
        """Create a toolbar button tracked for unified theme and size updates."""
        button: QPushButton = QPushButton("", self)
        button.setAccessibleName(accessible_name)
        button.setCheckable(checkable)
        button.setToolTip(tooltip_text)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._all_buttons.append(button)
        self._button_icon_files[button] = icon_filename
        return button

    def _initialize_user_interface(self) -> None:
        """Initialize layout, drag handle, tool toggle buttons, and history action buttons."""
        self._layout: QVBoxLayout = QVBoxLayout(self)
        self._layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)

        self._drag_handle: QLabel = QLabel(self)
        self._drag_handle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drag_handle.setAccessibleName("Drag Handle")
        self._drag_handle.setToolTip("Drag to move toolbar")
        self._drag_handle.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        self._layout.addWidget(self._drag_handle)

        # Dedicated Pointer / Standby (Deselect) button kept outside _tool_buttons
        self._standby_button: QPushButton = self._create_toolbar_button(
            "pointer.svg",
            "Pointer / Standby",
            "Pointer / Standby — Click to deselect active tool and click through",
            checkable=True,
        )
        self._standby_button.setObjectName("standbyButton")

        # Tool toggle buttons
        self._draw_button: QPushButton = self._create_toolbar_button(
            "draw.svg",
            "Draw",
            "Draw (F1) — Hold Shift for 45° straight lines; Scroll / Alt+Right-Drag / Right-click for size & hide (click again to deselect)",
            checkable=True,
        )
        self._ruler_button: QPushButton = self._create_toolbar_button(
            "ruler.svg",
            "Ruler",
            "Ruler (F2) — Hold Shift for vertical (physical px); Scroll / Alt+Right-Drag / Right-click for size & hide (click again to deselect)",
            checkable=True,
        )
        self._crosshair_button: QPushButton = self._create_toolbar_button(
            "crosshair.svg",
            "Crosshair",
            "Full-Screen Crosshair (F4) — Ctrl + Scroll to resize lines, Right-click for opacity & visibility (click again to deselect)",
            checkable=True,
        )
        self._eraser_button: QPushButton = self._create_toolbar_button(
            "eraserFull.svg",
            "Eraser",
            "Eraser (Whole Stroke) — Click or drag to delete entire strokes (click again to deselect)",
            checkable=True,
        )
        self._section_eraser_button: QPushButton = self._create_toolbar_button(
            "eraser.svg",
            "Section Eraser",
            "Section Eraser — Drag to erase parts of strokes (Scroll / Alt+Right-Drag / Right-click for radius; click again to deselect)",
            checkable=True,
        )

        self._tool_buttons = {
            ToolType.DRAW: self._draw_button,
            ToolType.RULER: self._ruler_button,
            ToolType.CROSSHAIR: self._crosshair_button,
            ToolType.ERASER: self._eraser_button,
            ToolType.SECTION_ERASER: self._section_eraser_button,
        }

        # Separator between tool toggles and history/canvas actions
        separator: QFrame = QFrame(self)
        separator.setFrameShape(QFrame.Shape.HLine)

        # Global non-destructive Hide All Markings eye toggle (kept outside _tool_buttons)
        self._eye_open_icon: QIcon = QIcon()
        self._eye_closed_icon: QIcon = QIcon()
        self._hide_all_button: QPushButton = self._create_toolbar_button(
            "eye.svg",
            "Hide All Markings",
            "Hide All Markings (F5)",
            checkable=True,
        )
        self._hide_all_button.setObjectName("hideAllButton")

        # History & canvas action buttons (Undo/Redo strictly button-only; no hotkeys)
        self._undo_button: QPushButton = self._create_toolbar_button(
            "undo.svg",
            "Undo",
            "Undo",
            checkable=False,
        )
        self._redo_button: QPushButton = self._create_toolbar_button(
            "redo.svg",
            "Redo",
            "Redo",
            checkable=False,
        )
        self._clear_all_button: QPushButton = self._create_toolbar_button(
            "clear.svg",
            "Clear All",
            "Clear All Strokes (F3)",
            checkable=False,
        )

        # Second separator isolating the bottom utility group (ADRs 1 & 5)
        utility_separator: QFrame = QFrame(self)
        utility_separator.setFrameShape(QFrame.Shape.HLine)
        self._separators = [separator, utility_separator]

        # Presets button (non-checkable; no global hotkey per ADR 1)
        self._presets_button: QPushButton = self._create_toolbar_button(
            "presets.svg",
            "Presets",
            "Presets & Quick-Load Slots",
            checkable=False,
        )

        # Settings button (non-checkable; intentionally has no global hotkey)
        self._settings_button: QPushButton = self._create_toolbar_button(
            "settings.svg",
            "Settings",
            "Settings",
            checkable=False,
        )

        # Shared left-anchored right-click flyout menus (ADRs 12, 13 & 16)
        self._draw_context_popup: ToolContextPopup = ToolContextPopup(
            "Hide Pen (F6)",
            include_size_slider=True,
            size_slider_title="Pen Size",
            initial_size=DEFAULT_STROKE_LINE_WIDTH,
            min_size=MIN_STROKE_LINE_WIDTH,
            max_size=MAX_STROKE_LINE_WIDTH,
            accent_color="#ef4444",
            parent=self,
        )
        self._ruler_context_popup: ToolContextPopup = ToolContextPopup(
            "Hide Rulers (F7)",
            include_size_slider=True,
            size_slider_title="Ruler Size",
            initial_size=DEFAULT_STROKE_LINE_WIDTH,
            min_size=MIN_STROKE_LINE_WIDTH,
            max_size=MAX_STROKE_LINE_WIDTH,
            accent_color="#0ea5e9",
            parent=self,
        )
        self._crosshair_context_popup: ToolContextPopup = ToolContextPopup(
            "Hide Crosshairs (F8)",
            include_opacity_slider=True,
            initial_opacity=DEFAULT_CROSSHAIR_OPACITY,
            parent=self,
        )
        self._section_eraser_context_popup: SectionEraserPopup = SectionEraserPopup(
            initial_radius=DEFAULT_SECTION_ERASER_RADIUS,
            parent=self,
        )
        self._context_popups: tuple[ToolContextPopup, ...] = (
            self._draw_context_popup,
            self._ruler_context_popup,
            self._crosshair_context_popup,
        )
        self._all_context_popups: tuple[QFrame, ...] = (
            self._draw_context_popup,
            self._ruler_context_popup,
            self._crosshair_context_popup,
            self._section_eraser_context_popup,
        )

        self._draw_button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._ruler_button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._crosshair_button.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        self._section_eraser_button.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        self._draw_button.customContextMenuRequested.connect(
            lambda _pos: self._toggle_tool_context_popup(
                self._draw_button, self._draw_context_popup
            )
        )
        self._ruler_button.customContextMenuRequested.connect(
            lambda _pos: self._toggle_tool_context_popup(
                self._ruler_button, self._ruler_context_popup
            )
        )
        self._crosshair_button.customContextMenuRequested.connect(
            lambda _pos: self._toggle_tool_context_popup(
                self._crosshair_button, self._crosshair_context_popup
            )
        )
        self._section_eraser_button.customContextMenuRequested.connect(
            lambda _pos: self._toggle_tool_context_popup(
                self._section_eraser_button, self._section_eraser_context_popup
            )
        )

        self._draw_context_popup.hide_toggled.connect(self.hide_pen_toggled.emit)
        self._draw_context_popup.size_changed.connect(self.pen_size_changed.emit)
        self._ruler_context_popup.hide_toggled.connect(self.hide_rulers_toggled.emit)
        self._ruler_context_popup.size_changed.connect(self.ruler_size_changed.emit)
        self._crosshair_context_popup.hide_toggled.connect(
            self.hide_crosshairs_toggled.emit
        )
        self._crosshair_context_popup.opacity_changed.connect(
            self.crosshair_opacity_changed.emit
        )
        self._section_eraser_context_popup.radius_changed.connect(
            self.section_eraser_radius_changed.emit
        )

        # Undo and Redo start visually dimmed and disabled until history exists
        self.set_history_state(can_undo=False, can_redo=False)

        # Wire Standby and tool toggle buttons
        self._standby_button.toggled.connect(self._on_standby_button_toggled)
        self._draw_button.toggled.connect(
            lambda checked: self._on_tool_button_toggled(ToolType.DRAW, checked)
        )
        self._ruler_button.toggled.connect(
            lambda checked: self._on_tool_button_toggled(ToolType.RULER, checked)
        )
        self._crosshair_button.toggled.connect(
            lambda checked: self._on_tool_button_toggled(ToolType.CROSSHAIR, checked)
        )
        self._eraser_button.toggled.connect(
            lambda checked: self._on_tool_button_toggled(ToolType.ERASER, checked)
        )
        self._section_eraser_button.toggled.connect(
            lambda checked: self._on_tool_button_toggled(
                ToolType.SECTION_ERASER, checked
            )
        )

        # Wire visibility and action buttons
        self._hide_all_button.toggled.connect(self._on_hide_all_button_toggled)
        self._undo_button.clicked.connect(self.undo_requested.emit)
        self._redo_button.clicked.connect(self.redo_requested.emit)
        self._clear_all_button.clicked.connect(self.clear_all_requested.emit)
        self._presets_button.clicked.connect(self.presets_requested.emit)
        self._settings_button.clicked.connect(self.settings_requested.emit)

        for widget in (
            self._standby_button,
            self._draw_button,
            self._ruler_button,
            self._crosshair_button,
            self._eraser_button,
            self._section_eraser_button,
            separator,
            self._hide_all_button,
            self._undo_button,
            self._redo_button,
            self._clear_all_button,
            utility_separator,
            self._presets_button,
            self._settings_button,
        ):
            self._layout.addWidget(widget)

        self._sync_hotkey_labels()
        self._sync_standby_button()

    def _active_screen(
        self, *, excluded_screen: QScreen | None = None
    ) -> QScreen | None:
        """Resolve the display screen currently hosting the toolbar."""
        center_screen: QScreen | None = QApplication.screenAt(
            self.frameGeometry().center()
        )
        if center_screen is not None and center_screen is not excluded_screen:
            return center_screen
        widget_screen: QScreen | None = self.screen()
        if widget_screen is not None and widget_screen is not excluded_screen:
            return widget_screen
        primary: QScreen | None = QApplication.primaryScreen()
        if primary is not None and primary is not excluded_screen:
            return primary
        for candidate in QApplication.screens():
            if candidate is not excluded_screen:
                return candidate
        return None

    def _available_bounds_for_screen(self, screen: QScreen | None) -> QRect:
        """Return usable ``availableGeometry()`` for ``screen``, with safe fallback."""
        if screen is not None:
            available: QRect = screen.availableGeometry()
            if not available.isEmpty():
                return available
            geometry: QRect = screen.geometry()
            if not geometry.isEmpty():
                return geometry
        return QRect(0, 0, 1920, 1080)

    def _resolve_effective_state(
        self,
        requested_size: ToolbarSize,
        requested_scale_percent: int,
        *,
        screen: QScreen | None = None,
        excluded_screen: QScreen | None = None,
    ) -> tuple[ToolbarSize, int]:
        """Compute viewport-clamped ``(effective_size, effective_scale_percent)``."""
        target_screen: QScreen | None = (
            screen
            if screen is not None and screen is not excluded_screen
            else self._active_screen(excluded_screen=excluded_screen)
        )
        bounds: QRect = self._available_bounds_for_screen(target_screen)
        if requested_size is ToolbarSize.CUSTOM:
            effective_percent: int = resolve_effective_custom_scale_percent(
                requested_percent=requested_scale_percent,
                button_count=len(self._all_buttons),
                separator_count=len(self._separators),
                available_height=bounds.height(),
                available_width=bounds.width(),
                margin=_EFFECTIVE_HEIGHT_MARGIN,
            )
            if effective_percent < requested_scale_percent:
                log_once(
                    _LOGGER,
                    logging.WARNING,
                    f"toolbar_custom_stepdown:{requested_scale_percent}->{effective_percent}",
                    "Toolbar custom scale automatically stepped down to fit display.",
                    event="toolbar_size_stepped_down",
                    fields={
                        "requested_size": ToolbarSize.CUSTOM.value,
                        "effective_size": ToolbarSize.CUSTOM.value,
                        "requested_percent": requested_scale_percent,
                        "effective_percent": effective_percent,
                    },
                )
            return ToolbarSize.CUSTOM, effective_percent

        effective_preset: ToolbarSize = resolve_effective_toolbar_size(
            requested=requested_size,
            button_count=len(self._all_buttons),
            separator_count=len(self._separators),
            available_height=bounds.height(),
            available_width=bounds.width(),
            margin=_EFFECTIVE_HEIGHT_MARGIN,
        )
        if effective_preset is not requested_size:
            log_once(
                _LOGGER,
                logging.WARNING,
                f"toolbar_preset_stepdown:{requested_size.value}->{effective_preset.value}",
                "Toolbar size preset automatically stepped down to fit display.",
                event="toolbar_size_stepped_down",
                fields={
                    "requested_size": requested_size.value,
                    "effective_size": effective_preset.value,
                    "requested_percent": TOOLBAR_SIZE_TO_PERCENT[requested_size],
                    "effective_percent": TOOLBAR_SIZE_TO_PERCENT[effective_preset],
                },
            )
        return effective_preset, TOOLBAR_SIZE_TO_PERCENT[effective_preset]

    def _dismiss_open_popups(self) -> None:
        """Hide any open right-click flyout popups so they never drift off resized buttons."""
        for popup in self._all_context_popups:
            if popup.isVisible():
                popup.hide()

    def _apply_context_popup_themes(self, palette: ThemePalette) -> None:
        """Forward semantic chrome colors (with per-tool accents) to all 4 flyout popups."""
        shared_kwargs: dict[str, str] = {
            "bg_color": palette.popup_bg,
            "border_color": palette.popup_border,
            "text_color": palette.popup_text,
            "muted_text_color": palette.popup_muted_text,
            "divider_color": palette.popup_divider,
            "slider_groove_color": palette.popup_slider_groove,
            "slider_handle_bg": palette.popup_slider_handle_bg,
            "slider_handle_hover_bg": palette.popup_slider_handle_hover_bg,
            "checkbox_border_color": palette.popup_checkbox_border,
            "checkbox_bg_color": palette.popup_checkbox_bg,
        }
        self._draw_context_popup.apply_theme(
            accent_color=palette.popup_draw_accent, **shared_kwargs
        )
        self._ruler_context_popup.apply_theme(
            accent_color=palette.popup_ruler_accent, **shared_kwargs
        )
        self._crosshair_context_popup.apply_theme(
            accent_color=palette.popup_accent, **shared_kwargs
        )
        self._section_eraser_context_popup.apply_theme(
            accent_color=palette.popup_eraser_accent, **shared_kwargs
        )

    def _apply_appearance(
        self,
        palette: ThemePalette,
        metrics: ToolbarMetrics,
    ) -> None:
        """Apply theme colors and logical-pixel size metrics together (ADRs 7 & 8)."""
        dpr: float = max(1.0, float(self.devicePixelRatioF()))
        self._last_dpr = dpr

        button_stylesheet: str = build_toolbar_button_stylesheet(palette, metrics)
        handle_stylesheet: str = build_drag_handle_stylesheet(palette, metrics)
        separator_stylesheet: str = build_separator_stylesheet(palette)

        icon_logical_size: QSize = QSize(
            metrics.button_icon_size, metrics.button_icon_size
        )
        handle_icon_logical_size: QSize = QSize(
            metrics.handle_icon_size, metrics.handle_icon_size
        )

        self._layout.setContentsMargins(
            metrics.margin,
            metrics.margin,
            metrics.margin,
            metrics.margin,
        )
        self._layout.setSpacing(metrics.spacing)

        self._drag_handle.setFixedSize(metrics.button_size, metrics.handle_height)
        self._drag_handle.setPixmap(
            _load_tinted_svg_pixmap(
                "dotsDragHandle.svg",
                handle_icon_logical_size,
                dpr,
                tint_color=None,
            )
        )
        self._drag_handle.setStyleSheet(handle_stylesheet)

        for sep in self._separators:
            sep.setFixedHeight(metrics.separator_height)
            sep.setStyleSheet(separator_stylesheet)

        self._eye_open_icon = _build_svg_icon("eye.svg", icon_logical_size, dpr)
        self._eye_closed_icon = _build_svg_icon("eyeClosed.svg", icon_logical_size, dpr)

        for button in self._all_buttons:
            button.setFixedSize(metrics.button_size, metrics.button_size)
            button.setIconSize(icon_logical_size)
            button.setStyleSheet(button_stylesheet)
            if button is self._hide_all_button:
                continue
            button.setIcon(
                _build_svg_icon(
                    self._button_icon_files[button],
                    icon_logical_size,
                    dpr,
                )
            )

        self._sync_hide_all_button_appearance(self._visibility_state.hide_all)
        self._apply_context_popup_themes(palette)

        self._layout.activate()
        self.adjustSize()
        hint: QSize = self.sizeHint()
        if hint.isValid():
            self.resize(hint)

    def apply_theme(self, palette: ThemePalette) -> None:
        """Apply a new ``ThemePalette`` live without altering toolbar size metrics."""
        self._current_palette = palette
        self._apply_appearance(self._current_palette, self.current_metrics)

    def apply_size(
        self,
        size: ToolbarSize,
        custom_scale_percent: int | None = None,
    ) -> None:
        """Apply a requested preset or custom scale live with viewport clamping."""
        previous_requested: ToolbarSize = self._current_size
        previous_requested_percent: int = self._requested_scale_percent
        previous_effective: ToolbarSize = self._effective_size
        previous_effective_percent: int = self._effective_scale_percent
        previous_rect: QRect = self.frameGeometry()

        self._current_size = size
        if custom_scale_percent is not None:
            self._requested_scale_percent = clamp_toolbar_scale_percent(
                custom_scale_percent
            )
        target_screen: QScreen | None = self._active_screen()
        new_effective, new_effective_percent = self._resolve_effective_state(
            self._current_size,
            self._requested_scale_percent,
            screen=target_screen,
        )
        metrics_changed: bool = (
            new_effective is not previous_effective
            or new_effective_percent != previous_effective_percent
        )
        self._effective_size = new_effective
        self._effective_scale_percent = new_effective_percent

        if metrics_changed:
            self._dismiss_open_popups()

        self._apply_appearance(self._current_palette, self.current_metrics)

        bounds: QRect = self._available_bounds_for_screen(target_screen)
        clamped_pos: QPoint = compute_clamped_position(
            current_rect=previous_rect,
            new_size=self.size(),
            available_bounds=bounds,
            margin=_CLAMP_SCREEN_MARGIN,
        )
        if clamped_pos != self.pos():
            self.move(clamped_pos)

        if (
            self._current_size is not previous_requested
            or self._requested_scale_percent != previous_requested_percent
            or self._effective_size is not previous_effective
            or self._effective_scale_percent != previous_effective_percent
        ):
            log_event(
                _LOGGER,
                logging.DEBUG,
                "toolbar_size_applied",
                "Applied toolbar sizing and screen clamp.",
                fields={
                    "requested_size": self._current_size.value,
                    "effective_size": self._effective_size.value,
                    "requested_percent": self._requested_scale_percent,
                    "effective_percent": self._effective_scale_percent,
                },
            )
            self.effective_size_changed.emit(self._current_size, self._effective_size)

    def _reclamp_to_screen(
        self,
        *,
        excluded_screen: QScreen | None = None,
    ) -> None:
        """Re-evaluate effective size, HiDPI icon DPR, and screen clamping."""
        target_screen: QScreen | None = self._active_screen(
            excluded_screen=excluded_screen
        )
        previous_effective: ToolbarSize = self._effective_size
        previous_effective_percent: int = self._effective_scale_percent
        previous_rect: QRect = self.frameGeometry()

        new_effective, new_effective_percent = self._resolve_effective_state(
            self._current_size,
            self._requested_scale_percent,
            screen=target_screen,
            excluded_screen=excluded_screen,
        )
        metrics_changed: bool = (
            new_effective is not previous_effective
            or new_effective_percent != previous_effective_percent
        )
        new_dpr: float = max(1.0, float(self.devicePixelRatioF()))
        if metrics_changed or new_dpr != self._last_dpr:
            if metrics_changed:
                self._dismiss_open_popups()
            self._effective_size = new_effective
            self._effective_scale_percent = new_effective_percent
            self._apply_appearance(self._current_palette, self.current_metrics)

        bounds: QRect = self._available_bounds_for_screen(target_screen)
        clamped_pos: QPoint = compute_clamped_position(
            current_rect=previous_rect,
            new_size=self.size(),
            available_bounds=bounds,
            margin=_CLAMP_SCREEN_MARGIN,
        )
        if clamped_pos != self.pos():
            self._dismiss_open_popups()
            self.move(clamped_pos)

        if metrics_changed:
            self.effective_size_changed.emit(self._current_size, self._effective_size)

    def _connect_screen_signals(self) -> None:
        """Keep effective size and position clamped when monitors change topology."""
        qt_app = QApplication.instance()
        if not isinstance(qt_app, QApplication):
            return
        qt_app.screenAdded.connect(
            self._on_screen_added, Qt.ConnectionType.UniqueConnection
        )
        qt_app.screenRemoved.connect(
            self._on_screen_removed, Qt.ConnectionType.UniqueConnection
        )
        for screen in qt_app.screens():
            self._connect_single_screen(screen)

    def _connect_single_screen(self, screen: QScreen) -> None:
        """Attach geometry listeners to a single display screen once."""
        if screen in self._connected_screens:
            return
        self._connected_screens.add(screen)
        screen.geometryChanged.connect(
            self._on_screen_geometry_changed, Qt.ConnectionType.UniqueConnection
        )
        screen.availableGeometryChanged.connect(
            self._on_screen_geometry_changed, Qt.ConnectionType.UniqueConnection
        )

    def _on_screen_added(self, screen: QScreen) -> None:
        """Watch newly connected displays for future resolution/taskbar changes."""
        self._connect_single_screen(screen)
        self._reclamp_to_screen()

    def _on_screen_removed(self, screen: QScreen) -> None:
        """Re-clamp onto a remaining display when a monitor is unplugged."""
        self._connected_screens.discard(screen)
        self._reclamp_to_screen(excluded_screen=screen)

    def _on_screen_geometry_changed(self, _geometry: QRect) -> None:
        """Re-clamp effective size and position when display bounds or taskbar change."""
        self._reclamp_to_screen()

    def _sync_standby_button(self) -> None:
        """Keep standby_button checked whenever no interactive tool is active."""
        should_be_checked: bool = self.active_tool is None
        if self._standby_button.isChecked() != should_be_checked:
            self._standby_button.blockSignals(True)
            self._standby_button.setChecked(should_be_checked)
            self._standby_button.blockSignals(False)

    def _on_standby_button_toggled(self, checked: bool) -> None:
        """Deselect any active tool when checked, or keep checked when already in Standby."""
        if checked:
            self.select_tool(None)
            return
        self._sync_standby_button()

    def _on_tool_button_toggled(self, tool_type: ToolType, checked: bool) -> None:
        """Enforce mutual exclusion between Eraser and drawing tools, and emit tool_changed."""
        if checked:
            for other_type, other_button in self._tool_buttons.items():
                if other_type is not tool_type and other_button.isChecked():
                    other_button.blockSignals(True)
                    other_button.setChecked(False)
                    other_button.blockSignals(False)

        self._sync_standby_button()
        self.tool_changed.emit(self.active_tool)

    def select_tool(self, tool_type: ToolType | None) -> None:
        """Programmatically select a tool, or pass None to deselect all tools (STANDBY).

        Args:
            tool_type: The ToolType to activate, or None to deselect everything.
        """
        previous_tool: ToolType | None = self.active_tool
        for candidate_type, button in self._tool_buttons.items():
            should_check: bool = candidate_type is tool_type
            if button.isChecked() != should_check:
                button.blockSignals(True)
                button.setChecked(should_check)
                button.blockSignals(False)

        self._sync_standby_button()
        new_tool: ToolType | None = self.active_tool
        if new_tool is not previous_tool:
            self.tool_changed.emit(new_tool)

    def toggle_tool(self, tool_type: ToolType) -> None:
        """Toggle a specific tool button on or off."""
        button: QPushButton = self._tool_buttons[tool_type]
        button.toggle()

    def set_hotkey_bindings(self, bindings: HotkeyBindings) -> None:
        """Update toolbar tooltips and flyout labels live when keybinds change (ADR 17)."""
        self._hotkey_bindings = bindings
        self._sync_hotkey_labels()

    def _sync_hotkey_labels(self) -> None:
        """Refresh all hotkey-bearing tooltips and ToolContextPopup labels."""
        active: HotkeyBindings = self._hotkey_bindings
        draw_key: str = format_hotkey_key(active.toggle_drawing)
        ruler_key: str = format_hotkey_key(active.toggle_ruler)
        clear_key: str = format_hotkey_key(active.clear_all)
        crosshair_key: str = format_hotkey_key(active.toggle_crosshair)
        hide_all_key: str = format_hotkey_key(active.toggle_hide_all)
        hide_pen_key: str = format_hotkey_key(active.toggle_hide_pen)
        hide_ruler_key: str = format_hotkey_key(active.toggle_hide_ruler)
        hide_crosshair_key: str = format_hotkey_key(active.toggle_hide_crosshair)

        self._draw_button.setToolTip(
            f"Draw ({draw_key}) — Hold Shift for 45° straight lines; "
            "Scroll / Alt+Right-Drag / Right-click for size & hide "
            "(click again to deselect)"
        )
        self._ruler_button.setToolTip(
            f"Ruler ({ruler_key}) — Hold Shift for vertical (physical px); "
            "Scroll / Alt+Right-Drag / Right-click for size & hide "
            "(click again to deselect)"
        )
        self._crosshair_button.setToolTip(
            f"Full-Screen Crosshair ({crosshair_key}) — Ctrl + Scroll to resize lines, "
            "Right-click for opacity & visibility (click again to deselect)"
        )
        self._clear_all_button.setToolTip(f"Clear All Strokes ({clear_key})")

        self._draw_context_popup.set_hide_checkbox_label(f"Hide Pen ({hide_pen_key})")
        self._ruler_context_popup.set_hide_checkbox_label(
            f"Hide Rulers ({hide_ruler_key})"
        )
        self._crosshair_context_popup.set_hide_checkbox_label(
            f"Hide Crosshairs ({hide_crosshair_key})"
        )
        hidden_note: str = f"All markings hidden ({hide_all_key})"
        for popup in self._context_popups:
            popup.set_all_hidden_note_text(hidden_note)

        self._sync_hide_all_button_appearance(self._visibility_state.hide_all)

    def _sync_hide_all_button_appearance(self, hidden: bool) -> None:
        """Update hide_all_button icon, accessible name, tooltip, and popup notes."""
        hide_all_key: str = format_hotkey_key(self._hotkey_bindings.toggle_hide_all)
        if hidden:
            self._hide_all_button.setIcon(self._eye_closed_icon)
            self._hide_all_button.setAccessibleName("Show All Markings")
            self._hide_all_button.setToolTip(
                f"Show All Markings ({hide_all_key}) — Markings hidden"
            )
        else:
            self._hide_all_button.setIcon(self._eye_open_icon)
            self._hide_all_button.setAccessibleName("Hide All Markings")
            self._hide_all_button.setToolTip(f"Hide All Markings ({hide_all_key})")

        for popup in self._context_popups:
            popup.set_all_hidden_note_visible(hidden)

    def _on_hide_all_button_toggled(self, checked: bool) -> None:
        """Toggle global marking visibility without changing active_tool or OverlayMode."""
        is_hidden: bool = bool(checked)
        self._visibility_state = MarkingVisibilityState(
            hide_all=is_hidden,
            hide_pen=self._visibility_state.hide_pen,
            hide_rulers=self._visibility_state.hide_rulers,
            hide_crosshairs=self._visibility_state.hide_crosshairs,
        )
        self._sync_hide_all_button_appearance(is_hidden)
        self.hide_all_toggled.emit(is_hidden)

    def _toggle_tool_context_popup(
        self,
        anchor_button: QPushButton,
        popup: ToolContextPopup | SectionEraserPopup,
    ) -> None:
        """Toggle a left-anchored tool flyout popup without toggling active_tool."""
        for other_popup in self._all_context_popups:
            if other_popup is not popup and other_popup.isVisible():
                other_popup.hide()

        if popup.isVisible():
            popup.hide()
            return

        popup.show_anchored_to(anchor_button, self)

    def set_visibility_state(self, state: MarkingVisibilityState) -> None:
        """Synchronize the eye button and all tool right-click checkboxes with ``state``."""
        self._visibility_state = state

        if self._hide_all_button.isChecked() != state.hide_all:
            self._hide_all_button.blockSignals(True)
            self._hide_all_button.setChecked(state.hide_all)
            self._hide_all_button.blockSignals(False)

        self._sync_hide_all_button_appearance(state.hide_all)
        self._draw_context_popup.set_category_hidden(state.hide_pen)
        self._ruler_context_popup.set_category_hidden(state.hide_rulers)
        self._crosshair_context_popup.set_category_hidden(state.hide_crosshairs)

    def set_crosshair_opacity(self, opacity_percent: int) -> None:
        """Synchronize the crosshair opacity slider readout without emitting signals."""
        self._crosshair_context_popup.set_opacity(opacity_percent)

    def set_pen_size(self, line_width: int | float) -> None:
        """Synchronize the pen-size slider readout without emitting signals."""
        self._draw_context_popup.set_stroke_size(line_width)

    def set_ruler_size(self, line_width: int | float) -> None:
        """Synchronize the ruler-size slider readout without emitting signals."""
        self._ruler_context_popup.set_stroke_size(line_width)

    def set_section_eraser_radius(self, radius: float) -> None:
        """Synchronize the section-eraser radius slider readout without emitting signals."""
        self._section_eraser_context_popup.set_radius(radius)

    def set_history_state(self, can_undo: bool, can_redo: bool) -> None:
        """Enable or disable (and visually dim) the Undo and Redo buttons.

        Args:
            can_undo: True when the undo stack is non-empty.
            can_redo: True when the redo stack is non-empty.
        """
        self._undo_button.setEnabled(can_undo)
        self._redo_button.setEnabled(can_redo)

    def _position_toolbar_on_screen(self) -> None:
        """Position the toolbar along the right edge of the primary available area."""
        bounds: QRect = self._available_bounds_for_screen(QApplication.primaryScreen())
        hint: QSize = self.sizeHint()
        toolbar_size: QSize = hint if hint.isValid() else self.size()
        target_pos: QPoint = compute_initial_toolbar_position(
            toolbar_size=toolbar_size,
            available_bounds=bounds,
            margin=_INITIAL_SCREEN_MARGIN,
        )
        self.move(target_pos)

    def mousePressEvent(self, mouse_event: QMouseEvent) -> None:
        """Handle mouse press events to initialize window dragging.

        Args:
            mouse_event: The Qt mouse event.
        """
        if mouse_event.button() == Qt.MouseButton.LeftButton:
            global_mouse_position: QPoint = mouse_event.globalPosition().toPoint()
            top_left_window_corner: QPoint = self.frameGeometry().topLeft()
            self._mouse_drag_start_position = (
                global_mouse_position - top_left_window_corner
            )
            mouse_event.accept()

    def mouseMoveEvent(self, mouse_event: QMouseEvent) -> None:
        """Handle mouse move events to reposition the toolbar during dragging.

        Args:
            mouse_event: The Qt mouse event.
        """
        if (
            mouse_event.buttons() & Qt.MouseButton.LeftButton
            and not self._mouse_drag_start_position.isNull()
        ):
            global_mouse_position: QPoint = mouse_event.globalPosition().toPoint()
            new_window_position: QPoint = (
                global_mouse_position - self._mouse_drag_start_position
            )
            self.move(new_window_position)
            mouse_event.accept()

    def closeEvent(self, event: QCloseEvent) -> None:
        """Hide any open context popups cleanly when the toolbar closes."""
        for popup in self._all_context_popups:
            if popup.isVisible():
                popup.hide()
        super().closeEvent(event)

    def mouseReleaseEvent(self, mouse_event: QMouseEvent) -> None:
        """Finalize window dragging and re-clamp to the destination display screen.

        Args:
            mouse_event: The Qt mouse event.
        """
        if mouse_event.button() == Qt.MouseButton.LeftButton:
            self._mouse_drag_start_position = QPoint()
            self._reclamp_to_screen()
            mouse_event.accept()
