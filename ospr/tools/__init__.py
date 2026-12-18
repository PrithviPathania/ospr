"""Drawing tool abstractions and concrete implementations for OSPR."""

from __future__ import annotations

from ospr.tools.drawing_tool import DrawingTool, ToolType
from ospr.tools.eraser_tool import EraserTool
from ospr.tools.fullscreen_crosshair_tool import (
    BASE_CROSSHAIR_LINE_WIDTH,
    CROSSHAIR_ZOOM_LEVELS,
    DEFAULT_CROSSHAIR_OPACITY,
    FullscreenCrosshairTool,
    opacity_percent_to_alpha,
)
from ospr.tools.ruler_tool import RulerMeasurement, RulerTool

__all__: list[str] = [
    "BASE_CROSSHAIR_LINE_WIDTH",
    "CROSSHAIR_ZOOM_LEVELS",
    "DEFAULT_CROSSHAIR_OPACITY",
    "DrawingTool",
    "EraserTool",
    "FullscreenCrosshairTool",
    "RulerMeasurement",
    "RulerTool",
    "ToolType",
    "opacity_percent_to_alpha",
]
