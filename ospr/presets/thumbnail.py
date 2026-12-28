"""Vector-only RAM thumbnail renderer for OSPR presets (ADR 1).

Strictly renders thumbnails exclusively from OSPR's own vector stroke models —
NEVER captures desktop screenshots or reads underlying screen pixels.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap

from ospr.models.axis_aligned_ruler_stroke import AxisAlignedRulerStroke
from ospr.models.carved_stroke import CarvedStroke, StrokeStyleKind
from ospr.models.crosshair_segment_stroke import CrosshairSegmentStroke
from ospr.models.freehand_stroke import FreehandStroke
from ospr.models.fullscreen_crosshair_stroke import FullscreenCrosshairStroke
from ospr.models.straight_line_stroke import StraightLineStroke
from ospr.presets.models import Preset
from ospr.settings.theme import DARK_PALETTE, ThemePalette, parse_css_color_rgba

THUMBNAIL_DEFAULT_SIZE: QSize = QSize(160, 90)
_PADDING: float = 6.0

_COLOR_FREEHAND: QColor = QColor(239, 68, 68, 240)
_COLOR_STRAIGHT: QColor = QColor(245, 158, 11, 240)
_COLOR_RULER: QColor = QColor(14, 165, 233, 240)
_COLOR_CROSSHAIR: QColor = QColor(168, 85, 247, 220)


def _carved_color(style_kind: StrokeStyleKind) -> QColor:
    if style_kind is StrokeStyleKind.FREEHAND:
        return _COLOR_FREEHAND
    if style_kind is StrokeStyleKind.STRAIGHT_LINE:
        return _COLOR_STRAIGHT
    if style_kind is StrokeStyleKind.RULER:
        return _COLOR_RULER
    return _COLOR_CROSSHAIR


def render_preset_thumbnail(
    preset: Preset | None,
    size: QSize = THUMBNAIL_DEFAULT_SIZE,
    palette: ThemePalette = DARK_PALETTE,
    *,
    device_pixel_ratio: float = 1.0,
) -> QPixmap:
    """Render a vector-only ``QPixmap`` thumbnail strictly from ``preset.strokes``."""
    dpr: float = max(1.0, float(device_pixel_ratio))
    logical_w: int = max(32, size.width())
    logical_h: int = max(24, size.height())
    pixmap: QPixmap = QPixmap(round(logical_w * dpr), round(logical_h * dpr))
    pixmap.setDevicePixelRatio(dpr)

    bg_color: QColor = QColor(*parse_css_color_rgba(palette.dialog_input_bg))
    muted_color: QColor = QColor(*parse_css_color_rgba(palette.dialog_text_muted))
    border_color: QColor = QColor(*parse_css_color_rgba(palette.dialog_border))
    pixmap.fill(bg_color)

    painter: QPainter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if preset is None:
            dashed_pen: QPen = QPen(border_color, 1.0, Qt.PenStyle.DashLine)
            painter.setPen(dashed_pen)
            painter.drawRoundedRect(
                QRectF(6.0, 6.0, logical_w - 12.0, logical_h - 12.0),
                4.0,
                4.0,
            )
            font: QFont = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
            painter.setFont(font)
            painter.setPen(muted_color)
            painter.drawText(
                QRect(0, 0, logical_w, logical_h),
                Qt.AlignmentFlag.AlignCenter,
                "Empty",
            )
            return pixmap

        # Subtle synthetic reference frame representing canvas_reference proportions
        canvas_w: float = float(max(1, preset.canvas_reference.width))
        canvas_h: float = float(max(1, preset.canvas_reference.height))
        avail_w: float = max(1.0, logical_w - (2.0 * _PADDING))
        avail_h: float = max(1.0, logical_h - (2.0 * _PADDING))
        scale: float = min(avail_w / canvas_w, avail_h / canvas_h)
        drawn_w: float = canvas_w * scale
        drawn_h: float = canvas_h * scale
        offset_x: float = (logical_w - drawn_w) * 0.5
        offset_y: float = (logical_h - drawn_h) * 0.5

        canvas_rect: QRectF = QRectF(offset_x, offset_y, drawn_w, drawn_h)
        grid_color: QColor = QColor(border_color)
        grid_color.setAlpha(min(90, grid_color.alpha()))
        painter.setPen(QPen(grid_color, 1.0))
        painter.drawRect(canvas_rect)

        painter.save()
        try:
            painter.setClipRect(canvas_rect)
            painter.translate(offset_x, offset_y)
            painter.scale(scale, scale)

            def _scaled_width(raw_width: int) -> float:
                # Keep hairline strokes clearly visible inside a compact thumbnail.
                return max(1.2 / scale, float(raw_width))

            for stroke in preset.strokes:
                if isinstance(stroke, CarvedStroke):
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.fillPath(stroke.fill_path, _carved_color(stroke.style_kind))
                elif isinstance(stroke, FreehandStroke):
                    pen: QPen = QPen(
                        _COLOR_FREEHAND,
                        _scaled_width(stroke.line_width),
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin,
                    )
                    painter.setPen(pen)
                    painter.drawPath(stroke.painter_path)
                elif isinstance(stroke, StraightLineStroke):
                    pen = QPen(
                        _COLOR_STRAIGHT,
                        _scaled_width(stroke.line_width),
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap,
                    )
                    painter.setPen(pen)
                    painter.drawLine(
                        QPointF(stroke.start_point), QPointF(stroke.end_point)
                    )
                elif isinstance(stroke, AxisAlignedRulerStroke):
                    pen = QPen(
                        _COLOR_RULER,
                        _scaled_width(stroke.line_width),
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.SquareCap,
                    )
                    painter.setPen(pen)
                    painter.drawLine(
                        QPointF(stroke.start_point), QPointF(stroke.end_point)
                    )
                elif isinstance(stroke, CrosshairSegmentStroke):
                    pen = QPen(
                        _COLOR_CROSSHAIR,
                        _scaled_width(stroke.line_width),
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.FlatCap,
                    )
                    painter.setPen(pen)
                    painter.drawLine(
                        QPointF(stroke.start_point), QPointF(stroke.end_point)
                    )
                elif isinstance(stroke, FullscreenCrosshairStroke):
                    bounds: QRectF = (
                        QRectF(stroke.screen_bounds)
                        if stroke.screen_bounds is not None
                        else QRectF(0.0, 0.0, canvas_w, canvas_h)
                    )
                    painter.save()
                    try:
                        painter.setClipRect(bounds, Qt.ClipOperation.IntersectClip)
                        pen = QPen(
                            _COLOR_CROSSHAIR,
                            _scaled_width(stroke.line_width),
                            Qt.PenStyle.DashLine,
                        )
                        painter.setPen(pen)
                        cx: float = float(stroke.center_point.x())
                        cy: float = float(stroke.center_point.y())
                        painter.drawLine(
                            QPointF(bounds.left(), cy),
                            QPointF(bounds.left() + bounds.width(), cy),
                        )
                        painter.drawLine(
                            QPointF(cx, bounds.top()),
                            QPointF(cx, bounds.top() + bounds.height()),
                        )
                    finally:
                        painter.restore()
        finally:
            painter.restore()
    finally:
        painter.end()

    return pixmap


__all__: list[str] = [
    "THUMBNAIL_DEFAULT_SIZE",
    "render_preset_thumbnail",
]
