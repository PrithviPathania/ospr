"""Full-screen transparent drawing overlay window for OSPR."""

from __future__ import annotations

import ctypes
import math
import sys
from collections.abc import Iterable
from ctypes import wintypes
from enum import Enum

from PySide6.QtCore import QPoint, QPointF, QRect, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QScreen,
    QShowEvent,
)
from PySide6.QtWidgets import QApplication, QWidget

from ospr.history.history_manager import HistoryAction, HistoryManager
from ospr.models.axis_aligned_ruler_stroke import AxisAlignedRulerStroke
from ospr.models.freehand_stroke import FreehandStroke
from ospr.models.fullscreen_crosshair_stroke import FullscreenCrosshairStroke
from ospr.models.straight_line_stroke import StraightLineStroke
from ospr.models.stroke import Stroke
from ospr.tools.drawing_tool import ToolType

_GWL_EXSTYLE: int = -20
_WS_EX_TRANSPARENT: int = 0x00000020
_WS_EX_LAYERED: int = 0x00080000
_SWP_NOSIZE: int = 0x0001
_SWP_NOMOVE: int = 0x0002
_SWP_NOZORDER: int = 0x0004
_SWP_NOACTIVATE: int = 0x0010
_SWP_FRAMECHANGED: int = 0x0020

_DIRTY_RECT_PADDING: int = 12
_ERASER_SEARCH_RADIUS: float = 18.0
_RULER_HUD_VERTICAL_MARGIN: int = 44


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
    if sys.platform != "win32" or not window_handle:
        return False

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
        set_window_pos(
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
    return True


class ScreenDrawingOverlayWindow(QWidget):
    """Frameless, always-on-top, transparent drawing overlay covering the full virtual desktop."""

    mode_changed: Signal = Signal(object)
    history_state_changed: Signal = Signal(bool, bool)

    def __init__(
        self,
        history_manager: HistoryManager | None = None,
        parent_widget: QWidget | None = None,
    ) -> None:
        """Initialize the full-virtual-desktop transparent overlay window in STANDBY mode.

        Args:
            history_manager: Optional shared HistoryManager for stroke storage and undo/redo.
            parent_widget: Optional parent widget.
        """
        super().__init__(parent_widget)

        self._history_manager: HistoryManager = (
            history_manager if history_manager is not None else HistoryManager()
        )
        self._mode: OverlayMode = OverlayMode.STANDBY
        self._active_tool: ToolType | None = None

        self._is_dragging: bool = False
        self._shift_pressed: bool = False
        self._drag_start_position: QPoint = QPoint()
        self._current_position: QPoint = QPoint()
        self._raw_cursor_position: QPoint = QPoint()

        self._active_freehand_points: list[QPoint] = []
        self._active_freehand_path: QPainterPath = QPainterPath()
        self._active_erased_batch: list[Stroke] = []

        self._pen_freehand: QPen = QPen(
            QColor(239, 68, 68, 240),
            3,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        self._pen_straight: QPen = QPen(
            QColor(245, 158, 11, 240),
            3,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
        )
        self._pen_ruler: QPen = QPen(
            QColor(14, 165, 233, 240),
            3,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.SquareCap,
        )
        self._pen_crosshair: QPen = QPen(
            QColor(168, 85, 247, 220),
            2,
            Qt.PenStyle.DashLine,
        )
        self._pen_crosshair_guide: QPen = QPen(
            QColor(168, 85, 247, 100),
            1,
            Qt.PenStyle.DotLine,
        )
        self._pen_ruler_guide: QPen = QPen(
            QColor(14, 165, 233, 120),
            1,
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
    def history_manager(self) -> HistoryManager:
        """Return the underlying stroke history manager."""
        return self._history_manager

    @property
    def shift_pressed(self) -> bool:
        """Return whether the Shift modifier is currently active."""
        return self._shift_pressed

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
        self.update()

    def _on_screen_geometry_changed(self, _geometry: QRect) -> None:
        """Recompute virtual desktop geometry when an existing display changes resolution."""
        self._configure_virtual_desktop_geometry()
        self.update()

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
            self._cancel_active_gesture()

        self._apply_click_through_state(is_standby)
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
        self._active_tool = tool
        self._cancel_active_gesture()

        target_mode: OverlayMode = (
            OverlayMode.INTERACTIVE if tool is not None else OverlayMode.STANDBY
        )
        self.set_mode(target_mode)

        if previous_tool is ToolType.CROSSHAIR or tool is ToolType.CROSSHAIR:
            self.update()

    def _cancel_active_gesture(self) -> None:
        """Reset any in-progress mouse drag state."""
        self._is_dragging = False
        self._active_freehand_points.clear()
        self._active_freehand_path = QPainterPath()
        self._active_erased_batch.clear()

    def undo(self) -> None:
        """Undo the most recent stroke action and repaint the affected region."""
        action: HistoryAction | None = self._history_manager.undo()
        if action is None:
            return
        self._emit_history_state()
        self._repaint_strokes(action.strokes)

    def redo(self) -> None:
        """Redo the most recently undone stroke action and repaint the affected region."""
        action: HistoryAction | None = self._history_manager.redo()
        if action is None:
            return
        self._emit_history_state()
        self._repaint_strokes(action.strokes)

    def clear_all(self) -> None:
        """Clear all strokes from the canvas as an undoable action."""
        cleared_strokes: tuple[Stroke, ...] = (
            self._history_manager.clear_all_strokes()
        )
        self._cancel_active_gesture()
        if not cleared_strokes:
            return
        self._emit_history_state()
        self._repaint_strokes(cleared_strokes)

    def _emit_history_state(self) -> None:
        """Notify listeners of current undo and redo availability."""
        self.history_state_changed.emit(
            self._history_manager.can_undo,
            self._history_manager.can_redo,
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
    def _line_dirty_rect(start: QPoint, end: QPoint, padding: int = _DIRTY_RECT_PADDING) -> QRect:
        """Return a padded QRect enclosing the segment between start and end."""
        return QRect(start, end).normalized().adjusted(-padding, -padding, padding, padding)

    def _ruler_dirty_rect(self, start: QPoint, end: QPoint) -> QRect:
        """Return a dirty QRect covering the horizontal ruler line, guides, and HUD pill."""
        y: int = start.y()
        top: int = max(0, y - _RULER_HUD_VERTICAL_MARGIN)
        bottom: int = min(self.height(), y + _DIRTY_RECT_PADDING)
        return QRect(0, top, self.width(), max(1, bottom - top))

    def _crosshair_dirty_rects(self, center: QPoint, padding: int = _DIRTY_RECT_PADDING) -> tuple[QRect, QRect]:
        """Return horizontal and vertical strip rects for a full-canvas crosshair."""
        horizontal_strip: QRect = QRect(
            0,
            center.y() - padding,
            self.width(),
            padding * 2,
        )
        vertical_strip: QRect = QRect(
            center.x() - padding,
            0,
            padding * 2,
            self.height(),
        )
        return horizontal_strip, vertical_strip

    def _stroke_bounding_rect(self, stroke: Stroke) -> QRect | None:
        """Return the padded bounding QRect of a stroke, or None if it spans the full canvas."""
        if isinstance(stroke, FreehandStroke):
            return stroke.bounding_rect(_DIRTY_RECT_PADDING)
        if isinstance(stroke, StraightLineStroke):
            return self._line_dirty_rect(stroke.start_point, stroke.end_point)
        if isinstance(stroke, AxisAlignedRulerStroke):
            return self._line_dirty_rect(stroke.start_point, stroke.end_point)
        if isinstance(stroke, FullscreenCrosshairStroke):
            return None
        return None

    def _repaint_strokes(self, strokes: Iterable[Stroke]) -> None:
        """Repaint only the dirty region occupied by the given strokes."""
        dirty_region: QRect = QRect()
        for stroke in strokes:
            if isinstance(stroke, FullscreenCrosshairStroke):
                horizontal_strip, vertical_strip = self._crosshair_dirty_rects(
                    stroke.center_point
                )
                self.update(horizontal_strip)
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

        if count == 1:
            self._active_freehand_path = QPainterPath()
            self._active_freehand_path.moveTo(QPointF(new_point))
            return self._line_dirty_rect(new_point, new_point)

        previous_point: QPoint = self._active_freehand_points[-2]
        if count == 2:
            midpoint: QPointF = (QPointF(previous_point) + QPointF(new_point)) * 0.5
            self._active_freehand_path.quadTo(QPointF(previous_point), midpoint)
            return self._line_dirty_rect(previous_point, new_point)

        prior_point: QPoint = self._active_freehand_points[-3]
        midpoint = (QPointF(previous_point) + QPointF(new_point)) * 0.5
        self._active_freehand_path.quadTo(QPointF(previous_point), midpoint)

        segment_rect: QRect = self._line_dirty_rect(previous_point, new_point)
        curve_rect: QRect = self._line_dirty_rect(prior_point, previous_point)
        return segment_rect.united(curve_rect)

    # --- Input Event Handlers ---

    def _update_shift_state(self, is_shift_down: bool) -> None:
        """Update tracked Shift state and refresh any active Draw preview immediately."""
        if is_shift_down == self._shift_pressed:
            return

        previous_pos: QPoint = QPoint(self._current_position)
        previous_path_rect: QRect = (
            self._active_freehand_path.controlPointRect()
            .toAlignedRect()
            .adjusted(
                -_DIRTY_RECT_PADDING,
                -_DIRTY_RECT_PADDING,
                _DIRTY_RECT_PADDING,
                _DIRTY_RECT_PADDING,
            )
            if not self._active_freehand_path.isEmpty()
            else QRect()
        )

        self._shift_pressed = is_shift_down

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
            self._drag_start_position, previous_pos
        ).united(self._line_dirty_rect(self._drag_start_position, self._current_position))
        if not previous_path_rect.isEmpty():
            dirty_rect = dirty_rect.united(previous_path_rect)
        self.update(dirty_rect)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Track Shift key press events to toggle 45-degree snapping mid-drag."""
        is_shift: bool = event.key() == Qt.Key.Key_Shift or bool(
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        )
        if is_shift:
            self._update_shift_state(True)
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        """Track Shift key release events to update 45-degree snapping immediately."""
        if event.key() == Qt.Key.Key_Shift:
            self._update_shift_state(False)
            event.accept()
            return
        super().keyReleaseEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Handle mouse press events for the active interactive tool."""
        if (
            self._mode is not OverlayMode.INTERACTIVE
            or self._active_tool is None
            or event.button() != Qt.MouseButton.LeftButton
        ):
            return

        position: QPoint = event.position().toPoint()
        self._raw_cursor_position = position
        self._shift_pressed = bool(
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        )

        if self._active_tool is ToolType.ERASER:
            self._is_dragging = True
            self._active_erased_batch = []
            self._erase_at(position)
            event.accept()
            return

        self._is_dragging = True
        self._drag_start_position = position
        self._current_position = position
        self._active_freehand_points.clear()
        self._active_freehand_path = QPainterPath()

        if self._active_tool is ToolType.DRAW and not self._shift_pressed:
            dirty_rect: QRect = self._append_freehand_point(position)
            self.update(dirty_rect)
        elif self._active_tool is ToolType.CROSSHAIR:
            h_strip, v_strip = self._crosshair_dirty_rects(position)
            self.update(h_strip)
            self.update(v_strip)
        elif self._active_tool is ToolType.RULER:
            self.update(self._ruler_dirty_rect(position, position))
        else:
            self.update(self._line_dirty_rect(position, position))

        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """Handle mouse move events with Shift-state reading and dirty-rect repaints."""
        if self._mode is not OverlayMode.INTERACTIVE or self._active_tool is None:
            return

        raw_position: QPoint = event.position().toPoint()
        self._raw_cursor_position = raw_position
        shift_now: bool = bool(
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        )

        if self._active_tool is ToolType.ERASER:
            if self._is_dragging:
                self._erase_at(raw_position)
                event.accept()
            return

        if not self._is_dragging:
            if self._active_tool is ToolType.CROSSHAIR:
                previous_pos: QPoint = QPoint(self._current_position)
                self._current_position = raw_position
                for strip in (
                    *self._crosshair_dirty_rects(previous_pos),
                    *self._crosshair_dirty_rects(raw_position),
                ):
                    self.update(strip)
                event.accept()
            return

        previous_pos = QPoint(self._current_position)
        previous_shift: bool = self._shift_pressed
        self._shift_pressed = shift_now

        if self._active_tool is ToolType.RULER:
            self._current_position = QPoint(
                raw_position.x(),
                self._drag_start_position.y(),
            )
            self.update(
                self._ruler_dirty_rect(
                    self._drag_start_position,
                    self._current_position,
                )
            )
        elif self._active_tool is ToolType.CROSSHAIR:
            self._current_position = raw_position
            for strip in (
                *self._crosshair_dirty_rects(previous_pos),
                *self._crosshair_dirty_rects(raw_position),
            ):
                self.update(strip)
        elif self._active_tool is ToolType.DRAW:
            if self._shift_pressed:
                self._current_position = self.snap_angle_45(
                    self._drag_start_position,
                    raw_position,
                )
                dirty_rect: QRect = self._line_dirty_rect(
                    self._drag_start_position,
                    previous_pos,
                ).united(
                    self._line_dirty_rect(
                        self._drag_start_position,
                        self._current_position,
                    )
                )
                if not previous_shift and not self._active_freehand_path.isEmpty():
                    path_rect: QRect = (
                        self._active_freehand_path.controlPointRect()
                        .toAlignedRect()
                        .adjusted(
                            -_DIRTY_RECT_PADDING,
                            -_DIRTY_RECT_PADDING,
                            _DIRTY_RECT_PADDING,
                            _DIRTY_RECT_PADDING,
                        )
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
                            previous_pos,
                        )
                    )
                self.update(dirty_rect)

        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """Finalize and commit the active stroke or eraser batch on left mouse release."""
        if (
            self._mode is not OverlayMode.INTERACTIVE
            or self._active_tool is None
            or event.button() != Qt.MouseButton.LeftButton
            or not self._is_dragging
        ):
            return

        self._is_dragging = False
        self._shift_pressed = bool(
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        )

        if self._active_tool is ToolType.ERASER:
            if self._active_erased_batch:
                self._history_manager.record_erase_batch(self._active_erased_batch)
                self._active_erased_batch.clear()
                self._emit_history_state()
            event.accept()
            return

        committed_stroke: Stroke | None = None
        dirty_rect: QRect | None = None

        if self._active_tool is ToolType.CROSSHAIR:
            committed_stroke = FullscreenCrosshairStroke(
                center_point=QPoint(self._current_position)
            )
        elif self._active_tool is ToolType.RULER:
            committed_stroke = AxisAlignedRulerStroke(
                start_point=QPoint(self._drag_start_position),
                end_point=QPoint(self._current_position),
            )
            dirty_rect = self._ruler_dirty_rect(
                self._drag_start_position,
                self._current_position,
            )
        elif self._active_tool is ToolType.DRAW:
            if self._shift_pressed:
                snapped_end: QPoint = self.snap_angle_45(
                    self._drag_start_position,
                    self._raw_cursor_position,
                )
                committed_stroke = StraightLineStroke(
                    start_point=QPoint(self._drag_start_position),
                    end_point=snapped_end,
                )
                dirty_rect = self._line_dirty_rect(
                    self._drag_start_position,
                    snapped_end,
                )
            elif len(self._active_freehand_points) > 1:
                final_path: QPainterPath = QPainterPath(self._active_freehand_path)
                final_path.lineTo(QPointF(self._active_freehand_points[-1]))
                committed_stroke = FreehandStroke(
                    points=tuple(self._active_freehand_points),
                    painter_path=final_path,
                )
                dirty_rect = committed_stroke.bounding_rect(_DIRTY_RECT_PADDING)

        self._active_freehand_points.clear()
        self._active_freehand_path = QPainterPath()

        if committed_stroke is not None:
            self._history_manager.record_stroke(committed_stroke)
            self._emit_history_state()

        if dirty_rect is not None and not dirty_rect.isEmpty():
            self.update(dirty_rect)
        elif committed_stroke is not None:
            self._repaint_strokes((committed_stroke,))

        event.accept()

    def _erase_at(self, cursor_position: QPoint) -> None:
        """Erase all strokes intersecting the eraser radius around cursor_position."""
        erased_now: list[Stroke] = []
        for stroke in self._history_manager.strokes:
            if stroke.hit_test(cursor_position, _ERASER_SEARCH_RADIUS):
                erased_now.append(stroke)

        for stroke in erased_now:
            if self._history_manager.remove_stroke_immediately(stroke):
                self._active_erased_batch.append(stroke)

        if erased_now:
            self._repaint_strokes(erased_now)

    # --- Rendering ---

    def paintEvent(self, event: QPaintEvent) -> None:
        """Render committed strokes and active previews within the dirty event rect."""
        dirty_rect: QRect = event.rect()
        painter: QPainter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if self._mode is OverlayMode.INTERACTIVE:
            # Near-invisible alpha fill ensures Windows layered-window hit-testing
            # captures pointer input across empty transparent regions of the canvas.
            painter.fillRect(dirty_rect, QColor(0, 0, 0, 1))

        canvas_width: int = self.width()
        canvas_height: int = self.height()

        # 1. Render committed strokes intersecting the dirty rect
        for stroke in self._history_manager.strokes:
            bounds: QRect | None = self._stroke_bounding_rect(stroke)
            if bounds is not None and not bounds.intersects(dirty_rect):
                continue

            if isinstance(stroke, FreehandStroke):
                painter.setPen(self._pen_freehand)
                painter.drawPath(stroke.painter_path)
            elif isinstance(stroke, StraightLineStroke):
                painter.setPen(self._pen_straight)
                painter.drawLine(stroke.start_point, stroke.end_point)
            elif isinstance(stroke, AxisAlignedRulerStroke):
                painter.setPen(self._pen_ruler)
                painter.drawLine(stroke.start_point, stroke.end_point)
            elif isinstance(stroke, FullscreenCrosshairStroke):
                painter.setPen(self._pen_crosshair)
                center: QPoint = stroke.center_point
                painter.drawLine(0, center.y(), canvas_width, center.y())
                painter.drawLine(center.x(), 0, center.x(), canvas_height)

        # 2. Render active in-progress gesture or passive crosshair guide
        if self._is_dragging and self._active_tool is not None:
            if self._active_tool is ToolType.RULER:
                painter.setPen(self._pen_ruler)
                painter.drawLine(self._drag_start_position, self._current_position)
                self._draw_ruler_hud(painter)
            elif self._active_tool is ToolType.CROSSHAIR:
                painter.setPen(self._pen_crosshair)
                center = self._current_position
                painter.drawLine(0, center.y(), canvas_width, center.y())
                painter.drawLine(center.x(), 0, center.x(), canvas_height)
            elif self._active_tool is ToolType.DRAW:
                if self._shift_pressed:
                    painter.setPen(self._pen_straight)
                    painter.drawLine(
                        self._drag_start_position,
                        self._current_position,
                    )
                elif not self._active_freehand_path.isEmpty():
                    painter.setPen(self._pen_freehand)
                    painter.drawPath(self._active_freehand_path)
        elif (
            self._mode is OverlayMode.INTERACTIVE
            and self._active_tool is ToolType.CROSSHAIR
            and not self._current_position.isNull()
        ):
            painter.setPen(self._pen_crosshair_guide)
            center = self._current_position
            painter.drawLine(0, center.y(), canvas_width, center.y())
            painter.drawLine(center.x(), 0, center.x(), canvas_height)

        painter.end()

    def _draw_ruler_hud(self, painter: QPainter) -> None:
        """Render the horizontal ruler guide extensions and pixel-distance HUD label."""
        y: int = self._drag_start_position.y()
        x1: int = min(self._drag_start_position.x(), self._current_position.x())
        x2: int = max(self._drag_start_position.x(), self._current_position.x())

        line_length: int = x2 - x1
        left_distance: int = x1
        right_distance: int = self.width() - x2

        painter.setPen(self._pen_ruler_guide)
        painter.drawLine(0, y, x1, y)
        painter.drawLine(x2, y, self.width(), y)

        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        hud_text: str = (
            f"Width: {line_length}px  |  Left: {left_distance}px  |  Right: {right_distance}px"
        )

        font_metrics = painter.fontMetrics()
        pill_rect: QRect = font_metrics.boundingRect(hud_text).adjusted(
            -10, -5, 10, 5
        )
        pill_rect.moveCenter(QPoint((x1 + x2) // 2, y - 24))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(17, 24, 39, 220))
        painter.drawRoundedRect(pill_rect, 5, 5)

        painter.setPen(QColor(255, 255, 255))
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, hud_text)
