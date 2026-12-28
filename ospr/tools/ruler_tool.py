"""Interactive axis-aligned ruler tool with HiDPI physical-pixel HUD for OSPR."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen

from ospr.models.axis_aligned_ruler_stroke import AxisAlignedRulerStroke
from ospr.models.stroke import DEFAULT_STROKE_LINE_WIDTH
from ospr.tools.drawing_tool import DrawingTool
from ospr.tools.stroke_size_control import StrokeSizeController

_HUD_HORIZONTAL_PADDING: int = 10
_HUD_VERTICAL_PADDING: int = 5
_HUD_LINE_OFFSET: int = 24
_HUD_SCREEN_MARGIN: int = 8
_DIRTY_RECT_PADDING: int = 14


@dataclass(frozen=True, slots=True)
class RulerMeasurement:
    """Ruler measurement values expressed strictly in physical display pixels.

    All displayed and stored distances in this dataclass are in **physical pixels**
    (Qt logical coordinates multiplied by the active display's ``devicePixelRatio``).
    """

    length_px: int
    start_edge_px: int
    end_edge_px: int
    is_vertical: bool
    device_pixel_ratio: float


class RulerTool(DrawingTool):
    """Axis-aligned ruler drawing tool (horizontal by default, vertical with modifier).

    Displays a live measurement HUD while dragging showing line length and the
    distance from each end of the line to the nearest screen edge (left/right
    edges for horizontal rulers, top/bottom edges for vertical rulers).
    """

    def __init__(
        self,
        on_stroke_committed: Callable[[AxisAlignedRulerStroke], None] | None = None,
        vertical_modifier: Qt.KeyboardModifier = Qt.KeyboardModifier.ShiftModifier,
        *,
        line_width: int = DEFAULT_STROKE_LINE_WIDTH,
        on_line_width_changed: Callable[[int], None] | None = None,
    ) -> None:
        """Initialize the ruler tool.

        Args:
            on_stroke_committed: Optional callback invoked with the committed
                ``AxisAlignedRulerStroke`` when a non-zero drag is released.
            vertical_modifier: Keyboard modifier that switches the ruler from
                horizontal to vertical orientation (defaults to Shift).
        """
        self._on_stroke_committed: Callable[[AxisAlignedRulerStroke], None] | None = (
            on_stroke_committed
        )
        self._vertical_modifier: Qt.KeyboardModifier = vertical_modifier
        self._on_line_width_changed: Callable[[int], None] | None = (
            on_line_width_changed
        )

        self._is_dragging: bool = False
        self._is_vertical: bool = False
        self._start_position: QPoint = QPoint()
        self._raw_cursor_position: QPoint = QPoint()
        self._end_position: QPoint = QPoint()

        self._screen_bounds: QRect = QRect(0, 0, 1920, 1080)
        self._device_pixel_ratio: float = 1.0
        self._last_committed_stroke: AxisAlignedRulerStroke | None = None

        self._pen_ruler: QPen = QPen(
            QColor(14, 165, 233, 240),
            DEFAULT_STROKE_LINE_WIDTH,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.SquareCap,
        )
        self._size_controller: StrokeSizeController = StrokeSizeController(
            initial_width=line_width,
            accent_color=QColor(14, 165, 233, 235),
            on_width_changed=self._handle_line_width_changed,
        )
        self._pen_ruler.setWidth(self._size_controller.line_width)
        self._pen_guide: QPen = QPen(
            QColor(14, 165, 233, 120),
            1,
            Qt.PenStyle.DashLine,
        )
        self._hud_font: QFont = QFont("Segoe UI", 9, QFont.Weight.Bold)
        self._hud_bg_color: QColor = QColor(17, 24, 39, 220)
        self._hud_text_color: QColor = QColor(255, 255, 255, 255)
        self._hud_border_color: QColor = QColor(14, 165, 233, 0)

    @property
    def is_dragging(self) -> bool:
        """Return True while the user is actively dragging a ruler measurement."""
        return self._is_dragging

    @property
    def is_vertical(self) -> bool:
        """Return True when the ruler is constrained to vertical orientation."""
        return self._is_vertical

    @property
    def vertical_modifier(self) -> Qt.KeyboardModifier:
        """Return the Qt keyboard modifier that activates vertical ruler mode."""
        return self._vertical_modifier

    @property
    def start_position(self) -> QPoint:
        """Return the logical anchor position where the ruler drag began."""
        return QPoint(self._start_position)

    @property
    def end_position(self) -> QPoint:
        """Return the current axis-aligned logical endpoint of the ruler."""
        return QPoint(self._end_position)

    @property
    def screen_bounds(self) -> QRect:
        """Return the logical screen bounding rectangle used for edge-distance measurements."""
        return QRect(self._screen_bounds)

    @property
    def device_pixel_ratio(self) -> float:
        """Return the active display devicePixelRatio used for physical-pixel scaling."""
        return self._device_pixel_ratio

    @property
    def last_committed_stroke(self) -> AxisAlignedRulerStroke | None:
        """Return the most recently committed ruler stroke, if any."""
        return self._last_committed_stroke

    @property
    def line_width(self) -> int:
        """Return the active ruler stroke width in logical pixels."""
        return self._size_controller.line_width

    @property
    def is_resizing_size(self) -> bool:
        """Return True while an Alt+Right-Click ruler size resize drag is active."""
        return self._size_controller.is_resizing

    @property
    def size_preview_center(self) -> QPoint | None:
        """Return the center point of the active ruler resize preview ring."""
        return self._size_controller.preview_center

    @property
    def pending_wheel_delta(self) -> int:
        """Return the accumulated unconsumed vertical wheel angle delta."""
        return self._size_controller.pending_wheel_delta

    @property
    def hud_bg_color(self) -> QColor:
        """Return the current measurement HUD background QColor."""
        return QColor(self._hud_bg_color)

    @property
    def hud_text_color(self) -> QColor:
        """Return the current measurement HUD text QColor."""
        return QColor(self._hud_text_color)

    @property
    def hud_border_color(self) -> QColor:
        """Return the current measurement HUD border QColor."""
        return QColor(self._hud_border_color)

    def set_hud_colors(
        self,
        bg: QColor | None = None,
        text: QColor | None = None,
        border: QColor | None = None,
    ) -> None:
        """Update themed measurement HUD pill colors (ADR 7 theme toggles)."""
        if bg is not None:
            self._hud_bg_color = QColor(bg)
        if text is not None:
            self._hud_text_color = QColor(text)
        if border is not None:
            self._hud_border_color = QColor(border)

    def _handle_line_width_changed(self, new_width: int) -> None:
        """Sync ``_pen_ruler`` width and notify external listeners."""
        self._pen_ruler.setWidth(new_width)
        if self._on_line_width_changed is not None:
            self._on_line_width_changed(new_width)

    def set_line_width(self, width: int | float) -> bool:
        """Validate, clamp, and update the ruler line width (ADR 16)."""
        return self._size_controller.set_line_width(width)

    def apply_wheel_delta(self, delta_y: int, step_delta: int = 120) -> bool:
        """Accumulate wheel delta and adjust ruler line width in ``±1 px`` steps."""
        return self._size_controller.apply_wheel_delta(delta_y, step_delta=step_delta)

    def begin_size_resize(self, position: QPoint) -> None:
        """Start an Alt+Right-Click ruler width resize drag at ``position``."""
        self._is_dragging = False
        self._size_controller.begin_resize(position)

    def update_size_resize(self, position: QPoint) -> bool:
        """Update ruler width live during an Alt+Right-Click resize drag."""
        return self._size_controller.update_resize(position)

    def end_size_resize(self, position: QPoint) -> None:
        """Finalize an Alt+Right-Click resize drag, keeping the updated width."""
        self._size_controller.end_resize(position)

    def cancel_size_resize(self) -> bool:
        """Cancel an active resize drag and restore the pre-drag width."""
        return self._size_controller.cancel_resize()

    def size_preview_dirty_rect(self) -> QRect:
        """Return the dirty rectangle enclosing the active resize preview ring and pill."""
        return self._size_controller.preview_dirty_rect(
            self._size_controller.preview_center,
            canvas_bounds=self._screen_bounds,
        )

    def set_display_context(
        self,
        screen_bounds: QRect,
        device_pixel_ratio: float,
    ) -> None:
        """Update the screen logical bounds and HiDPI scale factor for measurements.

        Args:
            screen_bounds: Bounding rectangle of the active screen in overlay-local
                logical coordinates.
            device_pixel_ratio: HiDPI scale factor (physical pixels per logical pixel).
        """
        if not screen_bounds.isNull():
            self._screen_bounds = QRect(screen_bounds)
        self._device_pixel_ratio = (
            float(device_pixel_ratio) if device_pixel_ratio > 0.0 else 1.0
        )

    def set_vertical_mode(self, vertical: bool) -> None:
        """Switch between horizontal (False) and vertical (True) orientation.

        Args:
            vertical: True to constrain the ruler vertically, False for horizontally.
        """
        self._is_vertical = vertical
        if self._is_dragging:
            self._end_position = self._constrain_endpoint(
                self._start_position,
                self._raw_cursor_position,
                self._is_vertical,
            )

    def set_modifiers(self, modifiers: Qt.KeyboardModifier) -> None:
        """Update vertical mode based on the supplied Qt keyboard modifiers."""
        self.set_vertical_mode(bool(modifiers & self._vertical_modifier))

    @staticmethod
    def _constrain_endpoint(
        start: QPoint,
        raw_target: QPoint,
        vertical: bool,
    ) -> QPoint:
        """Constrain the endpoint to a perfectly horizontal or perfectly vertical line."""
        if vertical:
            return QPoint(start.x(), raw_target.y())
        return QPoint(raw_target.x(), start.y())

    def compute_measurement(self) -> RulerMeasurement:
        """Compute line length and screen-edge distances in physical pixels.

        Returns:
            A ``RulerMeasurement`` whose values are strictly in **physical pixels**,
            computed by scaling Qt logical pixel distances by ``devicePixelRatio``.
        """
        # Displayed ruler units: PHYSICAL PIXELS (px), calculated from Qt logical
        # coordinates multiplied by the active display's devicePixelRatio on HiDPI screens.
        dpr: float = self._device_pixel_ratio

        if self._is_vertical:
            y1: int = min(self._start_position.y(), self._end_position.y())
            y2: int = max(self._start_position.y(), self._end_position.y())
            bounds_top: int = self._screen_bounds.top()
            bounds_bottom: int = (
                self._screen_bounds.top() + self._screen_bounds.height()
            )

            logical_length: int = y2 - y1
            logical_top_distance: int = max(0, y1 - bounds_top)
            logical_bottom_distance: int = max(0, bounds_bottom - y2)

            return RulerMeasurement(
                length_px=round(logical_length * dpr),
                start_edge_px=round(logical_top_distance * dpr),
                end_edge_px=round(logical_bottom_distance * dpr),
                is_vertical=True,
                device_pixel_ratio=dpr,
            )

        x1: int = min(self._start_position.x(), self._end_position.x())
        x2: int = max(self._start_position.x(), self._end_position.x())
        bounds_left: int = self._screen_bounds.left()
        bounds_right: int = self._screen_bounds.left() + self._screen_bounds.width()

        logical_length = x2 - x1
        logical_left_distance: int = max(0, x1 - bounds_left)
        logical_right_distance: int = max(0, bounds_right - x2)

        return RulerMeasurement(
            length_px=round(logical_length * dpr),
            start_edge_px=round(logical_left_distance * dpr),
            end_edge_px=round(logical_right_distance * dpr),
            is_vertical=False,
            device_pixel_ratio=dpr,
        )

    def format_measurement_label(
        self,
        measurement: RulerMeasurement | None = None,
    ) -> str:
        """Format the live HUD label text in physical pixels.

        Args:
            measurement: Optional precomputed measurement; computed if omitted.

        Returns:
            Formatted label string showing physical pixel length and edge distances.
        """
        data: RulerMeasurement = (
            measurement if measurement is not None else self.compute_measurement()
        )
        # Units shown in the HUD label are PHYSICAL PIXELS (px), scaled by devicePixelRatio.
        if data.is_vertical:
            return (
                f"Length: {data.length_px}px  |  "
                f"Top: {data.start_edge_px}px  |  "
                f"Bottom: {data.end_edge_px}px"
            )
        return (
            f"Length: {data.length_px}px  |  "
            f"Left: {data.start_edge_px}px  |  "
            f"Right: {data.end_edge_px}px"
        )

    @staticmethod
    def hud_line_offset_for_width(
        line_width: int,
        *,
        vertical: bool = False,
    ) -> int:
        """Return safe HUD pill center offset from a ruler centerline of ``line_width``."""
        half_width: int = max(1, line_width) // 2
        if vertical:
            return max(16, half_width + 12)
        return max(_HUD_LINE_OFFSET, half_width + 16)

    def _compute_hud_rect(
        self,
        hud_text: str,
        font_metrics: QFontMetrics | None = None,
    ) -> QRect:
        """Compute the clamped screen-local bounding rectangle for the measurement HUD pill."""
        metrics: QFontMetrics = (
            font_metrics if font_metrics is not None else QFontMetrics(self._hud_font)
        )
        pill_rect: QRect = metrics.boundingRect(hud_text).adjusted(
            -_HUD_HORIZONTAL_PADDING,
            -_HUD_VERTICAL_PADDING,
            _HUD_HORIZONTAL_PADDING,
            _HUD_VERTICAL_PADDING,
        )

        bounds_left: int = self._screen_bounds.left()
        bounds_right: int = self._screen_bounds.left() + self._screen_bounds.width()
        bounds_top: int = self._screen_bounds.top()
        bounds_bottom: int = self._screen_bounds.top() + self._screen_bounds.height()

        if self._is_vertical:
            x: int = self._start_position.x()
            y1: int = min(self._start_position.y(), self._end_position.y())
            y2: int = max(self._start_position.y(), self._end_position.y())
            mid_y: int = (y1 + y2) // 2

            line_offset: int = self.hud_line_offset_for_width(
                self._size_controller.line_width, vertical=True
            )
            center_x: int = x + (pill_rect.width() // 2) + line_offset
            if center_x + (pill_rect.width() // 2) > bounds_right - _HUD_SCREEN_MARGIN:
                center_x = x - (pill_rect.width() // 2) - line_offset
            pill_rect.moveCenter(QPoint(center_x, mid_y))
        else:
            y: int = self._start_position.y()
            x1: int = min(self._start_position.x(), self._end_position.x())
            x2: int = max(self._start_position.x(), self._end_position.x())
            mid_x: int = (x1 + x2) // 2

            line_offset = self.hud_line_offset_for_width(
                self._size_controller.line_width, vertical=False
            )
            center_y: int = y - line_offset
            if center_y - (pill_rect.height() // 2) < bounds_top + _HUD_SCREEN_MARGIN:
                center_y = y + line_offset
            pill_rect.moveCenter(QPoint(mid_x, center_y))

        # Clamp pill inside screen bounds so measurements are never clipped off-screen
        if pill_rect.left() < bounds_left + _HUD_SCREEN_MARGIN:
            pill_rect.moveLeft(bounds_left + _HUD_SCREEN_MARGIN)
        elif pill_rect.right() > bounds_right - _HUD_SCREEN_MARGIN:
            pill_rect.moveRight(bounds_right - _HUD_SCREEN_MARGIN)

        if pill_rect.top() < bounds_top + _HUD_SCREEN_MARGIN:
            pill_rect.moveTop(bounds_top + _HUD_SCREEN_MARGIN)
        elif pill_rect.bottom() > bounds_bottom - _HUD_SCREEN_MARGIN:
            pill_rect.moveBottom(bounds_bottom - _HUD_SCREEN_MARGIN)

        return pill_rect

    def preview_dirty_rect(self) -> QRect:
        """Return a dirty QRect covering the active ruler line, screen-edge guides, and HUD."""
        if not self._is_dragging:
            return QRect()

        bounds_left: int = self._screen_bounds.left()
        bounds_top: int = self._screen_bounds.top()
        bounds_width: int = max(1, self._screen_bounds.width())
        bounds_height: int = max(1, self._screen_bounds.height())

        strip_pad: int = max(
            _DIRTY_RECT_PADDING, (self._size_controller.line_width // 2) + 8
        )
        if self._is_vertical:
            x: int = self._start_position.x()
            guide_rect: QRect = QRect(
                x - strip_pad,
                bounds_top,
                strip_pad * 2,
                bounds_height,
            )
        else:
            y: int = self._start_position.y()
            guide_rect = QRect(
                bounds_left,
                y - strip_pad,
                bounds_width,
                strip_pad * 2,
            )

        hud_text: str = self.format_measurement_label()
        hud_rect: QRect = self._compute_hud_rect(hud_text).adjusted(
            -_DIRTY_RECT_PADDING,
            -_DIRTY_RECT_PADDING,
            _DIRTY_RECT_PADDING,
            _DIRTY_RECT_PADDING,
        )
        return guide_rect.united(hud_rect)

    def handle_mouse_press(self, position: QPoint) -> None:
        """Start an axis-aligned ruler drag at the specified position."""
        if self._size_controller.is_resizing:
            return
        self._is_dragging = True
        self._start_position = QPoint(position)
        self._raw_cursor_position = QPoint(position)
        self._end_position = QPoint(position)

    def handle_mouse_move(self, position: QPoint) -> None:
        """Update the ruler endpoint while dragging along the active axis."""
        if self._size_controller.is_resizing:
            self._size_controller.update_resize(position)
            return
        self._raw_cursor_position = QPoint(position)
        if not self._is_dragging:
            return
        self._end_position = self._constrain_endpoint(
            self._start_position,
            self._raw_cursor_position,
            self._is_vertical,
        )

    def handle_mouse_release(self, position: QPoint) -> None:
        """Finalize the ruler drag and commit an AxisAlignedRulerStroke."""
        if not self._is_dragging:
            return

        self._raw_cursor_position = QPoint(position)
        self._end_position = self._constrain_endpoint(
            self._start_position,
            self._raw_cursor_position,
            self._is_vertical,
        )
        self._is_dragging = False

        if self._start_position == self._end_position:
            return

        stroke: AxisAlignedRulerStroke = AxisAlignedRulerStroke(
            start_point=QPoint(self._start_position),
            end_point=QPoint(self._end_position),
            is_vertical=self._is_vertical,
            line_width=self._size_controller.line_width,
        )
        self._last_committed_stroke = stroke
        if self._on_stroke_committed is not None:
            self._on_stroke_committed(stroke)

    def cancel(self) -> None:
        """Cancel any active ruler drag or size resize without committing a stroke."""
        self._is_dragging = False
        self._size_controller.cancel_resize()

    def render_active_preview(self, painter: QPainter) -> None:
        """Render the live axis-aligned ruler line, screen-edge guides, and physical-pixel HUD."""
        if self._size_controller.is_resizing:
            self._size_controller.render_preview(
                painter,
                show_hover_ring=False,
                canvas_bounds=self._screen_bounds,
            )
            return
        if not self._is_dragging:
            return

        bounds_left: int = self._screen_bounds.left()
        bounds_right: int = self._screen_bounds.left() + self._screen_bounds.width()
        bounds_top: int = self._screen_bounds.top()
        bounds_bottom: int = self._screen_bounds.top() + self._screen_bounds.height()

        # Draw main ruler segment
        painter.setPen(self._pen_ruler)
        painter.drawLine(self._start_position, self._end_position)

        # Draw dashed guide extensions to the nearest screen edges
        painter.setPen(self._pen_guide)
        if self._is_vertical:
            x: int = self._start_position.x()
            y1: int = min(self._start_position.y(), self._end_position.y())
            y2: int = max(self._start_position.y(), self._end_position.y())
            painter.drawLine(x, bounds_top, x, y1)
            painter.drawLine(x, y2, x, bounds_bottom)
        else:
            y: int = self._start_position.y()
            x1: int = min(self._start_position.x(), self._end_position.x())
            x2: int = max(self._start_position.x(), self._end_position.x())
            painter.drawLine(bounds_left, y, x1, y)
            painter.drawLine(x2, y, bounds_right, y)

        # Draw live physical-pixel measurement label pill
        measurement: RulerMeasurement = self.compute_measurement()
        hud_text: str = self.format_measurement_label(measurement)

        painter.setFont(self._hud_font)
        pill_rect: QRect = self._compute_hud_rect(hud_text, painter.fontMetrics())

        if self._hud_border_color.alpha() > 0:
            painter.setPen(QPen(self._hud_border_color, 1))
        else:
            painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._hud_bg_color)
        painter.drawRoundedRect(pill_rect, 5, 5)

        painter.setPen(self._hud_text_color)
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, hud_text)
