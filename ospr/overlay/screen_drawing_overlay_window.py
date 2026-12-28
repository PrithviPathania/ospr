"""Full-screen transparent drawing overlay window for OSPR."""

from __future__ import annotations

import ctypes
import logging
import math
import sys
from collections.abc import Iterable
from dataclasses import dataclass, replace
from enum import Enum
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QResizeEvent,
    QScreen,
    QShowEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import QApplication, QWidget

from ospr.diagnostics.logging_setup import log_event, log_once
from ospr.history.commands import (
    EraseStrokesCommand,
    HistoryCommand,
    ReplaceStrokesCommand,
)
from ospr.history.undo_redo_history import UndoRedoHistory
from ospr.models.axis_aligned_ruler_stroke import AxisAlignedRulerStroke
from ospr.models.carved_stroke import CarvedStroke, StrokeStyleKind
from ospr.models.crosshair_segment_stroke import CrosshairSegmentStroke
from ospr.models.freehand_stroke import FreehandStroke
from ospr.models.fullscreen_crosshair_stroke import FullscreenCrosshairStroke
from ospr.models.straight_line_stroke import StraightLineStroke
from ospr.models.stroke import DEFAULT_STROKE_LINE_WIDTH, Stroke
from ospr.settings.theme import ThemePalette, parse_css_color_rgba
from ospr.tools.drawing_tool import ToolType
from ospr.tools.eraser_tool import DEFAULT_ERASER_RADIUS, EraserTool
from ospr.tools.fullscreen_crosshair_tool import (
    CROSSHAIR_COMMITTED_MAX_ALPHA,
    DEFAULT_CROSSHAIR_OPACITY,
    DEFAULT_WHEEL_DELTA_PER_STEP,
    FullscreenCrosshairTool,
    opacity_percent_to_alpha,
)
from ospr.tools.ruler_tool import RulerTool
from ospr.tools.section_eraser_tool import (
    DEFAULT_SECTION_ERASER_RADIUS,
    SectionEraserTool,
)
from ospr.tools.stroke_size_control import StrokeSizeController

if TYPE_CHECKING:
    from ospr.presets.models import CanvasReference, Preset, ToolConfig

_GWL_EXSTYLE: int = -20
_WS_EX_TRANSPARENT: int = 0x00000020
_WS_EX_LAYERED: int = 0x00080000
_SWP_NOSIZE: int = 0x0001
_SWP_NOMOVE: int = 0x0002
_SWP_NOZORDER: int = 0x0004
_SWP_NOACTIVATE: int = 0x0010
_SWP_FRAMECHANGED: int = 0x0020

_DIRTY_RECT_PADDING: int = 12
_ERASER_SEARCH_RADIUS: float = DEFAULT_ERASER_RADIUS
_LOGGER: logging.Logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DisplayContext:
    """Resolved active display metadata for overlay tools."""

    screen: QScreen | None
    screen_bounds: QRect
    device_pixel_ratio: float


@dataclass(frozen=True, slots=True)
class MarkingVisibilityState:
    """Immutable visibility mask for non-destructive marking hiding (ADR 13).

    ``hide_all`` acts as a master mask without overwriting the per-category flags so
    toggling Hide All off reliably restores each category's previous visibility state.
    """

    hide_all: bool = False
    hide_pen: bool = False
    hide_rulers: bool = False
    hide_crosshairs: bool = False

    def is_stroke_visible(self, stroke: Stroke) -> bool:
        """Return True if ``stroke`` should currently be rendered and erasable."""
        if self.hide_all:
            return False
        if isinstance(stroke, CarvedStroke):
            if stroke.style_kind in (
                StrokeStyleKind.FREEHAND,
                StrokeStyleKind.STRAIGHT_LINE,
            ):
                return not self.hide_pen
            if stroke.style_kind is StrokeStyleKind.RULER:
                return not self.hide_rulers
            if stroke.style_kind is StrokeStyleKind.CROSSHAIR:
                return not self.hide_crosshairs
            return True
        if isinstance(stroke, (FreehandStroke, StraightLineStroke)):
            return not self.hide_pen
        if isinstance(stroke, AxisAlignedRulerStroke):
            return not self.hide_rulers
        if isinstance(stroke, (FullscreenCrosshairStroke, CrosshairSegmentStroke)):
            return not self.hide_crosshairs
        return True

    def unhidden_for_stroke(self, stroke: Stroke) -> MarkingVisibilityState:
        """Return a visibility state ensuring a newly committed ``stroke`` is visible.

        Clears ``hide_all`` (if set) and clears only the category flag matching ``stroke``,
        leaving unrelated category hide flags intact.
        """
        new_hide_all: bool = False
        new_hide_pen: bool = self.hide_pen
        new_hide_rulers: bool = self.hide_rulers
        new_hide_crosshairs: bool = self.hide_crosshairs

        if isinstance(stroke, CarvedStroke):
            if stroke.style_kind in (
                StrokeStyleKind.FREEHAND,
                StrokeStyleKind.STRAIGHT_LINE,
            ):
                new_hide_pen = False
            elif stroke.style_kind is StrokeStyleKind.RULER:
                new_hide_rulers = False
            elif stroke.style_kind is StrokeStyleKind.CROSSHAIR:
                new_hide_crosshairs = False
        elif isinstance(stroke, (FreehandStroke, StraightLineStroke)):
            new_hide_pen = False
        elif isinstance(stroke, AxisAlignedRulerStroke):
            new_hide_rulers = False
        elif isinstance(stroke, (FullscreenCrosshairStroke, CrosshairSegmentStroke)):
            new_hide_crosshairs = False

        if (
            new_hide_all == self.hide_all
            and new_hide_pen == self.hide_pen
            and new_hide_rulers == self.hide_rulers
            and new_hide_crosshairs == self.hide_crosshairs
        ):
            return self
        return MarkingVisibilityState(
            hide_all=new_hide_all,
            hide_pen=new_hide_pen,
            hide_rulers=new_hide_rulers,
            hide_crosshairs=new_hide_crosshairs,
        )


class OverlayMode(Enum):
    """Operating mode controlling whether the overlay passes through or captures clicks."""

    STANDBY = "standby"
    INTERACTIVE = "interactive"


def _apply_windows_click_through(window_handle: int, click_through: bool) -> bool:
    """Toggle WS_EX_TRANSPARENT on a native Windows HWND without flickering or stealing focus.

    Args:
        window_handle: Native Win32 HWND value obtained from ``QWidget.winId()``.
        click_through: When True, enable ``WS_EX_TRANSPARENT`` so clicks pass through;
            when False, clear ``WS_EX_TRANSPARENT`` so the window captures mouse input.

    Returns:
        True if the Win32 extended window style was updated, False otherwise.
    """
    if sys.platform != "win32":
        return False
    if not window_handle:
        return False

    from ctypes import wintypes

    try:
        user32 = ctypes.windll.user32
        is_64bit: bool = ctypes.sizeof(ctypes.c_void_p) == 8
        style_type = ctypes.c_ssize_t if is_64bit else ctypes.c_long

        get_window_long = (
            user32.GetWindowLongPtrW if is_64bit else user32.GetWindowLongW
        )
        set_window_long = (
            user32.SetWindowLongPtrW if is_64bit else user32.SetWindowLongW
        )

        get_window_long.argtypes = [wintypes.HWND, ctypes.c_int]
        get_window_long.restype = style_type

        set_window_long.argtypes = [wintypes.HWND, ctypes.c_int, style_type]
        set_window_long.restype = style_type

        set_window_pos = user32.SetWindowPos
        set_window_pos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        set_window_pos.restype = wintypes.BOOL

        hwnd = wintypes.HWND(window_handle)
        current_ex_style: int = int(get_window_long(hwnd, _GWL_EXSTYLE))

        if click_through:
            updated_ex_style: int = (
                current_ex_style | _WS_EX_LAYERED | _WS_EX_TRANSPARENT
            )
        else:
            updated_ex_style = (current_ex_style | _WS_EX_LAYERED) & ~_WS_EX_TRANSPARENT

        if updated_ex_style != current_ex_style:
            set_window_long(hwnd, _GWL_EXSTYLE, updated_ex_style)
            pos_ok = set_window_pos(
                hwnd,
                0,
                0,
                0,
                0,
                0,
                _SWP_NOMOVE
                | _SWP_NOSIZE
                | _SWP_NOZORDER
                | _SWP_NOACTIVATE
                | _SWP_FRAMECHANGED,
            )
            if not pos_ok:
                log_once(
                    _LOGGER,
                    logging.WARNING,
                    "win32_click_through_set_window_pos_failed",
                    "Win32 SetWindowPos returned failure while updating click-through.",
                    event="win32_click_through_failed",
                    fields={"click_through": click_through, "reason": "set_window_pos"},
                )
        return True
    except (OSError, AttributeError) as exc:
        log_once(
            _LOGGER,
            logging.WARNING,
            "win32_click_through_exception",
            "Win32 click-through update raised an error.",
            event="win32_click_through_failed",
            fields={
                "click_through": click_through,
                "error_type": type(exc).__name__,
            },
        )
        return False


class ScreenDrawingOverlayWindow(QWidget):
    """Frameless, always-on-top, transparent drawing overlay covering the full virtual desktop."""

    mode_changed: Signal = Signal(object)
    history_state_changed: Signal = Signal(bool, bool)
    interaction_activated: Signal = Signal()
    display_geometry_changed: Signal = Signal()
    crosshair_opacity_changed: Signal = Signal(int)
    pen_size_changed: Signal = Signal(int)
    ruler_size_changed: Signal = Signal(int)
    section_eraser_radius_changed: Signal = Signal(float)
    visibility_changed: Signal = Signal(object)

    def __init__(
        self,
        history: UndoRedoHistory | None = None,
        parent_widget: QWidget | None = None,
        *,
        history_manager: UndoRedoHistory | None = None,
        eraser_radius: float = _ERASER_SEARCH_RADIUS,
        section_eraser_radius: float = DEFAULT_SECTION_ERASER_RADIUS,
        pen_line_width: int = DEFAULT_STROKE_LINE_WIDTH,
        ruler_line_width: int = DEFAULT_STROKE_LINE_WIDTH,
    ) -> None:
        """Initialize the full-virtual-desktop transparent overlay window in STANDBY mode.

        Args:
            history: Optional shared UndoRedoHistory for stroke storage and undo/redo.
            parent_widget: Optional parent widget.
            history_manager: Backwards-compatible keyword alias for ``history``.
            eraser_radius: Radius in logical pixels used by EraserTool.
        """
        super().__init__(parent_widget)

        resolved_history: UndoRedoHistory | None = (
            history if history is not None else history_manager
        )
        self._history: UndoRedoHistory = (
            resolved_history if resolved_history is not None else UndoRedoHistory()
        )
        self._mode: OverlayMode = OverlayMode.STANDBY
        self._active_tool: ToolType | None = None
        self._crosshair_opacity: int = DEFAULT_CROSSHAIR_OPACITY
        self._visibility: MarkingVisibilityState = MarkingVisibilityState()

        self._is_dragging: bool = False
        self._shift_pressed: bool = False
        self._drag_start_position: QPoint = QPoint()
        self._current_position: QPoint = QPoint()
        self._raw_cursor_position: QPoint = QPoint()

        self._active_freehand_points: list[QPoint] = []
        self._active_freehand_path: QPainterPath = QPainterPath()

        # Concrete interactive tools
        self._pen_size_controller: StrokeSizeController = StrokeSizeController(
            initial_width=pen_line_width,
            accent_color=QColor(239, 68, 68, 235),
            on_width_changed=self._on_pen_line_width_changed,
        )
        self._ruler_tool: RulerTool = RulerTool(
            on_stroke_committed=self._commit_stroke,
            line_width=ruler_line_width,
            on_line_width_changed=self._on_ruler_line_width_changed,
        )
        self._crosshair_tool: FullscreenCrosshairTool = FullscreenCrosshairTool(
            on_stroke_committed=self._commit_stroke,
        )
        self._eraser_tool: EraserTool = EraserTool(
            history=self._history,
            radius=eraser_radius,
            on_strokes_removed=self._repaint_strokes,
            on_command_committed=self._on_eraser_command_committed,
            on_redo_cleared=self._emit_history_state,
            is_stroke_visible=self._is_stroke_visible,
        )
        self._section_eraser_tool: SectionEraserTool = SectionEraserTool(
            history=self._history,
            radius=section_eraser_radius,
            on_dirty_rect=self._update_dirty_rect,
            on_command_committed=self._on_section_eraser_command_committed,
            on_redo_cleared=self._emit_history_state,
            on_radius_changed=self._on_section_eraser_radius_changed,
            is_stroke_visible=self._is_stroke_visible,
        )

        self._pen_freehand: QPen = QPen(
            QColor(239, 68, 68, 240),
            self._pen_size_controller.line_width,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        self._pen_straight: QPen = QPen(
            QColor(245, 158, 11, 240),
            self._pen_size_controller.line_width,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
        )
        self._pen_ruler: QPen = QPen(
            QColor(14, 165, 233, 240),
            self._ruler_tool.line_width,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.SquareCap,
        )
        self._pen_crosshair: QPen = QPen(
            QColor(
                168,
                85,
                247,
                opacity_percent_to_alpha(
                    self._crosshair_opacity,
                    CROSSHAIR_COMMITTED_MAX_ALPHA,
                ),
            ),
            2,
            Qt.PenStyle.DashLine,
        )

        self.setWindowTitle("OSPR")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)

        self._configure_virtual_desktop_geometry()
        self._section_eraser_tool.set_canvas_bounds(self.rect())
        self._connect_screen_signals()

    @property
    def mode(self) -> OverlayMode:
        """Return the current overlay interaction mode (STANDBY or INTERACTIVE)."""
        return self._mode

    @property
    def active_tool(self) -> ToolType | None:
        """Return the currently active tool, or None when in STANDBY."""
        return self._active_tool

    @property
    def history(self) -> UndoRedoHistory:
        """Return the underlying command-pattern UndoRedoHistory."""
        return self._history

    @property
    def history_manager(self) -> UndoRedoHistory:
        """Return the underlying UndoRedoHistory (compatibility alias)."""
        return self._history

    @property
    def ruler_tool(self) -> RulerTool:
        """Return the RulerTool instance managed by the overlay."""
        return self._ruler_tool

    @property
    def crosshair_tool(self) -> FullscreenCrosshairTool:
        """Return the FullscreenCrosshairTool instance managed by the overlay."""
        return self._crosshair_tool

    @property
    def eraser_tool(self) -> EraserTool:
        """Return the EraserTool instance managed by the overlay."""
        return self._eraser_tool

    @property
    def section_eraser_tool(self) -> SectionEraserTool:
        """Return the SectionEraserTool instance managed by the overlay."""
        return self._section_eraser_tool

    @property
    def section_eraser_radius(self) -> float:
        """Return the active section-eraser radius in logical pixels."""
        return self._section_eraser_tool.radius

    @property
    def pen_size_controller(self) -> StrokeSizeController:
        """Return the StrokeSizeController managing Draw freehand and straight-line width."""
        return self._pen_size_controller

    @property
    def pen_line_width(self) -> int:
        """Return the active Draw stroke width in logical pixels."""
        return self._pen_size_controller.line_width

    @property
    def ruler_line_width(self) -> int:
        """Return the active Ruler stroke width in logical pixels."""
        return self._ruler_tool.line_width

    @property
    def shift_pressed(self) -> bool:
        """Return whether the Shift modifier is currently active."""
        return self._shift_pressed

    @property
    def crosshair_opacity(self) -> int:
        """Return the live crosshair opacity percentage (``0..100``)."""
        return self._crosshair_opacity

    @property
    def visibility(self) -> MarkingVisibilityState:
        """Return the current immutable MarkingVisibilityState."""
        return self._visibility

    def set_section_eraser_radius(self, radius: float) -> None:
        """Update the section-eraser radius and repaint its preview ring immediately."""
        previous_rect: QRect = self._section_eraser_tool.preview_dirty_rect_for_point(
            self._section_eraser_tool.preview_center
        )
        changed: bool = self._section_eraser_tool.set_radius(radius)
        if not changed:
            return
        new_rect: QRect = self._section_eraser_tool.preview_dirty_rect_for_point(
            self._section_eraser_tool.preview_center
        )
        self._update_dirty_rect(previous_rect.united(new_rect))

    def set_pen_line_width(self, width: int | float) -> None:
        """Update Draw stroke width (freehand + straight line) and repaint preview ring."""
        previous_center: QPoint | None = self._pen_size_controller.preview_center
        previous_pad: int = self._pen_dirty_padding()
        previous_rect: QRect = self._pen_size_controller.preview_dirty_rect(
            previous_center,
            canvas_bounds=self._pen_preview_bounds(previous_center),
        ).united(self._active_draw_dirty_rect(previous_pad))
        if not self._pen_size_controller.set_line_width(width):
            return
        new_center: QPoint | None = self._pen_size_controller.preview_center
        new_pad: int = self._pen_dirty_padding()
        new_rect: QRect = self._pen_size_controller.preview_dirty_rect(
            new_center,
            canvas_bounds=self._pen_preview_bounds(new_center),
        ).united(self._active_draw_dirty_rect(new_pad))
        self._update_dirty_rect(previous_rect.united(new_rect))

    def set_ruler_line_width(self, width: int | float) -> None:
        """Update Ruler stroke width and repaint any active preview ring or ruler drag."""
        previous_rect: QRect = self._ruler_tool.size_preview_dirty_rect().united(
            self._ruler_tool.preview_dirty_rect()
        )
        if not self._ruler_tool.set_line_width(width):
            return
        new_rect: QRect = self._ruler_tool.size_preview_dirty_rect().united(
            self._ruler_tool.preview_dirty_rect()
        )
        self._update_dirty_rect(previous_rect.united(new_rect))

    def _on_pen_line_width_changed(self, new_width: int) -> None:
        """Sync Draw pens and notify toolbar slider listeners."""
        self._pen_freehand.setWidth(new_width)
        self._pen_straight.setWidth(new_width)
        self.pen_size_changed.emit(new_width)

    def _on_ruler_line_width_changed(self, new_width: int) -> None:
        """Notify toolbar slider listeners when RulerTool width changes."""
        self.ruler_size_changed.emit(new_width)

    def _pen_dirty_padding(self) -> int:
        """Return safe dirty-rect padding enclosing the active Draw pen width."""
        return FullscreenCrosshairTool.strip_padding_for_width(
            self._pen_size_controller.line_width, _DIRTY_RECT_PADDING
        )

    def _pen_preview_bounds(self, point: QPoint | None) -> QRect:
        """Return active monitor bounds for clamping the Draw size-resize badge."""
        if point is None:
            return self.rect()
        return self._resolve_display_context(point).screen_bounds

    def _active_draw_dirty_rect(self, padding: int) -> QRect:
        """Return padded dirty bounds covering any in-progress Draw stroke."""
        if not self._is_dragging:
            return QRect()
        dirty_rect: QRect = self._line_dirty_rect(
            self._drag_start_position,
            self._current_position,
            padding,
        )
        if not self._active_freehand_path.isEmpty():
            path_rect: QRect = (
                self._active_freehand_path.controlPointRect()
                .toAlignedRect()
                .adjusted(-padding, -padding, padding, padding)
            )
            dirty_rect = dirty_rect.united(path_rect)
        return dirty_rect

    def _on_section_eraser_radius_changed(self, new_radius: float) -> None:
        """Broadcast section-eraser radius changes to toolbar slider listeners."""
        self.section_eraser_radius_changed.emit(float(new_radius))

    def _update_dirty_rect(self, dirty_rect: QRect) -> None:
        """Schedule a Qt repaint for a non-empty dirty rectangle."""
        if not dirty_rect.isEmpty():
            self.update(dirty_rect)

    def _is_stroke_visible(self, stroke: Stroke) -> bool:
        """Evaluate visibility against the current immutable ``MarkingVisibilityState``."""
        return self._visibility.is_stroke_visible(stroke)

    def set_crosshair_opacity(self, opacity_percent: int) -> None:
        """Update opacity live for all placed, previewed, and future crosshairs.

        Never mutates ``UndoRedoHistory`` or clears the redo stack.
        """
        clamped: int = max(0, min(100, int(opacity_percent)))
        if clamped == self._crosshair_opacity:
            return

        self._crosshair_opacity = clamped
        crosshair_color: QColor = self._pen_crosshair.color()
        crosshair_color.setAlpha(
            opacity_percent_to_alpha(clamped, CROSSHAIR_COMMITTED_MAX_ALPHA)
        )
        self._pen_crosshair.setColor(crosshair_color)
        self._crosshair_tool.set_opacity(clamped)
        self.crosshair_opacity_changed.emit(clamped)

        visible_crosshairs: list[Stroke] = [
            stroke
            for stroke in self._history.strokes
            if (
                isinstance(stroke, (FullscreenCrosshairStroke, CrosshairSegmentStroke))
                or (
                    isinstance(stroke, CarvedStroke)
                    and stroke.style_kind is StrokeStyleKind.CROSSHAIR
                )
            )
            and self._visibility.is_stroke_visible(stroke)
        ]
        if visible_crosshairs:
            self._repaint_strokes(visible_crosshairs)

        if (
            self._mode is OverlayMode.INTERACTIVE
            and self._active_tool is ToolType.CROSSHAIR
            and self._crosshair_tool.cursor_position is not None
        ):
            current_pos: QPoint = self._crosshair_tool.cursor_position
            current_padding: int = self._crosshair_tool.current_strip_padding(
                _DIRTY_RECT_PADDING
            )
            current_bounds: QRect = self._crosshair_tool.screen_bounds
            self._repaint_crosshair_preview(
                None,
                _DIRTY_RECT_PADDING,
                QRect(),
                current_pos,
                current_padding,
                QRect(),
                previous_bounds=None,
                new_bounds=current_bounds,
            )

    def set_visibility(self, visibility: MarkingVisibilityState) -> None:
        """Update non-destructive marking visibility and repaint affected strokes only.

        Never mutates ``UndoRedoHistory`` or clears the redo stack.
        """
        if visibility == self._visibility:
            return

        previous: MarkingVisibilityState = self._visibility
        self._visibility = visibility
        self.visibility_changed.emit(self._visibility)

        changed_strokes: list[Stroke] = [
            stroke
            for stroke in self._history.strokes
            if previous.is_stroke_visible(stroke)
            != visibility.is_stroke_visible(stroke)
        ]
        if changed_strokes:
            self._repaint_strokes(changed_strokes)

    def apply_theme(self, palette: ThemePalette) -> None:
        """Apply chrome HUD colors without touching canvas stroke pens or hit-testing.

        Strictly preserves ``_pen_freehand``, ``_pen_straight``, ``_pen_ruler``,
        ``_pen_crosshair``, passive/guide pens, eraser rings, ``paintEvent()``'s
        ``QColor(0, 0, 0, 1)`` hit-test fill, and ``UndoRedoHistory`` (ADR 7).
        """
        hud_bg: QColor = QColor(*parse_css_color_rgba(palette.hud_bg))
        hud_text: QColor = QColor(*parse_css_color_rgba(palette.hud_text))
        hud_border: QColor = QColor(*parse_css_color_rgba(palette.hud_border))

        self._ruler_tool.set_hud_colors(
            bg=hud_bg,
            text=hud_text,
            border=hud_border,
        )
        self._crosshair_tool.set_hud_colors(
            bg=hud_bg,
            text=hud_text,
            border=hud_border,
        )

        if self._mode is OverlayMode.INTERACTIVE:
            if self._ruler_tool.is_dragging:
                self._update_dirty_rect(self._ruler_tool.preview_dirty_rect())
            if self._crosshair_tool.is_zoomed:
                self._update_dirty_rect(
                    self._crosshair_tool.hud_dirty_rect(_DIRTY_RECT_PADDING)
                )

    def set_hide_all(self, hidden: bool) -> None:
        """Set the global Hide All Markings flag without overwriting category flags."""
        self.set_visibility(replace(self._visibility, hide_all=bool(hidden)))

    def set_hide_pen(self, hidden: bool) -> None:
        """Set whether Pen strokes (freehand and straight lines) are hidden."""
        self.set_visibility(replace(self._visibility, hide_pen=bool(hidden)))

    def set_hide_rulers(self, hidden: bool) -> None:
        """Set whether Ruler strokes are hidden."""
        self.set_visibility(replace(self._visibility, hide_rulers=bool(hidden)))

    def set_hide_crosshairs(self, hidden: bool) -> None:
        """Set whether committed Crosshair strokes are hidden."""
        self.set_visibility(replace(self._visibility, hide_crosshairs=bool(hidden)))

    def toggle_hide_all(self) -> None:
        """Toggle the global Hide All Markings mask."""
        self.set_hide_all(not self._visibility.hide_all)

    def toggle_hide_pen(self) -> None:
        """Toggle visibility of Pen strokes (freehand and straight lines)."""
        self.set_hide_pen(not self._visibility.hide_pen)

    def toggle_hide_rulers(self) -> None:
        """Toggle visibility of Ruler strokes."""
        self.set_hide_rulers(not self._visibility.hide_rulers)

    def toggle_hide_crosshairs(self) -> None:
        """Toggle visibility of committed Crosshair strokes."""
        self.set_hide_crosshairs(not self._visibility.hide_crosshairs)

    def _configure_virtual_desktop_geometry(self) -> None:
        """Size and position the overlay to span the entire virtual desktop across all monitors."""
        screens: list[QScreen] = QApplication.screens()
        if screens:
            virtual_geometry: QRect = QRect()
            for screen in screens:
                virtual_geometry = virtual_geometry.united(screen.geometry())
            if not virtual_geometry.isNull():
                self.setGeometry(virtual_geometry)
                return

        primary_screen: QScreen | None = QApplication.primaryScreen()
        if primary_screen is not None:
            self.setGeometry(primary_screen.virtualGeometry())

    def _connect_screen_signals(self) -> None:
        """Keep overlay geometry synchronized when monitors are added, removed, or resized."""
        qt_app = QApplication.instance()
        if isinstance(qt_app, QApplication):
            qt_app.screenAdded.connect(self._on_screens_changed)
            qt_app.screenRemoved.connect(self._on_screens_changed)
            for screen in qt_app.screens():
                screen.geometryChanged.connect(self._on_screen_geometry_changed)

    def _on_screens_changed(self, screen: QScreen) -> None:
        """Recompute virtual desktop geometry when the display topology changes."""
        if screen in QApplication.screens():
            screen.geometryChanged.connect(self._on_screen_geometry_changed)
        self._configure_virtual_desktop_geometry()
        self._section_eraser_tool.set_canvas_bounds(self.rect())
        log_event(
            _LOGGER,
            logging.DEBUG,
            "screens_changed",
            "Updated overlay virtual desktop geometry after screen topology change.",
            fields={
                "screen_count": len(QApplication.screens()),
                "width": self.width(),
                "height": self.height(),
            },
        )
        self.update()
        self.display_geometry_changed.emit()

    def _on_screen_geometry_changed(self, _geometry: QRect) -> None:
        """Recompute virtual desktop geometry when an existing display changes resolution."""
        self._configure_virtual_desktop_geometry()
        self._section_eraser_tool.set_canvas_bounds(self.rect())
        self.update()
        self.display_geometry_changed.emit()

    def _resolve_display_context(self, reference_point: QPoint) -> DisplayContext:
        """Resolve active QScreen, overlay-local screen bounds, and HiDPI devicePixelRatio."""
        global_point: QPoint = self.mapToGlobal(reference_point)
        screen: QScreen | None = QApplication.screenAt(global_point)
        if screen is None:
            screen = self.screen() or QApplication.primaryScreen()

        if screen is not None:
            screen_geometry: QRect = screen.geometry()
            screen_local: QRect = QRect(
                self.mapFromGlobal(screen_geometry.topLeft()),
                screen_geometry.size(),
            )
            if (
                screen_local.contains(reference_point)
                and self.width() >= screen_local.width()
                and self.height() >= screen_local.height()
            ):
                screen_dpr: float = float(screen.devicePixelRatio())
                if screen_dpr <= 0.0:
                    screen_dpr = float(self.devicePixelRatioF())
                return DisplayContext(
                    screen=screen,
                    screen_bounds=screen_local,
                    device_pixel_ratio=screen_dpr if screen_dpr > 0.0 else 1.0,
                )

        widget_dpr: float = float(self.devicePixelRatioF())
        resolved_dpr: float = widget_dpr if widget_dpr > 0.0 else 1.0
        if screen is None:
            log_once(
                _LOGGER,
                logging.DEBUG,
                "display_context_fallback_no_screen",
                "Falling back to overlay rect for DisplayContext (no QScreen resolved).",
                event="display_context_fallback",
                fields={"dpr": resolved_dpr, "reason": "no_screen"},
            )
        return DisplayContext(
            screen=screen,
            screen_bounds=self.rect(),
            device_pixel_ratio=resolved_dpr,
        )

    def _update_ruler_display_context(self, reference_point: QPoint) -> None:
        """Resolve per-monitor screen bounds and HiDPI devicePixelRatio for RulerTool."""
        context: DisplayContext = self._resolve_display_context(reference_point)
        self._ruler_tool.set_display_context(
            screen_bounds=context.screen_bounds,
            device_pixel_ratio=context.device_pixel_ratio,
        )

    def _update_crosshair_display_context(
        self,
        reference_point: QPoint,
    ) -> DisplayContext:
        """Resolve per-monitor bounds for FullscreenCrosshairTool's zoom badge HUD."""
        context: DisplayContext = self._resolve_display_context(reference_point)
        self._crosshair_tool.set_display_context(
            context.screen_bounds,
            context.device_pixel_ratio,
        )
        return context

    def _repaint_crosshair_preview(
        self,
        previous_pos: QPoint | None,
        previous_padding: int,
        previous_hud: QRect,
        new_pos: QPoint | None,
        new_padding: int,
        new_hud: QRect,
        *,
        previous_bounds: QRect | None = None,
        new_bounds: QRect | None = None,
    ) -> None:
        """Invalidate previous and current monitor-scoped crosshair strips and zoom HUD."""
        canvas_width: int = self.width()
        canvas_height: int = self.height()

        if previous_pos is not None:
            for strip in FullscreenCrosshairTool.dirty_rects_for_point(
                previous_pos,
                canvas_width,
                canvas_height,
                previous_padding,
                screen_bounds=previous_bounds,
            ):
                if not strip.isEmpty():
                    self.update(strip)

        if new_pos is not None:
            for strip in FullscreenCrosshairTool.dirty_rects_for_point(
                new_pos,
                canvas_width,
                canvas_height,
                new_padding,
                screen_bounds=new_bounds,
            ):
                if not strip.isEmpty():
                    self.update(strip)

        hud_dirty: QRect = QRect()
        if not previous_hud.isEmpty():
            hud_dirty = previous_hud
        if not new_hud.isEmpty():
            hud_dirty = new_hud if hud_dirty.isEmpty() else hud_dirty.united(new_hud)
        if not hud_dirty.isEmpty():
            self.update(hud_dirty)

    @staticmethod
    def _is_crosshair_zoom_modifier(modifiers: Qt.KeyboardModifier) -> bool:
        """Return True when the Ctrl zoom modifier is held (supports macOS physical Ctrl)."""
        if bool(modifiers & Qt.KeyboardModifier.ControlModifier):
            return True
        return sys.platform == "darwin" and bool(
            modifiers & Qt.KeyboardModifier.MetaModifier
        )

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Keep section-eraser fallback bounds synchronized with overlay dimensions."""
        super().resizeEvent(event)
        self._section_eraser_tool.set_canvas_bounds(self.rect())

    def showEvent(self, event: QShowEvent) -> None:
        """Ensure native click-through state matches the current mode once shown."""
        super().showEvent(event)
        self._apply_click_through_state(self._mode is OverlayMode.STANDBY)

    def set_mode(self, mode: OverlayMode) -> None:
        """Switch the overlay between STANDBY (click-through) and INTERACTIVE (captures mouse).

        Args:
            mode: Target OverlayMode.
        """
        if mode is self._mode:
            return

        self._mode = mode
        is_standby: bool = mode is OverlayMode.STANDBY
        if is_standby:
            previous_hud: QRect = self._crosshair_tool.hud_dirty_rect(
                _DIRTY_RECT_PADDING
            )
            self._cancel_active_gesture()
            self._crosshair_tool.reset_zoom()
            self._crosshair_tool.clear_preview()
            self._eraser_tool.clear_preview()
            self._section_eraser_tool.clear_preview()
            self._pen_size_controller.clear_preview()
            if not previous_hud.isEmpty():
                self.update(previous_hud)

        self._apply_click_through_state(is_standby)
        log_event(
            _LOGGER,
            logging.INFO,
            "overlay_mode_changed",
            f"Overlay mode changed to {self._mode.value}.",
            fields={"mode": self._mode.value},
        )
        self.mode_changed.emit(self._mode)
        self.update()

    def _apply_click_through_state(self, click_through: bool) -> None:
        """Apply Qt and native platform click-through attributes without flickering."""
        self.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            click_through,
        )
        if sys.platform == "win32" and self.testAttribute(
            Qt.WidgetAttribute.WA_WState_Created
        ):
            _apply_windows_click_through(int(self.winId()), click_through)

    def set_active_tool(self, tool: ToolType | None) -> None:
        """Activate a drawing/erasing tool, or pass None to return to STANDBY.

        Args:
            tool: The selected ToolType, or None to enter STANDBY mode.
        """
        previous_tool: ToolType | None = self._active_tool
        previous_hud: QRect = self._crosshair_tool.hud_dirty_rect(_DIRTY_RECT_PADDING)
        self._cancel_active_gesture()
        if tool is not ToolType.CROSSHAIR:
            self._crosshair_tool.reset_zoom()
        self._crosshair_tool.clear_preview()
        self._eraser_tool.clear_preview()
        self._section_eraser_tool.clear_preview()
        self._pen_size_controller.clear_preview()
        self._active_tool = tool
        if tool is not previous_tool:
            log_event(
                _LOGGER,
                logging.INFO,
                "active_tool_changed",
                "Active overlay tool changed.",
                fields={
                    "tool": tool.value if tool is not None else "none",
                    "previous_tool": (
                        previous_tool.value if previous_tool is not None else "none"
                    ),
                },
            )

        target_mode: OverlayMode = (
            OverlayMode.INTERACTIVE if tool is not None else OverlayMode.STANDBY
        )
        self.set_mode(target_mode)

        preview_tools: tuple[ToolType, ...] = (
            ToolType.DRAW,
            ToolType.CROSSHAIR,
            ToolType.ERASER,
            ToolType.SECTION_ERASER,
        )
        if tool in preview_tools:
            local_cursor: QPoint = self.mapFromGlobal(QCursor.pos())
            if self.rect().contains(local_cursor):
                if tool is ToolType.DRAW:
                    self._pen_size_controller.set_cursor_position(local_cursor)
                elif tool is ToolType.CROSSHAIR:
                    self._update_crosshair_display_context(local_cursor)
                    self._crosshair_tool.handle_mouse_move(local_cursor)
                elif tool is ToolType.ERASER:
                    self._eraser_tool.handle_mouse_move(local_cursor)
                elif tool is ToolType.SECTION_ERASER:
                    self._section_eraser_tool.handle_mouse_move(local_cursor)

        if not previous_hud.isEmpty():
            self.update(previous_hud)

        if previous_tool in preview_tools or tool in preview_tools:
            self.update()

    def _cancel_active_gesture(self) -> None:
        """Reset any in-progress mouse drag state cleanly across all tools."""
        self._is_dragging = False
        self._active_freehand_points.clear()
        self._active_freehand_path = QPainterPath()
        self._pen_size_controller.cancel_resize()
        self._ruler_tool.cancel()
        self._eraser_tool.cancel()
        self._section_eraser_tool.cancel()

    def _commit_stroke(self, stroke: Stroke) -> None:
        """Commit a newly created stroke, auto-unhide its category if hidden, and repaint."""
        self._history.add_stroke(stroke)
        self._emit_history_state()

        updated_visibility: MarkingVisibilityState = (
            self._visibility.unhidden_for_stroke(stroke)
        )
        if updated_visibility != self._visibility:
            self.set_visibility(updated_visibility)

        self._repaint_strokes((stroke,))

    def _on_eraser_command_committed(self, _command: EraseStrokesCommand) -> None:
        """Notify toolbar listeners after EraserTool commits an EraseStrokesCommand."""
        self._emit_history_state()

    def _on_section_eraser_command_committed(
        self, _command: ReplaceStrokesCommand
    ) -> None:
        """Notify toolbar listeners after SectionEraserTool commits ReplaceStrokesCommand."""
        self._emit_history_state()

    def undo(self) -> None:
        """Undo the most recent command and repaint the affected region."""
        command: HistoryCommand | None = self._history.undo()
        if command is None:
            return
        self._emit_history_state()
        self._repaint_strokes(command.affected_strokes)

    def redo(self) -> None:
        """Redo the most recently undone command and repaint the affected region."""
        command: HistoryCommand | None = self._history.redo()
        if command is None:
            return
        self._emit_history_state()
        self._repaint_strokes(command.affected_strokes)

    def clear_all(self) -> None:
        """Clear all strokes from the canvas via ClearAllStrokesCommand."""
        self._cancel_active_gesture()
        command: HistoryCommand | None = self._history.clear_all()
        if command is None:
            return
        self._emit_history_state()
        self._repaint_strokes(command.affected_strokes)

    def get_canvas_reference(self) -> CanvasReference:
        """Capture current overlay dimensions, virtual origin, and primary DPR (ADR 1)."""
        from ospr.presets.models import CanvasReference

        primary: QScreen | None = QApplication.primaryScreen()
        dpr: float = (
            float(primary.devicePixelRatio())
            if primary is not None
            else float(self.devicePixelRatioF())
        )
        if dpr <= 0.0:
            dpr = 1.0
        return CanvasReference(
            width=max(1, self.width()),
            height=max(1, self.height()),
            virtual_origin_x=self.x(),
            virtual_origin_y=self.y(),
            primary_device_pixel_ratio=dpr,
        )

    def get_tool_config(self) -> ToolConfig:
        """Capture active tool parameters for saving inside a preset (ADR 1)."""
        from ospr.presets.models import ToolConfig

        return ToolConfig(
            eraser_radius=self._eraser_tool.radius,
            crosshair_opacity=self._crosshair_opacity,
            section_eraser_radius=self._section_eraser_tool.radius,
            pen_line_width=self._pen_size_controller.line_width,
            ruler_line_width=self._ruler_tool.line_width,
        )

    def apply_preset(self, preset: Preset) -> ReplaceStrokesCommand | None:
        """Hot-load ``preset`` undoably via ``ReplaceStrokesCommand`` and apply tool_config.

        Cancels any active gesture, clears tool previews, pushes the stroke swap
        through ``UndoRedoHistory``, applies ``tool_config``, and triggers a full
        overlay repaint.
        """
        self._cancel_active_gesture()
        self._crosshair_tool.clear_preview()
        self._eraser_tool.clear_preview()
        self._section_eraser_tool.clear_preview()
        self._pen_size_controller.clear_preview()

        before_strokes: tuple[Stroke, ...] = self._history.strokes
        command: ReplaceStrokesCommand | None = self._history.replace_strokes(
            before_strokes,
            preset.strokes,
        )
        if command is not None:
            self._emit_history_state()

        cfg = preset.tool_config
        self._eraser_tool.set_radius(cfg.eraser_radius)
        self.set_crosshair_opacity(cfg.crosshair_opacity)
        self.set_section_eraser_radius(cfg.section_eraser_radius)
        self.set_pen_line_width(cfg.pen_line_width)
        self.set_ruler_line_width(cfg.ruler_line_width)
        self.update()
        return command

    def _emit_history_state(self) -> None:
        """Notify listeners of current undo and redo availability."""
        self.history_state_changed.emit(
            self._history.can_undo,
            self._history.can_redo,
        )

    # --- Geometry & Dirty-Rect Helpers ---

    @staticmethod
    def snap_angle_45(origin: QPoint, target: QPoint) -> QPoint:
        """Snap the vector from origin to target to the nearest multiple of 45 degrees.

        Args:
            origin: Line anchor point.
            target: Current raw cursor position.

        Returns:
            Snapped endpoint at the same distance along the nearest 45-degree ray.
        """
        delta_x: float = float(target.x() - origin.x())
        delta_y: float = float(target.y() - origin.y())
        distance: float = math.hypot(delta_x, delta_y)
        if distance == 0.0:
            return QPoint(origin)

        angle: float = math.atan2(delta_y, delta_x)
        step: float = math.pi / 4.0
        snapped_angle: float = round(angle / step) * step

        return QPoint(
            round(origin.x() + distance * math.cos(snapped_angle)),
            round(origin.y() + distance * math.sin(snapped_angle)),
        )

    @staticmethod
    def _line_dirty_rect(
        start: QPoint,
        end: QPoint,
        padding: int = _DIRTY_RECT_PADDING,
    ) -> QRect:
        """Return a padded QRect enclosing the segment between start and end."""
        return (
            QRect(start, end)
            .normalized()
            .adjusted(-padding, -padding, padding, padding)
        )

    def _stroke_bounding_rect(self, stroke: Stroke) -> QRect | None:
        """Return the padded bounding QRect of a stroke, or None if it spans the full canvas."""
        if isinstance(stroke, CarvedStroke):
            return stroke.bounding_rect(_DIRTY_RECT_PADDING)
        if isinstance(stroke, FreehandStroke):
            return stroke.bounding_rect(
                FullscreenCrosshairTool.strip_padding_for_width(
                    stroke.line_width, _DIRTY_RECT_PADDING
                )
            )
        if isinstance(stroke, StraightLineStroke):
            return self._line_dirty_rect(
                stroke.start_point,
                stroke.end_point,
                FullscreenCrosshairTool.strip_padding_for_width(
                    stroke.line_width, _DIRTY_RECT_PADDING
                ),
            )
        if isinstance(stroke, AxisAlignedRulerStroke):
            return self._line_dirty_rect(
                stroke.start_point,
                stroke.end_point,
                FullscreenCrosshairTool.strip_padding_for_width(
                    stroke.line_width, _DIRTY_RECT_PADDING
                ),
            )
        if isinstance(stroke, CrosshairSegmentStroke):
            segment_rect: QRect = self._line_dirty_rect(
                stroke.start_point,
                stroke.end_point,
                FullscreenCrosshairTool.strip_padding_for_width(
                    stroke.line_width, _DIRTY_RECT_PADDING
                ),
            )
            if stroke.screen_bounds is not None:
                return segment_rect.intersected(stroke.screen_bounds)
            return segment_rect
        if isinstance(stroke, FullscreenCrosshairStroke):
            if stroke.screen_bounds is not None:
                return QRect(stroke.screen_bounds)
            return None
        return None

    def _repaint_strokes(self, strokes: Iterable[Stroke]) -> None:
        """Repaint only the dirty region occupied by the given strokes."""
        dirty_region: QRect = QRect()
        canvas_width: int = self.width()
        canvas_height: int = self.height()

        for stroke in strokes:
            if isinstance(stroke, FullscreenCrosshairStroke):
                strip_padding: int = FullscreenCrosshairTool.strip_padding_for_width(
                    stroke.line_width,
                    _DIRTY_RECT_PADDING,
                )
                horizontal_strip, vertical_strip = (
                    FullscreenCrosshairTool.dirty_rects_for_point(
                        stroke.center_point,
                        canvas_width,
                        canvas_height,
                        strip_padding,
                        screen_bounds=stroke.screen_bounds,
                    )
                )
                if not horizontal_strip.isEmpty():
                    self.update(horizontal_strip)
                if not vertical_strip.isEmpty():
                    self.update(vertical_strip)
                continue
            bounds: QRect | None = self._stroke_bounding_rect(stroke)
            if bounds is None:
                self.update()
                return
            if not bounds.isEmpty():
                dirty_region = (
                    bounds if dirty_region.isEmpty() else dirty_region.united(bounds)
                )

        if not dirty_region.isEmpty():
            self.update(dirty_region)

    def _append_freehand_point(self, new_point: QPoint) -> QRect:
        """Append a point to the active smooth QPainterPath and return the minimal dirty rect."""
        self._active_freehand_points.append(new_point)
        count: int = len(self._active_freehand_points)

        pad: int = self._pen_dirty_padding()
        if count == 1:
            self._active_freehand_path = QPainterPath()
            self._active_freehand_path.moveTo(QPointF(new_point))
            return self._line_dirty_rect(new_point, new_point, pad)

        previous_point: QPoint = self._active_freehand_points[-2]
        if count == 2:
            midpoint: QPointF = (QPointF(previous_point) + QPointF(new_point)) * 0.5
            self._active_freehand_path.quadTo(QPointF(previous_point), midpoint)
            return self._line_dirty_rect(previous_point, new_point, pad)

        prior_point: QPoint = self._active_freehand_points[-3]
        midpoint = (QPointF(previous_point) + QPointF(new_point)) * 0.5
        self._active_freehand_path.quadTo(QPointF(previous_point), midpoint)

        segment_rect: QRect = self._line_dirty_rect(previous_point, new_point, pad)
        curve_rect: QRect = self._line_dirty_rect(prior_point, previous_point, pad)
        return segment_rect.united(curve_rect)

    # --- Input Event Handlers ---

    def _update_shift_state(self, is_shift_down: bool) -> None:
        """Update tracked Shift state and refresh Draw or Ruler previews immediately."""
        if is_shift_down == self._shift_pressed:
            return

        previous_pos: QPoint = QPoint(self._current_position)
        pad: int = self._pen_dirty_padding()
        previous_path_rect: QRect = (
            self._active_freehand_path.controlPointRect()
            .toAlignedRect()
            .adjusted(-pad, -pad, pad, pad)
            if not self._active_freehand_path.isEmpty()
            else QRect()
        )

        self._shift_pressed = is_shift_down

        if self._active_tool is ToolType.RULER and self._ruler_tool.is_dragging:
            previous_ruler_dirty: QRect = self._ruler_tool.preview_dirty_rect()
            self._update_ruler_display_context(self._ruler_tool.start_position)
            self._ruler_tool.set_vertical_mode(is_shift_down)
            new_ruler_dirty: QRect = self._ruler_tool.preview_dirty_rect()
            dirty_union: QRect = previous_ruler_dirty.united(new_ruler_dirty)
            if not dirty_union.isEmpty():
                self.update(dirty_union)
            return

        if not self._is_dragging or self._active_tool is not ToolType.DRAW:
            return

        if self._shift_pressed:
            self._current_position = self.snap_angle_45(
                self._drag_start_position,
                self._raw_cursor_position,
            )
        else:
            self._current_position = QPoint(self._raw_cursor_position)
            if not self._active_freehand_points:
                self._append_freehand_point(self._drag_start_position)
                self._append_freehand_point(self._current_position)

        dirty_rect: QRect = self._line_dirty_rect(
            self._drag_start_position, previous_pos, pad
        ).united(
            self._line_dirty_rect(
                self._drag_start_position, self._current_position, pad
            )
        )
        if not previous_path_rect.isEmpty():
            dirty_rect = dirty_rect.united(previous_path_rect)
        self.update(dirty_rect)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Track Shift for Draw/Ruler and Escape to cancel an active size resize drag.

        Strict constraint: Undo and Redo are NEVER bound to keyboard events.
        """
        if event.key() == Qt.Key.Key_Escape:
            if (
                self._active_tool is ToolType.SECTION_ERASER
                and self._section_eraser_tool.is_resizing_radius
            ):
                previous_rect: QRect = (
                    self._section_eraser_tool.preview_dirty_rect_for_point(
                        self._section_eraser_tool.preview_center
                    )
                )
                self._section_eraser_tool.cancel()
                new_rect: QRect = (
                    self._section_eraser_tool.preview_dirty_rect_for_point(
                        self._section_eraser_tool.preview_center
                    )
                )
                self._update_dirty_rect(previous_rect.united(new_rect))
                event.accept()
                return
            if (
                self._active_tool is ToolType.DRAW
                and self._pen_size_controller.is_resizing
            ):
                previous_center: QPoint | None = (
                    self._pen_size_controller.preview_center
                )
                previous_rect = self._pen_size_controller.preview_dirty_rect(
                    previous_center,
                    canvas_bounds=self._pen_preview_bounds(previous_center),
                )
                self._pen_size_controller.cancel_resize()
                new_center: QPoint | None = self._pen_size_controller.preview_center
                new_rect = self._pen_size_controller.preview_dirty_rect(
                    new_center,
                    canvas_bounds=self._pen_preview_bounds(new_center),
                )
                self._update_dirty_rect(previous_rect.united(new_rect))
                event.accept()
                return
            if (
                self._active_tool is ToolType.RULER
                and self._ruler_tool.is_resizing_size
            ):
                previous_rect = self._ruler_tool.size_preview_dirty_rect()
                self._ruler_tool.cancel_size_resize()
                new_rect = self._ruler_tool.size_preview_dirty_rect()
                self._update_dirty_rect(previous_rect.united(new_rect))
                event.accept()
                return
        is_shift: bool = event.key() == Qt.Key.Key_Shift or bool(
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        )
        if is_shift:
            self._update_shift_state(True)
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        """Track Shift key release events to update Draw or Ruler orientation immediately."""
        if event.key() == Qt.Key.Key_Shift:
            self._update_shift_state(False)
            event.accept()
            return
        super().keyReleaseEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Scale crosshair lines (Ctrl+Scroll) or tool sizes (Scroll without Ctrl)."""
        if self._mode is not OverlayMode.INTERACTIVE:
            super().wheelEvent(event)
            return

        if self._active_tool is ToolType.DRAW and not self._is_crosshair_zoom_modifier(
            event.modifiers()
        ):
            position: QPoint = event.position().toPoint()
            self._raw_cursor_position = position
            previous_center: QPoint | None = self._pen_size_controller.preview_center
            previous_pad: int = self._pen_dirty_padding()
            previous_rect: QRect = self._pen_size_controller.preview_dirty_rect(
                previous_center,
                canvas_bounds=self._pen_preview_bounds(previous_center),
            ).united(self._active_draw_dirty_rect(previous_pad))
            if not self._pen_size_controller.is_resizing:
                self._pen_size_controller.set_cursor_position(position)
            step_delta: int = int(
                getattr(
                    QWheelEvent,
                    "DefaultDeltasPerStep",
                    DEFAULT_WHEEL_DELTA_PER_STEP,
                )
            )
            self._pen_size_controller.apply_wheel_delta(
                event.angleDelta().y(),
                step_delta=step_delta,
            )
            new_center: QPoint | None = self._pen_size_controller.preview_center
            new_pad: int = self._pen_dirty_padding()
            new_rect: QRect = self._pen_size_controller.preview_dirty_rect(
                new_center,
                canvas_bounds=self._pen_preview_bounds(new_center),
            ).united(self._active_draw_dirty_rect(new_pad))
            self._update_dirty_rect(previous_rect.united(new_rect))
            event.accept()
            return

        if self._active_tool is ToolType.RULER and not self._is_crosshair_zoom_modifier(
            event.modifiers()
        ):
            position = event.position().toPoint()
            self._raw_cursor_position = position
            previous_rect = self._ruler_tool.size_preview_dirty_rect().united(
                self._ruler_tool.preview_dirty_rect()
            )
            step_delta = int(
                getattr(
                    QWheelEvent,
                    "DefaultDeltasPerStep",
                    DEFAULT_WHEEL_DELTA_PER_STEP,
                )
            )
            self._ruler_tool.apply_wheel_delta(
                event.angleDelta().y(),
                step_delta=step_delta,
            )
            new_rect = self._ruler_tool.size_preview_dirty_rect().united(
                self._ruler_tool.preview_dirty_rect()
            )
            self._update_dirty_rect(previous_rect.united(new_rect))
            event.accept()
            return

        if (
            self._active_tool is ToolType.SECTION_ERASER
            and not self._is_crosshair_zoom_modifier(event.modifiers())
        ):
            position = event.position().toPoint()
            self._raw_cursor_position = position
            previous_rect = self._section_eraser_tool.preview_dirty_rect_for_point(
                self._section_eraser_tool.preview_center
            )
            if not self._section_eraser_tool.is_resizing_radius:
                self._section_eraser_tool.handle_mouse_move(position)
            step_delta = int(
                getattr(
                    QWheelEvent,
                    "DefaultDeltasPerStep",
                    DEFAULT_WHEEL_DELTA_PER_STEP,
                )
            )
            self._section_eraser_tool.apply_wheel_delta(
                event.angleDelta().y(),
                step_delta=step_delta,
            )
            new_rect = self._section_eraser_tool.preview_dirty_rect_for_point(
                self._section_eraser_tool.preview_center
            )
            self._update_dirty_rect(previous_rect.united(new_rect))
            event.accept()
            return

        if (
            self._active_tool is not ToolType.CROSSHAIR
            or not self._is_crosshair_zoom_modifier(event.modifiers())
        ):
            super().wheelEvent(event)
            return

        position = event.position().toPoint()
        self._raw_cursor_position = position
        previous_pos: QPoint | None = self._crosshair_tool.cursor_position
        previous_bounds: QRect = self._crosshair_tool.screen_bounds
        previous_padding: int = self._crosshair_tool.current_strip_padding(
            _DIRTY_RECT_PADDING
        )
        previous_hud: QRect = self._crosshair_tool.hud_dirty_rect(_DIRTY_RECT_PADDING)

        self._update_crosshair_display_context(position)
        new_bounds: QRect = self._crosshair_tool.screen_bounds
        self._crosshair_tool.handle_mouse_move(position)
        step_delta = int(
            getattr(QWheelEvent, "DefaultDeltasPerStep", DEFAULT_WHEEL_DELTA_PER_STEP)
        )
        previous_zoom: float = self._crosshair_tool.zoom_factor
        self._crosshair_tool.apply_wheel_delta(
            event.angleDelta().y(),
            step_delta=step_delta,
        )
        if self._crosshair_tool.zoom_factor != previous_zoom:
            log_event(
                _LOGGER,
                logging.DEBUG,
                "crosshair_zoom_changed",
                "Crosshair zoom level changed.",
                fields={"zoom_level": self._crosshair_tool.zoom_factor},
            )

        new_padding: int = self._crosshair_tool.current_strip_padding(
            _DIRTY_RECT_PADDING
        )
        new_hud: QRect = self._crosshair_tool.hud_dirty_rect(_DIRTY_RECT_PADDING)
        self._repaint_crosshair_preview(
            previous_pos,
            previous_padding,
            previous_hud,
            position,
            new_padding,
            new_hud,
            previous_bounds=previous_bounds,
            new_bounds=new_bounds,
        )
        event.accept()

    def leaveEvent(self, event: QEvent) -> None:
        """Clear passive cursor previews when the pointer leaves the overlay window."""
        if self._active_tool is ToolType.CROSSHAIR:
            previous_pos: QPoint | None = self._crosshair_tool.cursor_position
            previous_bounds: QRect = self._crosshair_tool.screen_bounds
            previous_padding: int = self._crosshair_tool.current_strip_padding(
                _DIRTY_RECT_PADDING
            )
            previous_hud: QRect = self._crosshair_tool.hud_dirty_rect(
                _DIRTY_RECT_PADDING
            )
            self._crosshair_tool.clear_preview()
            self._repaint_crosshair_preview(
                previous_pos,
                previous_padding,
                previous_hud,
                None,
                _DIRTY_RECT_PADDING,
                QRect(),
                previous_bounds=previous_bounds,
                new_bounds=None,
            )
        elif self._active_tool is ToolType.ERASER:
            previous_pos = self._eraser_tool.cursor_position
            self._eraser_tool.clear_preview()
            dirty_rect: QRect = self._eraser_tool.preview_dirty_rect_for_point(
                previous_pos
            )
            if not dirty_rect.isEmpty():
                self.update(dirty_rect)
        elif (
            self._active_tool is ToolType.DRAW
            and not self._pen_size_controller.is_resizing
        ):
            previous_pos = self._pen_size_controller.cursor_position
            self._pen_size_controller.clear_preview()
            dirty_rect = self._pen_size_controller.preview_dirty_rect(
                previous_pos, canvas_bounds=self._pen_preview_bounds(previous_pos)
            )
            if not dirty_rect.isEmpty():
                self.update(dirty_rect)
        elif (
            self._active_tool is ToolType.SECTION_ERASER
            and not self._section_eraser_tool.is_resizing_radius
        ):
            previous_pos = self._section_eraser_tool.cursor_position
            self._section_eraser_tool.clear_preview()
            dirty_rect = self._section_eraser_tool.preview_dirty_rect_for_point(
                previous_pos
            )
            if not dirty_rect.isEmpty():
                self.update(dirty_rect)
        super().leaveEvent(event)

    def changeEvent(self, event: QEvent) -> None:
        """Notify listeners when the overlay becomes active so the toolbar stays above it."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self.interaction_activated.emit()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Handle mouse press events by delegating to the active tool."""
        if self._mode is not OverlayMode.INTERACTIVE:
            return

        self.interaction_activated.emit()

        if event.button() == Qt.MouseButton.RightButton and bool(
            event.modifiers() & Qt.KeyboardModifier.AltModifier
        ):
            position: QPoint = event.position().toPoint()
            self._raw_cursor_position = position
            if self._active_tool is ToolType.SECTION_ERASER:
                previous_rect: QRect = (
                    self._section_eraser_tool.preview_dirty_rect_for_point(
                        self._section_eraser_tool.preview_center
                    )
                )
                self._section_eraser_tool.begin_radius_resize(position)
                new_rect: QRect = (
                    self._section_eraser_tool.preview_dirty_rect_for_point(
                        self._section_eraser_tool.preview_center
                    )
                )
                self._update_dirty_rect(previous_rect.united(new_rect))
                event.accept()
                return
            if self._active_tool is ToolType.DRAW:
                abandoned_draw_rect: QRect = self._active_draw_dirty_rect(
                    self._pen_dirty_padding()
                )
                self._is_dragging = False
                self._active_freehand_points.clear()
                self._active_freehand_path = QPainterPath()
                previous_center = self._pen_size_controller.preview_center
                previous_rect = self._pen_size_controller.preview_dirty_rect(
                    previous_center,
                    canvas_bounds=self._pen_preview_bounds(previous_center),
                ).united(abandoned_draw_rect)
                self._pen_size_controller.begin_resize(position)
                new_center = self._pen_size_controller.preview_center
                new_rect = self._pen_size_controller.preview_dirty_rect(
                    new_center,
                    canvas_bounds=self._pen_preview_bounds(new_center),
                )
                self._update_dirty_rect(previous_rect.united(new_rect))
                event.accept()
                return
            if self._active_tool is ToolType.RULER:
                self._update_ruler_display_context(position)
                previous_rect = self._ruler_tool.size_preview_dirty_rect().united(
                    self._ruler_tool.preview_dirty_rect()
                )
                self._ruler_tool.begin_size_resize(position)
                new_rect = self._ruler_tool.size_preview_dirty_rect()
                self._update_dirty_rect(previous_rect.united(new_rect))
                event.accept()
                return

        if self._active_tool is None or event.button() != Qt.MouseButton.LeftButton:
            return

        position = event.position().toPoint()
        self._raw_cursor_position = position
        self._shift_pressed = bool(
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        )

        if self._active_tool is ToolType.SECTION_ERASER:
            if self._section_eraser_tool.is_resizing_radius:
                event.accept()
                return
            self._section_eraser_tool.set_canvas_bounds(self.rect())
            previous_section_rect: QRect = (
                self._section_eraser_tool.preview_dirty_rect_for_point(
                    self._section_eraser_tool.preview_center
                )
            )
            self._section_eraser_tool.handle_mouse_press(position)
            new_section_rect: QRect = (
                self._section_eraser_tool.preview_dirty_rect_for_point(position)
            )
            self._update_dirty_rect(previous_section_rect.united(new_section_rect))
            event.accept()
            return

        if self._active_tool is ToolType.ERASER:
            previous_eraser_rect: QRect = (
                self._eraser_tool.preview_dirty_rect_for_point(
                    self._eraser_tool.cursor_position
                )
            )
            self._eraser_tool.handle_mouse_press(position)
            new_eraser_rect: QRect = self._eraser_tool.preview_dirty_rect_for_point(
                position
            )
            dirty_rect: QRect = previous_eraser_rect.united(new_eraser_rect)
            if not dirty_rect.isEmpty():
                self.update(dirty_rect)
            event.accept()
            return

        if self._active_tool is ToolType.CROSSHAIR:
            previous_pos: QPoint | None = self._crosshair_tool.cursor_position
            previous_bounds: QRect = self._crosshair_tool.screen_bounds
            previous_padding: int = self._crosshair_tool.current_strip_padding(
                _DIRTY_RECT_PADDING
            )
            previous_hud: QRect = self._crosshair_tool.hud_dirty_rect(
                _DIRTY_RECT_PADDING
            )
            self._update_crosshair_display_context(position)
            new_bounds: QRect = self._crosshair_tool.screen_bounds
            self._crosshair_tool.handle_mouse_press(position)
            new_hud: QRect = self._crosshair_tool.hud_dirty_rect(_DIRTY_RECT_PADDING)
            self._repaint_crosshair_preview(
                previous_pos,
                previous_padding,
                previous_hud,
                position,
                previous_padding,
                new_hud,
                previous_bounds=previous_bounds,
                new_bounds=new_bounds,
            )
            event.accept()
            return

        if self._active_tool is ToolType.RULER:
            if self._ruler_tool.is_resizing_size:
                event.accept()
                return
            if self._history.clear_redo_stack():
                self._emit_history_state()
            self._update_ruler_display_context(position)
            self._ruler_tool.set_modifiers(event.modifiers())
            self._ruler_tool.handle_mouse_press(position)
            ruler_dirty: QRect = self._ruler_tool.preview_dirty_rect()
            if not ruler_dirty.isEmpty():
                self.update(ruler_dirty)
            event.accept()
            return

        # ToolType.DRAW
        if self._pen_size_controller.is_resizing:
            event.accept()
            return
        if self._history.clear_redo_stack():
            self._emit_history_state()
        self._is_dragging = True
        self._drag_start_position = position
        self._current_position = position
        self._active_freehand_points.clear()
        self._active_freehand_path = QPainterPath()

        if not self._shift_pressed:
            dirty_rect = self._append_freehand_point(position)
            self.update(dirty_rect)
        else:
            self.update(
                self._line_dirty_rect(position, position, self._pen_dirty_padding())
            )

        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """Handle mouse move events with Shift-state reading and dirty-rect repaints."""
        if self._mode is not OverlayMode.INTERACTIVE or self._active_tool is None:
            return

        raw_position: QPoint = event.position().toPoint()
        self._raw_cursor_position = raw_position
        shift_now: bool = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)

        if self._active_tool is ToolType.SECTION_ERASER:
            previous_rect: QRect = (
                self._section_eraser_tool.preview_dirty_rect_for_point(
                    self._section_eraser_tool.preview_center
                )
            )
            if self._section_eraser_tool.is_resizing_radius:
                self._section_eraser_tool.update_radius_resize(raw_position)
            else:
                self._section_eraser_tool.handle_mouse_move(raw_position)
            new_rect: QRect = self._section_eraser_tool.preview_dirty_rect_for_point(
                self._section_eraser_tool.preview_center
            )
            self._update_dirty_rect(previous_rect.united(new_rect))
            event.accept()
            return

        if self._active_tool is ToolType.ERASER:
            previous_rect = self._eraser_tool.preview_dirty_rect_for_point(
                self._eraser_tool.cursor_position
            )
            self._eraser_tool.handle_mouse_move(raw_position)
            new_rect = self._eraser_tool.preview_dirty_rect_for_point(raw_position)
            dirty_rect: QRect = previous_rect.united(new_rect)
            if not dirty_rect.isEmpty():
                self.update(dirty_rect)
            event.accept()
            return

        if self._active_tool is ToolType.CROSSHAIR:
            previous_pos: QPoint | None = self._crosshair_tool.cursor_position
            previous_bounds: QRect = self._crosshair_tool.screen_bounds
            strip_padding: int = self._crosshair_tool.current_strip_padding(
                _DIRTY_RECT_PADDING
            )
            previous_hud: QRect = self._crosshair_tool.hud_dirty_rect(
                _DIRTY_RECT_PADDING
            )
            self._update_crosshair_display_context(raw_position)
            new_bounds: QRect = self._crosshair_tool.screen_bounds
            self._crosshair_tool.handle_mouse_move(raw_position)
            new_hud: QRect = self._crosshair_tool.hud_dirty_rect(_DIRTY_RECT_PADDING)
            self._repaint_crosshair_preview(
                previous_pos,
                strip_padding,
                previous_hud,
                raw_position,
                strip_padding,
                new_hud,
                previous_bounds=previous_bounds,
                new_bounds=new_bounds,
            )
            event.accept()
            return

        if self._active_tool is ToolType.RULER:
            if self._ruler_tool.is_resizing_size:
                previous_ruler_dirty: QRect = self._ruler_tool.size_preview_dirty_rect()
                self._ruler_tool.update_size_resize(raw_position)
                new_ruler_dirty: QRect = self._ruler_tool.size_preview_dirty_rect()
                self._update_dirty_rect(previous_ruler_dirty.united(new_ruler_dirty))
                event.accept()
                return
            if not self._ruler_tool.is_dragging:
                return
            self._shift_pressed = shift_now
            previous_ruler_dirty = self._ruler_tool.preview_dirty_rect()
            self._update_ruler_display_context(self._ruler_tool.start_position)
            self._ruler_tool.set_modifiers(event.modifiers())
            self._ruler_tool.handle_mouse_move(raw_position)
            new_ruler_dirty = self._ruler_tool.preview_dirty_rect()
            dirty_union: QRect = previous_ruler_dirty.united(new_ruler_dirty)
            if not dirty_union.isEmpty():
                self.update(dirty_union)
            event.accept()
            return

        if self._active_tool is ToolType.DRAW and self._pen_size_controller.is_resizing:
            previous_center = self._pen_size_controller.preview_center
            previous_rect = self._pen_size_controller.preview_dirty_rect(
                previous_center,
                canvas_bounds=self._pen_preview_bounds(previous_center),
            )
            self._pen_size_controller.update_resize(raw_position)
            new_center = self._pen_size_controller.preview_center
            new_rect = self._pen_size_controller.preview_dirty_rect(
                new_center,
                canvas_bounds=self._pen_preview_bounds(new_center),
            )
            self._update_dirty_rect(previous_rect.united(new_rect))
            event.accept()
            return

        if self._active_tool is ToolType.DRAW and not self._is_dragging:
            previous_center = self._pen_size_controller.preview_center
            previous_rect = self._pen_size_controller.preview_dirty_rect(
                previous_center,
                canvas_bounds=self._pen_preview_bounds(previous_center),
            )
            self._pen_size_controller.set_cursor_position(raw_position)
            new_rect = self._pen_size_controller.preview_dirty_rect(
                raw_position,
                canvas_bounds=self._pen_preview_bounds(raw_position),
            )
            self._update_dirty_rect(previous_rect.united(new_rect))
            event.accept()
            return

        if not self._is_dragging or self._active_tool is not ToolType.DRAW:
            return

        self._pen_size_controller.set_cursor_position(raw_position)
        previous_draw_pos: QPoint = QPoint(self._current_position)
        previous_shift: bool = self._shift_pressed
        self._shift_pressed = shift_now
        pad: int = self._pen_dirty_padding()

        if self._shift_pressed:
            self._current_position = self.snap_angle_45(
                self._drag_start_position,
                raw_position,
            )
            dirty_rect = self._line_dirty_rect(
                self._drag_start_position,
                previous_draw_pos,
                pad,
            ).united(
                self._line_dirty_rect(
                    self._drag_start_position,
                    self._current_position,
                    pad,
                )
            )
            if not previous_shift and not self._active_freehand_path.isEmpty():
                path_rect: QRect = (
                    self._active_freehand_path.controlPointRect()
                    .toAlignedRect()
                    .adjusted(-pad, -pad, pad, pad)
                )
                dirty_rect = dirty_rect.united(path_rect)
            self.update(dirty_rect)
        else:
            self._current_position = raw_position
            if previous_shift and not self._active_freehand_points:
                self._append_freehand_point(self._drag_start_position)
            dirty_rect = self._append_freehand_point(raw_position)
            if previous_shift:
                dirty_rect = dirty_rect.united(
                    self._line_dirty_rect(
                        self._drag_start_position,
                        previous_draw_pos,
                        pad,
                    )
                )
            self.update(dirty_rect)

        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """Finalize active stroke, eraser batch, or section-eraser radius resize drag."""
        if self._mode is not OverlayMode.INTERACTIVE or self._active_tool is None:
            return

        if event.button() == Qt.MouseButton.RightButton:
            if (
                self._active_tool is ToolType.SECTION_ERASER
                and self._section_eraser_tool.is_resizing_radius
            ):
                position: QPoint = event.position().toPoint()
                self._raw_cursor_position = position
                previous_rect: QRect = (
                    self._section_eraser_tool.preview_dirty_rect_for_point(
                        self._section_eraser_tool.preview_center
                    )
                )
                self._section_eraser_tool.end_radius_resize(position)
                new_rect: QRect = (
                    self._section_eraser_tool.preview_dirty_rect_for_point(
                        self._section_eraser_tool.preview_center
                    )
                )
                self._update_dirty_rect(previous_rect.united(new_rect))
                event.accept()
                return
            if (
                self._active_tool is ToolType.DRAW
                and self._pen_size_controller.is_resizing
            ):
                position = event.position().toPoint()
                self._raw_cursor_position = position
                previous_center = self._pen_size_controller.preview_center
                previous_rect = self._pen_size_controller.preview_dirty_rect(
                    previous_center,
                    canvas_bounds=self._pen_preview_bounds(previous_center),
                )
                self._pen_size_controller.end_resize(position)
                new_center = self._pen_size_controller.preview_center
                new_rect = self._pen_size_controller.preview_dirty_rect(
                    new_center,
                    canvas_bounds=self._pen_preview_bounds(new_center),
                )
                self._update_dirty_rect(previous_rect.united(new_rect))
                event.accept()
                return
            if (
                self._active_tool is ToolType.RULER
                and self._ruler_tool.is_resizing_size
            ):
                position = event.position().toPoint()
                self._raw_cursor_position = position
                previous_rect = self._ruler_tool.size_preview_dirty_rect()
                self._ruler_tool.end_size_resize(position)
                new_rect = self._ruler_tool.size_preview_dirty_rect()
                self._update_dirty_rect(previous_rect.united(new_rect))
                event.accept()
                return
            return

        if event.button() != Qt.MouseButton.LeftButton:
            return

        position = event.position().toPoint()
        self._raw_cursor_position = position
        self._shift_pressed = bool(
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        )

        if self._active_tool is ToolType.SECTION_ERASER:
            previous_release_rect: QRect = (
                self._section_eraser_tool.preview_dirty_rect_for_point(
                    self._section_eraser_tool.preview_center
                )
            )
            self._section_eraser_tool.handle_mouse_release(position)
            new_release_rect: QRect = (
                self._section_eraser_tool.preview_dirty_rect_for_point(
                    self._section_eraser_tool.preview_center
                )
            )
            self._update_dirty_rect(previous_release_rect.united(new_release_rect))
            event.accept()
            return

        if self._active_tool is ToolType.ERASER:
            self._eraser_tool.handle_mouse_release(position)
            event.accept()
            return

        if self._active_tool is ToolType.CROSSHAIR:
            self._crosshair_tool.handle_mouse_release(position)
            event.accept()
            return

        if self._active_tool is ToolType.RULER:
            if not self._ruler_tool.is_dragging:
                return
            previous_ruler_dirty: QRect = self._ruler_tool.preview_dirty_rect()
            self._update_ruler_display_context(self._ruler_tool.start_position)
            self._ruler_tool.set_modifiers(event.modifiers())
            self._ruler_tool.handle_mouse_release(position)
            if not previous_ruler_dirty.isEmpty():
                self.update(previous_ruler_dirty)
            event.accept()
            return

        if not self._is_dragging or self._active_tool is not ToolType.DRAW:
            return

        self._is_dragging = False
        committed_stroke: Stroke | None = None
        dirty_rect: QRect | None = None

        if self._shift_pressed:
            snapped_end: QPoint = self.snap_angle_45(
                self._drag_start_position,
                self._raw_cursor_position,
            )
            committed_stroke = StraightLineStroke(
                start_point=QPoint(self._drag_start_position),
                end_point=snapped_end,
                line_width=self._pen_size_controller.line_width,
            )
            dirty_rect = self._line_dirty_rect(
                self._drag_start_position,
                snapped_end,
                self._pen_dirty_padding(),
            )
        elif len(self._active_freehand_points) > 1:
            final_path: QPainterPath = QPainterPath(self._active_freehand_path)
            final_path.lineTo(QPointF(self._active_freehand_points[-1]))
            committed_stroke = FreehandStroke(
                points=tuple(self._active_freehand_points),
                painter_path=final_path,
                line_width=self._pen_size_controller.line_width,
            )
            dirty_rect = committed_stroke.bounding_rect(self._pen_dirty_padding())

        self._active_freehand_points.clear()
        self._active_freehand_path = QPainterPath()

        if committed_stroke is not None:
            self._commit_stroke(committed_stroke)

        if dirty_rect is not None and not dirty_rect.isEmpty():
            self.update(dirty_rect)

        event.accept()

    # --- Rendering ---

    def paintEvent(self, event: QPaintEvent) -> None:
        """Render committed strokes and active tool previews within the dirty event rect."""
        dirty_rect: QRect = event.rect()
        painter: QPainter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if self._mode is OverlayMode.INTERACTIVE:
            # Near-invisible alpha fill ensures Windows layered-window hit-testing
            # captures pointer input across empty transparent regions of the canvas.
            painter.fillRect(dirty_rect, QColor(0, 0, 0, 1))

        canvas_width: int = self.width()
        canvas_height: int = self.height()

        # 1. Render visible committed strokes intersecting the dirty rect
        for stroke in self._history.strokes:
            if not self._visibility.is_stroke_visible(stroke):
                continue

            bounds: QRect | None = self._stroke_bounding_rect(stroke)
            if bounds is not None and not bounds.intersects(dirty_rect):
                continue

            if isinstance(stroke, CarvedStroke):
                if stroke.style_kind is StrokeStyleKind.FREEHAND:
                    painter.fillPath(stroke.fill_path, self._pen_freehand.color())
                elif stroke.style_kind is StrokeStyleKind.STRAIGHT_LINE:
                    painter.fillPath(stroke.fill_path, self._pen_straight.color())
                elif stroke.style_kind is StrokeStyleKind.RULER:
                    painter.fillPath(stroke.fill_path, self._pen_ruler.color())
                elif stroke.style_kind is StrokeStyleKind.CROSSHAIR:
                    if self._pen_crosshair.color().alpha() <= 0:
                        continue
                    if stroke.screen_bounds is not None:
                        painter.save()
                        try:
                            painter.setClipRect(
                                stroke.screen_bounds,
                                Qt.ClipOperation.IntersectClip,
                            )
                            painter.fillPath(
                                stroke.fill_path, self._pen_crosshair.color()
                            )
                        finally:
                            painter.restore()
                    else:
                        painter.fillPath(stroke.fill_path, self._pen_crosshair.color())
            elif isinstance(stroke, FreehandStroke):
                if stroke.line_width == self._pen_freehand.width():
                    painter.setPen(self._pen_freehand)
                else:
                    freehand_pen: QPen = QPen(self._pen_freehand)
                    freehand_pen.setWidth(stroke.line_width)
                    painter.setPen(freehand_pen)
                painter.drawPath(stroke.painter_path)
            elif isinstance(stroke, StraightLineStroke):
                if stroke.line_width == self._pen_straight.width():
                    painter.setPen(self._pen_straight)
                else:
                    straight_pen: QPen = QPen(self._pen_straight)
                    straight_pen.setWidth(stroke.line_width)
                    painter.setPen(straight_pen)
                painter.drawLine(stroke.start_point, stroke.end_point)
            elif isinstance(stroke, AxisAlignedRulerStroke):
                if stroke.line_width == self._pen_ruler.width():
                    painter.setPen(self._pen_ruler)
                else:
                    ruler_pen: QPen = QPen(self._pen_ruler)
                    ruler_pen.setWidth(stroke.line_width)
                    painter.setPen(ruler_pen)
                painter.drawLine(stroke.start_point, stroke.end_point)
            elif isinstance(stroke, CrosshairSegmentStroke):
                if self._pen_crosshair.color().alpha() <= 0:
                    continue
                segment_pen: QPen = QPen(self._pen_crosshair)
                segment_pen.setWidth(stroke.line_width)
                segment_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                if stroke.screen_bounds is not None:
                    painter.save()
                    try:
                        painter.setClipRect(
                            stroke.screen_bounds,
                            Qt.ClipOperation.IntersectClip,
                        )
                        painter.setPen(segment_pen)
                        painter.drawLine(stroke.start_point, stroke.end_point)
                    finally:
                        painter.restore()
                else:
                    painter.setPen(segment_pen)
                    painter.drawLine(stroke.start_point, stroke.end_point)
            elif isinstance(stroke, FullscreenCrosshairStroke):
                if self._pen_crosshair.color().alpha() <= 0:
                    continue
                crosshair_bounds: QRect = (
                    stroke.screen_bounds
                    if stroke.screen_bounds is not None
                    else QRect(0, 0, canvas_width, canvas_height)
                )
                painter.save()
                try:
                    painter.setClipRect(
                        crosshair_bounds,
                        Qt.ClipOperation.IntersectClip,
                    )
                    if stroke.line_width == self._pen_crosshair.width():
                        painter.setPen(self._pen_crosshair)
                    else:
                        scaled_pen: QPen = QPen(self._pen_crosshair)
                        scaled_pen.setWidth(stroke.line_width)
                        painter.setPen(scaled_pen)
                    center: QPoint = stroke.center_point
                    painter.drawLine(
                        crosshair_bounds.left(),
                        center.y(),
                        crosshair_bounds.left() + crosshair_bounds.width(),
                        center.y(),
                    )
                    painter.drawLine(
                        center.x(),
                        crosshair_bounds.top(),
                        center.x(),
                        crosshair_bounds.top() + crosshair_bounds.height(),
                    )
                finally:
                    painter.restore()

        # 2. Render active tool preview
        if self._mode is OverlayMode.INTERACTIVE and self._active_tool is not None:
            if self._active_tool is ToolType.RULER:
                self._ruler_tool.render_active_preview(painter)
            elif self._active_tool is ToolType.CROSSHAIR:
                self._crosshair_tool.render_active_preview(painter)
            elif self._active_tool is ToolType.ERASER:
                self._eraser_tool.render_active_preview(painter)
            elif self._active_tool is ToolType.SECTION_ERASER:
                self._section_eraser_tool.render_active_preview(painter)
            elif self._active_tool is ToolType.DRAW:
                if self._is_dragging:
                    if self._shift_pressed:
                        painter.setPen(self._pen_straight)
                        painter.drawLine(
                            self._drag_start_position,
                            self._current_position,
                        )
                    elif not self._active_freehand_path.isEmpty():
                        painter.setPen(self._pen_freehand)
                        painter.drawPath(self._active_freehand_path)
                self._pen_size_controller.render_preview(
                    painter,
                    show_hover_ring=not self._is_dragging,
                    canvas_bounds=self._pen_preview_bounds(
                        self._pen_size_controller.preview_center
                    ),
                )

        painter.end()
