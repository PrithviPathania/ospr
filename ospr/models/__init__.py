"""Stroke data models for OSPR."""

from __future__ import annotations

from ospr.models.axis_aligned_ruler_stroke import AxisAlignedRulerStroke
from ospr.models.crosshair_segment_stroke import CrosshairSegmentStroke
from ospr.models.freehand_stroke import FreehandStroke
from ospr.models.fullscreen_crosshair_stroke import FullscreenCrosshairStroke
from ospr.models.straight_line_stroke import StraightLineStroke
from ospr.models.stroke import Stroke

__all__: list[str] = [
    "AxisAlignedRulerStroke",
    "CrosshairSegmentStroke",
    "FreehandStroke",
    "FullscreenCrosshairStroke",
    "StraightLineStroke",
    "Stroke",
]
