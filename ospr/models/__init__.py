"""Stroke data models for OSPR."""

from __future__ import annotations

from ospr.models.axis_aligned_ruler_stroke import AxisAlignedRulerStroke
from ospr.models.carved_stroke import CarvedStroke, StrokeStyleKind
from ospr.models.crosshair_segment_stroke import CrosshairSegmentStroke
from ospr.models.freehand_stroke import FreehandStroke
from ospr.models.fullscreen_crosshair_stroke import FullscreenCrosshairStroke
from ospr.models.straight_line_stroke import StraightLineStroke
from ospr.models.stroke import (
    DEFAULT_STROKE_LINE_WIDTH,
    MAX_STROKE_LINE_WIDTH,
    MIN_STROKE_LINE_WIDTH,
    STROKE_WIDTH_WHEEL_STEP,
    Stroke,
    extra_stroke_half_width,
)

__all__: list[str] = [
    "AxisAlignedRulerStroke",
    "CarvedStroke",
    "CrosshairSegmentStroke",
    "DEFAULT_STROKE_LINE_WIDTH",
    "FreehandStroke",
    "FullscreenCrosshairStroke",
    "MAX_STROKE_LINE_WIDTH",
    "MIN_STROKE_LINE_WIDTH",
    "STROKE_WIDTH_WHEEL_STEP",
    "StraightLineStroke",
    "Stroke",
    "StrokeStyleKind",
    "extra_stroke_half_width",
]
