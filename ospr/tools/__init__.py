"""Drawing tool abstractions and concrete implementations for OSPR."""

from __future__ import annotations

from ospr.tools.crosshair_magnifier import (
    ZOOM_LEVELS,
    CrosshairMagnifier,
    LoupeThemeColors,
    MagnifierLayout,
    MagnifierPatchGeometry,
)
from ospr.tools.drawing_tool import DrawingTool, ToolType
from ospr.tools.eraser_tool import EraserTool
from ospr.tools.fullscreen_crosshair_tool import FullscreenCrosshairTool
from ospr.tools.ruler_tool import RulerMeasurement, RulerTool

__all__: list[str] = [
    "ZOOM_LEVELS",
    "CrosshairMagnifier",
    "DrawingTool",
    "EraserTool",
    "FullscreenCrosshairTool",
    "LoupeThemeColors",
    "MagnifierLayout",
    "MagnifierPatchGeometry",
    "RulerMeasurement",
    "RulerTool",
    "ToolType",
]
