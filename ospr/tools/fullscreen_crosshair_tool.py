"""Interactive full-screen crosshair guide tool with Ctrl+scroll magnifier for OSPR."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen

from ospr.models.fullscreen_crosshair_stroke import FullscreenCrosshairStroke
from ospr.tools.crosshair_magnifier import (
    DEFAULT_LOUPE_BORDER_WIDTH,
    PIXEL_GRID_MIN_ZOOM,
    CrosshairMagnifier,
    MagnifierLayout,
)
from ospr.tools.drawing_tool import DrawingTool

_DEFAULT_STRIP_PADDING: int = 12
_VIEWPORT_EDGE_TICK_LENGTH: int = 10


class FullscreenCrosshairTool(DrawingTool):
    """Displays a passive dotted crosshair following the cursor and commits crosses on click.

    When magnified via ``Ctrl + Scroll`` (``zoom_factor > 1.0``), also renders an offset
    nearest-neighbor optical magnifier loupe with a clear passive-guide gap around the
    captured source patch.
    """

    def __init__(
        self,
        on_stroke_committed: Callable[[FullscreenCrosshairStroke], None] | None = None,
        magnifier: CrosshairMagnifier | None = None,
    ) -> None:
        """Initialize the full-screen crosshair tool.

        Args:
            on_stroke_committed: Optional callback invoked with the committed
                ``FullscreenCrosshairStroke`` whenever the user clicks.
            magnifier: Optional ``CrosshairMagnifier`` instance managing zoom state.
        """
        self._on_stroke_committed: Callable[[FullscreenCrosshairStroke], None] | None = (
            on_stroke_committed
        )
        self._magnifier: CrosshairMagnifier = (
            magnifier if magnifier is not None else CrosshairMagnifier()
        )
        self._cursor_position: QPoint | None = None
        self._last_committed_stroke: FullscreenCrosshairStroke | None = None
        self._screen_bounds: QRect = QRect(0, 0, 1920, 1080)
        self._device_pixel_ratio: float = 1.0

        self._pen_passive_guide: QPen = QPen(
            QColor(168, 85, 247, 130),
            1,
            Qt.PenStyle.DotLine,
        )
        self._badge_font: QFont = QFont("Segoe UI", 9, QFont.Weight.Bold)
        self._fallback_font: QFont = QFont("Segoe UI", 9, QFont.Weight.Medium)

    @property
    def cursor_position(self) -> QPoint | None:
        """Return the current passive guide cursor position, or None if hidden."""
        return QPoint(self._cursor_position) if self._cursor_position is not None else None

    @property
    def last_committed_stroke(self) -> FullscreenCrosshairStroke | None:
        """Return the most recently committed crosshair stroke, if any."""
        return self._last_committed_stroke

    @property
    def magnifier(self) -> CrosshairMagnifier:
        """Return the ``CrosshairMagnifier`` state helper owned by this tool."""
        return self._magnifier

    @property
    def zoom_factor(self) -> float:
        """Return the active magnification factor (``1.0`` when inactive)."""
        return self._magnifier.zoom_factor

    @property
    def screen_bounds(self) -> QRect:
        """Return the active screen bounds in overlay-local logical coordinates."""
        return QRect(self._screen_bounds)

    @property
    def device_pixel_ratio(self) -> float:
        """Return the active display devicePixelRatio used for coordinate display."""
        return self._device_pixel_ratio

    def set_display_context(
        self,
        screen_bounds: QRect,
        device_pixel_ratio: float,
    ) -> None:
        """Update active screen bounds and HiDPI scale factor for loupe layout & badge."""
        if not screen_bounds.isNull():
            self._screen_bounds = QRect(screen_bounds)
        self._device_pixel_ratio = (
            float(device_pixel_ratio) if device_pixel_ratio > 0.0 else 1.0
        )

    def set_loupe_colors(
        self,
        *,
        border: QColor | None = None,
        badge_bg: QColor | None = None,
        badge_text: QColor | None = None,
    ) -> None:
        """Update themed loupe chrome colors (supporting ADR 7 theme toggles)."""
        self._magnifier.set_theme_colors(
            border=border,
            badge_bg=badge_bg,
            badge_text=badge_text,
        )

    def clear_preview(self) -> None:
        """Hide the passive guide and release any transient pixmap while keeping zoom level."""
        self._cursor_position = None
        self._magnifier.clear_capture()

    def reset_zoom(self) -> None:
        """Reset magnification to ``1.0×`` and discard any transient capture."""
        self._magnifier.reset()

    def loupe_rect(self) -> QRect:
        """Return the overlay-local loupe frame QRect, or empty QRect when inactive."""
        if self._cursor_position is None or not self._magnifier.is_active:
            return QRect()
        return self._magnifier.compute_layout(
            self._cursor_position,
            self._screen_bounds,
        ).frame_rect

    def loupe_dirty_rect(self, padding: int = _DEFAULT_STRIP_PADDING) -> QRect:
        """Return the padded dirty QRect covering the active loupe, or empty QRect."""
        frame: QRect = self.loupe_rect()
        if frame.isEmpty():
            return QRect()
        return frame.adjusted(-padding, -padding, padding, padding)

    @staticmethod
    def dirty_rects_for_point(
        center: QPoint,
        canvas_width: int,
        canvas_height: int,
        padding: int = _DEFAULT_STRIP_PADDING,
    ) -> tuple[QRect, QRect]:
        """Return minimal horizontal and vertical dirty-rect strips for a crosshair."""
        horizontal_strip: QRect = QRect(
            0,
            center.y() - padding,
            canvas_width,
            padding * 2,
        )
        vertical_strip: QRect = QRect(
            center.x() - padding,
            0,
            padding * 2,
            canvas_height,
        )
        return horizontal_strip, vertical_strip

    def handle_mouse_press(self, position: QPoint) -> None:
        """Commit a full-screen horizontal and vertical crosshair at the clicked point."""
        clicked_point: QPoint = QPoint(position)
        self._cursor_position = clicked_point
        stroke: FullscreenCrosshairStroke = FullscreenCrosshairStroke(
            center_point=clicked_point
        )
        self._last_committed_stroke = stroke
        if self._on_stroke_committed is not None:
            self._on_stroke_committed(stroke)

    def handle_mouse_move(self, position: QPoint) -> None:
        """Update the passive dotted guide to follow the cursor."""
        self._cursor_position = QPoint(position)

    def handle_mouse_release(self, position: QPoint) -> None:
        """Keep the passive dotted guide aligned with the cursor after click release."""
        self._cursor_position = QPoint(position)

    def render_active_preview(self, painter: QPainter) -> None:
        """Render the passive dotted guide and, when zoomed, the offset magnifier loupe."""
        if self._cursor_position is None:
            return

        canvas_rect: QRect = painter.window()
        canvas_width: int = canvas_rect.width()
        canvas_height: int = canvas_rect.height()
        if canvas_width <= 0 or canvas_height <= 0:
            return

        cx: int = self._cursor_position.x()
        cy: int = self._cursor_position.y()
        painter.setPen(self._pen_passive_guide)

        if not self._magnifier.is_active:
            painter.drawLine(0, cy, canvas_width, cy)
            painter.drawLine(cx, 0, cx, canvas_height)
            return

        # Leave a clear gap across the source patch so grabWindow captures clean pixels
        gap_half: int = self._magnifier.passive_guide_gap_half()
        left_end: int = cx - gap_half
        right_start: int = cx + gap_half
        top_end: int = cy - gap_half
        bottom_start: int = cy + gap_half

        if left_end > 0:
            painter.drawLine(0, cy, left_end, cy)
        if right_start < canvas_width:
            painter.drawLine(right_start, cy, canvas_width, cy)
        if top_end > 0:
            painter.drawLine(cx, 0, cx, top_end)
        if bottom_start < canvas_height:
            painter.drawLine(cx, bottom_start, cx, canvas_height)

        self._render_magnifier_loupe(painter)

    def _render_magnifier_loupe(self, painter: QPainter) -> None:
        """Render the offset nearest-neighbor optical magnifier loupe and info badge."""
        if self._cursor_position is None or not self._magnifier.is_active:
            return

        layout: MagnifierLayout = self._magnifier.compute_layout(
            self._cursor_position,
            self._screen_bounds,
        )
        colors = self._magnifier.theme_colors

        painter.save()
        try:
            # 1. Outer card surface
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(colors.badge_bg)
            painter.drawRoundedRect(layout.frame_rect, 6, 6)

            # 2. Magnified pixel viewport (clipped, nearest-neighbor)
            painter.save()
            try:
                viewport: QRect = layout.viewport_rect
                painter.setClipRect(viewport)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                painter.setRenderHint(
                    QPainter.RenderHint.SmoothPixmapTransform, False
                )
                painter.fillRect(viewport, colors.matte_bg)

                pixmap = self._magnifier.captured_pixmap
                patch = self._magnifier.captured_patch

                if self._magnifier.capture_failed:
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    painter.setFont(self._fallback_font)
                    painter.setPen(colors.fallback_text)
                    painter.drawText(
                        viewport.adjusted(8, 8, -8, -8),
                        Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                        "Preview unavailable",
                    )
                else:
                    if (
                        pixmap is not None
                        and not pixmap.isNull()
                        and patch is not None
                        and not patch.clamped_local_rect.isEmpty()
                    ):
                        offset_x: int = (
                            patch.clamped_local_rect.x()
                            - patch.requested_local_rect.x()
                        )
                        offset_y: int = (
                            patch.clamped_local_rect.y()
                            - patch.requested_local_rect.y()
                        )
                        zoom_int: int = layout.zoom_int
                        dest_rect: QRect = QRect(
                            layout.patch_origin.x() + (offset_x * zoom_int),
                            layout.patch_origin.y() + (offset_y * zoom_int),
                            patch.clamped_local_rect.width() * zoom_int,
                            patch.clamped_local_rect.height() * zoom_int,
                        )
                        painter.drawPixmap(dest_rect, pixmap)

                    if self._magnifier.zoom_factor >= PIXEL_GRID_MIN_ZOOM:
                        self._draw_pixel_grid(painter, layout)

                    self._draw_center_reticle(painter, layout)
            finally:
                painter.restore()

            # 3. Compact zoom & physical-pixel coordinate badge
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            badge_text: str = self._magnifier.format_badge_text(
                self._cursor_position,
                self._screen_bounds,
                self._device_pixel_ratio,
            )
            painter.setFont(self._badge_font)
            painter.setPen(colors.badge_text)
            painter.drawText(
                layout.badge_rect.adjusted(4, 0, -4, 0),
                Qt.AlignmentFlag.AlignCenter,
                badge_text,
            )

            # 4. Outer themed border
            border_pen: QPen = QPen(colors.border, DEFAULT_LOUPE_BORDER_WIDTH)
            painter.setPen(border_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(
                layout.frame_rect.adjusted(1, 1, -1, -1),
                6,
                6,
            )
        finally:
            painter.restore()

    def _draw_pixel_grid(
        self,
        painter: QPainter,
        layout: MagnifierLayout,
    ) -> None:
        """Draw subtle 1-pixel cell boundaries aligned to magnified source pixels."""
        viewport: QRect = layout.viewport_rect
        zoom_int: int = layout.zoom_int
        if zoom_int <= 1:
            return

        painter.setPen(QPen(self._magnifier.theme_colors.grid_line, 1))

        vx_end: int = viewport.x() + viewport.width()
        vy_end: int = viewport.y() + viewport.height()

        start_x: int = layout.patch_origin.x()
        while start_x < viewport.x():
            start_x += zoom_int
        for x in range(start_x, vx_end, zoom_int):
            painter.drawLine(x, viewport.y(), x, vy_end - 1)

        start_y: int = layout.patch_origin.y()
        while start_y < viewport.y():
            start_y += zoom_int
        for y in range(start_y, vy_end, zoom_int):
            painter.drawLine(viewport.x(), y, vx_end - 1, y)

    def _draw_center_reticle(
        self,
        painter: QPainter,
        layout: MagnifierLayout,
    ) -> None:
        """Draw an unobscured dual-contrast target reticle around the center pixel."""
        colors = self._magnifier.theme_colors
        viewport: QRect = layout.viewport_rect
        center: QRect = layout.center_pixel_rect

        # Subtle edge alignment ticks along the center row/column
        mid_x: int = center.x() + (center.width() // 2)
        mid_y: int = center.y() + (center.height() // 2)
        vx_start: int = viewport.x()
        vx_end: int = viewport.x() + viewport.width() - 1
        vy_start: int = viewport.y()
        vy_end: int = viewport.y() + viewport.height() - 1

        painter.setPen(QPen(colors.reticle_inner, 1))
        painter.drawLine(vx_start, mid_y, vx_start + _VIEWPORT_EDGE_TICK_LENGTH, mid_y)
        painter.drawLine(vx_end - _VIEWPORT_EDGE_TICK_LENGTH, mid_y, vx_end, mid_y)
        painter.drawLine(mid_x, vy_start, mid_x, vy_start + _VIEWPORT_EDGE_TICK_LENGTH)
        painter.drawLine(mid_x, vy_end - _VIEWPORT_EDGE_TICK_LENGTH, mid_x, vy_end)

        # Exterior dual-contrast box leaves the magnified target pixel 100% unobscured
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(colors.reticle_outer, 1))
        painter.drawRect(
            center.x() - 2,
            center.y() - 2,
            center.width() + 3,
            center.height() + 3,
        )
        painter.setPen(QPen(colors.reticle_inner, 1))
        painter.drawRect(
            center.x() - 1,
            center.y() - 1,
            center.width() + 1,
            center.height() + 1,
        )
