"""Interactive axis-aligned ruler tool with HiDPI physical-pixel HUD for OSPR."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen

from ospr.models.axis_aligned_ruler_stroke import AxisAlignedRulerStroke
from ospr.tools.drawing_tool import DrawingTool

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
            3,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.SquareCap,
        )
        self._pen_guide: QPen = QPen(
            QColor(14, 165, 233, 120),
            1,
            Qt.PenStyle.DashLine,
        )
        self._hud_font: QFont = QFont("Segoe UI", 9, QFont.Weight.Bold)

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

            center_x: int = x + (pill_rect.width() // 2) + 16
            if center_x + (pill_rect.width() // 2) > bounds_right - _HUD_SCREEN_MARGIN:
                center_x = x - (pill_rect.width() // 2) - 16
            pill_rect.moveCenter(QPoint(center_x, mid_y))
        else:
            y: int = self._start_position.y()
            x1: int = min(self._start_position.x(), self._end_position.x())
            x2: int = max(self._start_position.x(), self._end_position.x())
            mid_x: int = (x1 + x2) // 2

            center_y: int = y - _HUD_LINE_OFFSET
            if center_y - (pill_rect.height() // 2) < bounds_top + _HUD_SCREEN_MARGIN:
                center_y = y + _HUD_LINE_OFFSET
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

        if self._is_vertical:
            x: int = self._start_position.x()
            guide_rect: QRect = QRect(
                x - _DIRTY_RECT_PADDING,
                bounds_top,
                _DIRTY_RECT_PADDING * 2,
                bounds_height,
            )
        else:
            y: int = self._start_position.y()
            guide_rect = QRect(
                bounds_left,
                y - _DIRTY_RECT_PADDING,
                bounds_width,
                _DIRTY_RECT_PADDING * 2,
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
        self._is_dragging = True
        self._start_position = QPoint(position)
        self._raw_cursor_position = QPoint(position)
        self._end_position = QPoint(position)

    def handle_mouse_move(self, position: QPoint) -> None:
        """Update the ruler endpoint while dragging along the active axis."""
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
        )
        self._last_committed_stroke = stroke
        if self._on_stroke_committed is not None:
            self._on_stroke_committed(stroke)

    def cancel(self) -> None:
        """Cancel any active ruler drag without committing a stroke."""
        self._is_dragging = False

    def render_active_preview(self, painter: QPainter) -> None:
        """Render the live axis-aligned ruler line, screen-edge guides, and physical-pixel HUD."""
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

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(17, 24, 39, 220))
        painter.drawRoundedRect(pill_rect, 5, 5)

        painter.setPen(QColor(255, 255, 255))
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, hud_text)
