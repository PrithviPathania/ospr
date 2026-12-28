"""Interactive full-screen crosshair guide tool with Ctrl+scroll line scaling for OSPR."""

from __future__ import annotations

from collections.abc import Callable
from itertools import pairwise

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen

from ospr.models.fullscreen_crosshair_stroke import (
    DEFAULT_CROSSHAIR_LINE_WIDTH,
    FullscreenCrosshairStroke,
)
from ospr.tools.drawing_tool import DrawingTool

CROSSHAIR_ZOOM_LEVELS: tuple[float, ...] = (
    1.0,
    1.5,
    2.0,
    3.0,
    4.0,
    6.0,
    8.0,
    12.0,
    16.0,
    25.0,
    36.0,
    50.0,
    75.0,
    110.0,
    160.0,
    240.0,
    360.0,
    540.0,
    800.0,
    1200.0,
    1800.0,
)
BASE_CROSSHAIR_LINE_WIDTH: int = DEFAULT_CROSSHAIR_LINE_WIDTH
DEFAULT_WHEEL_DELTA_PER_STEP: int = 120
DEFAULT_CROSSHAIR_OPACITY: int = 86
CROSSHAIR_COMMITTED_MAX_ALPHA: int = 255
CROSSHAIR_PASSIVE_GUIDE_MAX_ALPHA: int = 150
CROSSHAIR_SCALED_PREVIEW_MAX_ALPHA: int = 134


def opacity_percent_to_alpha(opacity_percent: int, max_alpha: int = 255) -> int:
    """Convert an opacity percentage (``0..100``) into a clamped alpha byte.

    Args:
        opacity_percent: Desired opacity in ``[0, 100]`` (values outside are clamped).
        max_alpha: Alpha value corresponding to ``100%`` opacity (defaults to ``255``).

    Returns:
        Rounded alpha channel value in ``[0, max_alpha]``.
    """
    clamped_percent: int = max(0, min(100, int(opacity_percent)))
    clamped_max: int = max(0, min(255, int(max_alpha)))
    return round(clamped_percent * clamped_max / 100)


_DEFAULT_STRIP_PADDING: int = 12
_STRIP_EXTRA_MARGIN: int = 8
_HUD_MIN_WIDTH: int = 92
_HUD_CHAR_WIDTH_ESTIMATE: int = 8
_HUD_HORIZONTAL_PADDING: int = 20
_HUD_HEIGHT: int = 24
_HUD_BASE_OFFSET: int = 18
_HUD_SCREEN_MARGIN: int = 8


class FullscreenCrosshairTool(DrawingTool):
    """Displays a passive crosshair preview following the cursor and commits crosses on click.

    Holding ``Ctrl + Scroll`` scales the committed crosshair line thickness/dash size
    through discrete steps from ``1×`` (``2 px``) through ``25×`` (``50 px``) all the way
    up to ``1800×`` (``3600 px``, full-screen coverage) with a live scaled preview and
    compact clamped zoom badge.
    """

    def __init__(
        self,
        on_stroke_committed: Callable[[FullscreenCrosshairStroke], None] | None = None,
        zoom_levels: tuple[float, ...] = CROSSHAIR_ZOOM_LEVELS,
        base_line_width: int = BASE_CROSSHAIR_LINE_WIDTH,
    ) -> None:
        """Initialize the full-screen crosshair tool.

        Args:
            on_stroke_committed: Optional callback invoked with the committed
                ``FullscreenCrosshairStroke`` whenever the user clicks.
            zoom_levels: Ordered ascending scale factors starting at ``1.0``.
            base_line_width: Committed crosshair stroke width in logical px at ``1.0×``.
        """
        if base_line_width < 1:
            raise ValueError("base_line_width must be at least 1 pixel")
        if not zoom_levels or zoom_levels[0] != 1.0:
            raise ValueError("zoom_levels must be non-empty and start with 1.0")
        if any(later <= earlier for earlier, later in pairwise(zoom_levels)):
            raise ValueError("zoom_levels must be strictly increasing")

        self._on_stroke_committed: (
            Callable[[FullscreenCrosshairStroke], None] | None
        ) = on_stroke_committed
        self._zoom_levels: tuple[float, ...] = zoom_levels
        self._base_line_width: int = base_line_width
        self._zoom_index: int = 0
        self._pending_wheel_delta: int = 0

        self._cursor_position: QPoint | None = None
        self._last_committed_stroke: FullscreenCrosshairStroke | None = None
        self._screen_bounds: QRect = QRect(0, 0, 1920, 1080)
        self._has_display_context: bool = False
        self._opacity_percent: int = DEFAULT_CROSSHAIR_OPACITY

        self._pen_passive_guide: QPen = QPen(
            QColor(
                168,
                85,
                247,
                opacity_percent_to_alpha(
                    DEFAULT_CROSSHAIR_OPACITY,
                    CROSSHAIR_PASSIVE_GUIDE_MAX_ALPHA,
                ),
            ),
            1,
            Qt.PenStyle.DotLine,
        )
        self._scaled_preview_color: QColor = QColor(
            168,
            85,
            247,
            opacity_percent_to_alpha(
                DEFAULT_CROSSHAIR_OPACITY,
                CROSSHAIR_SCALED_PREVIEW_MAX_ALPHA,
            ),
        )
        self._hud_bg_color: QColor = QColor(17, 24, 39, 225)
        self._hud_text_color: QColor = QColor(255, 255, 255, 255)
        self._hud_border_color: QColor = QColor(168, 85, 247, 190)
        self._hud_font: QFont = QFont("Segoe UI", 9, QFont.Weight.Bold)

    @property
    def cursor_position(self) -> QPoint | None:
        """Return the current passive guide cursor position, or None if hidden."""
        return (
            QPoint(self._cursor_position) if self._cursor_position is not None else None
        )

    @property
    def last_committed_stroke(self) -> FullscreenCrosshairStroke | None:
        """Return the most recently committed crosshair stroke, if any."""
        return self._last_committed_stroke

    @property
    def zoom_levels(self) -> tuple[float, ...]:
        """Return the configured ascending discrete scale multipliers."""
        return self._zoom_levels

    @property
    def zoom_index(self) -> int:
        """Return the current index into ``zoom_levels``."""
        return self._zoom_index

    @property
    def zoom_factor(self) -> float:
        """Return the active crosshair line scale multiplier (``1.0`` at default)."""
        return self._zoom_levels[self._zoom_index]

    @property
    def is_zoomed(self) -> bool:
        """Return True whenever line scaling is strictly above ``1.0×``."""
        return self.zoom_factor > 1.0

    @property
    def line_width(self) -> int:
        """Return the logical pixel width of committed crosshair lines at the active zoom."""
        return max(1, round(self._base_line_width * self.zoom_factor))

    @property
    def pending_wheel_delta(self) -> int:
        """Return the accumulated unconsumed vertical wheel angle delta."""
        return self._pending_wheel_delta

    @property
    def screen_bounds(self) -> QRect:
        """Return the active screen bounds in overlay-local logical coordinates."""
        return QRect(self._screen_bounds)

    @property
    def opacity_percent(self) -> int:
        """Return the current crosshair opacity percentage (``0..100``)."""
        return self._opacity_percent

    @property
    def passive_guide_alpha(self) -> int:
        """Return the current alpha channel of the passive dotted crosshair guide."""
        return self._pen_passive_guide.color().alpha()

    @property
    def scaled_preview_alpha(self) -> int:
        """Return the current alpha channel of the scaled crosshair preview band."""
        return self._scaled_preview_color.alpha()

    @property
    def hud_bg_color(self) -> QColor:
        """Return the current zoom HUD badge background QColor."""
        return QColor(self._hud_bg_color)

    @property
    def hud_text_color(self) -> QColor:
        """Return the current zoom HUD badge text QColor."""
        return QColor(self._hud_text_color)

    @property
    def hud_border_color(self) -> QColor:
        """Return the current zoom HUD badge border QColor."""
        return QColor(self._hud_border_color)

    def set_opacity(self, opacity_percent: int) -> None:
        """Scale passive guide and zoomed preview band alphas proportionally to ``opacity_percent``.

        The zoom HUD pill remains at full legibility even when opacity is set to ``0%``.
        """
        clamped: int = max(0, min(100, int(opacity_percent)))
        self._opacity_percent = clamped

        passive_color: QColor = self._pen_passive_guide.color()
        passive_color.setAlpha(
            opacity_percent_to_alpha(clamped, CROSSHAIR_PASSIVE_GUIDE_MAX_ALPHA)
        )
        self._pen_passive_guide.setColor(passive_color)

        self._scaled_preview_color.setAlpha(
            opacity_percent_to_alpha(clamped, CROSSHAIR_SCALED_PREVIEW_MAX_ALPHA)
        )

    def set_display_context(
        self,
        screen_bounds: QRect,
        _device_pixel_ratio: float = 1.0,
    ) -> None:
        """Update active screen bounds used to clip previews, strokes, and the zoom HUD."""
        if not screen_bounds.isEmpty():
            self._screen_bounds = QRect(screen_bounds)
            self._has_display_context = True

    def set_hud_colors(
        self,
        *,
        bg: QColor | None = None,
        text: QColor | None = None,
        border: QColor | None = None,
    ) -> None:
        """Update themed zoom HUD pill colors (supporting ADR 7 theme toggles)."""
        if bg is not None:
            self._hud_bg_color = QColor(bg)
        if text is not None:
            self._hud_text_color = QColor(text)
        if border is not None:
            self._hud_border_color = QColor(border)

    def apply_wheel_delta(
        self,
        delta_y: int,
        step_delta: int = DEFAULT_WHEEL_DELTA_PER_STEP,
    ) -> bool:
        """Accumulate vertical wheel angle delta and step crosshair line scale discretely.

        Args:
            delta_y: Vertical wheel delta (typically ``QWheelEvent.angleDelta().y()``).
            step_delta: Threshold per discrete zoom step (defaults to ``120``).

        Returns:
            True if ``zoom_index`` changed, False otherwise.
        """
        if delta_y == 0 or step_delta <= 0:
            return False

        self._pending_wheel_delta += delta_y
        previous_index: int = self._zoom_index
        max_index: int = len(self._zoom_levels) - 1

        while self._pending_wheel_delta >= step_delta:
            if self._zoom_index < max_index:
                self._zoom_index += 1
                self._pending_wheel_delta -= step_delta
            else:
                self._pending_wheel_delta = 0
                break

        while self._pending_wheel_delta <= -step_delta:
            if self._zoom_index > 0:
                self._zoom_index -= 1
                self._pending_wheel_delta += step_delta
            else:
                self._pending_wheel_delta = 0
                break

        return self._zoom_index != previous_index

    def set_zoom_index(self, index: int) -> None:
        """Set ``zoom_index`` directly (clamped to valid bounds)."""
        max_index: int = len(self._zoom_levels) - 1
        self._zoom_index = max(0, min(index, max_index))
        self._pending_wheel_delta = 0

    def reset_zoom(self) -> None:
        """Reset crosshair line scale back to default ``1.0×`` (``2 px``)."""
        self._zoom_index = 0
        self._pending_wheel_delta = 0

    def clear_preview(self) -> None:
        """Hide the passive preview guide and HUD while preserving active zoom level."""
        self._cursor_position = None

    def format_zoom_badge(self) -> str:
        """Format the compact zoom/width indicator label (e.g. ``6×  (12px)``)."""
        zoom_label: str = (
            f"{int(self.zoom_factor)}×"
            if self.zoom_factor.is_integer()
            else f"{self.zoom_factor:g}×"
        )
        return f"{zoom_label}  ({self.line_width}px)"

    @staticmethod
    def strip_padding_for_width(
        line_width: int,
        base_padding: int = _DEFAULT_STRIP_PADDING,
    ) -> int:
        """Return safe dirty-rect strip padding enclosing a crosshair of ``line_width``."""
        return max(base_padding, (max(1, line_width) // 2) + _STRIP_EXTRA_MARGIN)

    def current_strip_padding(
        self,
        base_padding: int = _DEFAULT_STRIP_PADDING,
    ) -> int:
        """Return dirty-rect strip padding for the active crosshair line width."""
        return self.strip_padding_for_width(self.line_width, base_padding)

    def hud_rect(self) -> QRect:
        """Return the screen-clamped overlay-local QRect of the zoom badge, or empty."""
        if self._cursor_position is None or not self.is_zoomed:
            return QRect()

        badge_text: str = self.format_zoom_badge()
        hud_width: int = max(
            _HUD_MIN_WIDTH,
            (len(badge_text) * _HUD_CHAR_WIDTH_ESTIMATE) + _HUD_HORIZONTAL_PADDING,
        )
        offset: int = max(_HUD_BASE_OFFSET, (self.line_width // 2) + 12)
        bounds_left: int = self._screen_bounds.left()
        bounds_right: int = self._screen_bounds.left() + self._screen_bounds.width()
        bounds_top: int = self._screen_bounds.top()
        bounds_bottom: int = self._screen_bounds.top() + self._screen_bounds.height()

        pill_x: int = self._cursor_position.x() + offset
        if pill_x + hud_width > bounds_right - _HUD_SCREEN_MARGIN:
            pill_x = self._cursor_position.x() - offset - hud_width

        pill_y: int = self._cursor_position.y() + offset
        if pill_y + _HUD_HEIGHT > bounds_bottom - _HUD_SCREEN_MARGIN:
            pill_y = self._cursor_position.y() - offset - _HUD_HEIGHT

        min_left: int = bounds_left + _HUD_SCREEN_MARGIN
        max_left: int = bounds_right - _HUD_SCREEN_MARGIN - hud_width
        if max_left >= min_left:
            pill_x = max(min_left, min(pill_x, max_left))
        else:
            pill_x = bounds_left

        min_top: int = bounds_top + _HUD_SCREEN_MARGIN
        max_top: int = bounds_bottom - _HUD_SCREEN_MARGIN - _HUD_HEIGHT
        if max_top >= min_top:
            pill_y = max(min_top, min(pill_y, max_top))
        else:
            pill_y = bounds_top

        return QRect(pill_x, pill_y, hud_width, _HUD_HEIGHT)

    def hud_dirty_rect(self, padding: int = _DEFAULT_STRIP_PADDING) -> QRect:
        """Return the padded dirty QRect covering the zoom badge HUD, or empty QRect."""
        rect: QRect = self.hud_rect()
        if rect.isEmpty():
            return QRect()
        return rect.adjusted(-padding, -padding, padding, padding)

    @staticmethod
    def dirty_rects_for_point(
        center: QPoint,
        canvas_width: int,
        canvas_height: int,
        padding: int = _DEFAULT_STRIP_PADDING,
        screen_bounds: QRect | None = None,
    ) -> tuple[QRect, QRect]:
        """Return minimal horizontal and vertical dirty-rect strips for a crosshair.

        When ``screen_bounds`` is provided and non-empty, both strips are confined
        strictly inside ``screen_bounds`` so neighboring monitors are never invalidated.
        """
        if screen_bounds is not None and not screen_bounds.isEmpty():
            horizontal_strip: QRect = QRect(
                screen_bounds.left(),
                center.y() - padding,
                screen_bounds.width(),
                padding * 2,
            ).intersected(screen_bounds)
            vertical_strip: QRect = QRect(
                center.x() - padding,
                screen_bounds.top(),
                padding * 2,
                screen_bounds.height(),
            ).intersected(screen_bounds)
            return horizontal_strip, vertical_strip

        horizontal_strip = QRect(
            0,
            center.y() - padding,
            canvas_width,
            padding * 2,
        )
        vertical_strip = QRect(
            center.x() - padding,
            0,
            padding * 2,
            canvas_height,
        )
        return horizontal_strip, vertical_strip

    def handle_mouse_press(self, position: QPoint) -> None:
        """Commit a single-screen horizontal and vertical crosshair at the clicked point."""
        clicked_point: QPoint = QPoint(position)
        self._cursor_position = clicked_point

        committed_bounds: QRect | None = None
        if not self._screen_bounds.isEmpty() and (
            self._screen_bounds.contains(clicked_point) or self._has_display_context
        ):
            committed_bounds = QRect(self._screen_bounds)

        stroke: FullscreenCrosshairStroke = FullscreenCrosshairStroke(
            center_point=clicked_point,
            line_width=self.line_width,
            screen_bounds=committed_bounds,
        )
        self._last_committed_stroke = stroke
        if self._on_stroke_committed is not None:
            self._on_stroke_committed(stroke)

    def handle_mouse_move(self, position: QPoint) -> None:
        """Update the passive crosshair preview to follow the cursor."""
        self._cursor_position = QPoint(position)

    def handle_mouse_release(self, position: QPoint) -> None:
        """Keep the passive crosshair preview aligned with the cursor after click release."""
        self._cursor_position = QPoint(position)

    def render_active_preview(self, painter: QPainter) -> None:
        """Render the clipped passive crosshair guide and, when zoomed, scaled preview + badge."""
        if self._cursor_position is None:
            return

        canvas_rect: QRect = painter.window()
        if canvas_rect.width() <= 0 or canvas_rect.height() <= 0:
            return

        bounds: QRect = (
            self._screen_bounds.intersected(canvas_rect)
            if not self._screen_bounds.isEmpty()
            else canvas_rect
        )
        cx: int = self._cursor_position.x()
        cy: int = self._cursor_position.y()

        if not bounds.isEmpty():
            bounds_left: int = bounds.left()
            bounds_right: int = bounds.left() + bounds.width()
            bounds_top: int = bounds.top()
            bounds_bottom: int = bounds.top() + bounds.height()

            painter.save()
            try:
                painter.setClipRect(bounds, Qt.ClipOperation.IntersectClip)
                if self.is_zoomed and self._scaled_preview_color.alpha() > 0:
                    scaled_preview_pen: QPen = QPen(
                        self._scaled_preview_color,
                        self.line_width,
                        Qt.PenStyle.DashLine,
                    )
                    painter.setPen(scaled_preview_pen)
                    painter.drawLine(bounds_left, cy, bounds_right, cy)
                    painter.drawLine(cx, bounds_top, cx, bounds_bottom)

                if self._pen_passive_guide.color().alpha() > 0:
                    painter.setPen(self._pen_passive_guide)
                    painter.drawLine(bounds_left, cy, bounds_right, cy)
                    painter.drawLine(cx, bounds_top, cx, bounds_bottom)
            finally:
                painter.restore()

        if self.is_zoomed:
            self._render_zoom_badge(painter)

    def _render_zoom_badge(self, painter: QPainter) -> None:
        """Render the compact clamped zoom/width badge near the cursor."""
        pill_rect: QRect = self.hud_rect()
        if pill_rect.isEmpty():
            return

        painter.save()
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(QPen(self._hud_border_color, 1))
            painter.setBrush(self._hud_bg_color)
            painter.drawRoundedRect(pill_rect, 5, 5)

            painter.setFont(self._hud_font)
            painter.setPen(self._hud_text_color)
            painter.drawText(
                pill_rect.adjusted(4, 0, -4, 0),
                Qt.AlignmentFlag.AlignCenter,
                self.format_zoom_badge(),
            )
        finally:
            painter.restore()
