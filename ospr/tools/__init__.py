"""Drawing tool abstractions and concrete implementations for OSPR."""

from __future__ import annotations

from ospr.tools.drawing_tool import DrawingTool, ToolType
from ospr.tools.eraser_tool import DEFAULT_ERASER_RADIUS, EraserTool
from ospr.tools.fullscreen_crosshair_tool import (
    BASE_CROSSHAIR_LINE_WIDTH,
    CROSSHAIR_ZOOM_LEVELS,
    DEFAULT_CROSSHAIR_OPACITY,
    FullscreenCrosshairTool,
    opacity_percent_to_alpha,
)
from ospr.tools.ruler_tool import RulerMeasurement, RulerTool
from ospr.tools.section_eraser_tool import (
    DEFAULT_SECTION_ERASER_RADIUS,
    MAX_SECTION_ERASER_RADIUS,
    MIN_SECTION_ERASER_RADIUS,
    SECTION_ERASER_WHEEL_STEP,
    SectionEraserTool,
)
from ospr.tools.stroke_size_control import StrokeSizeController

__all__: list[str] = [
    "BASE_CROSSHAIR_LINE_WIDTH",
    "CROSSHAIR_ZOOM_LEVELS",
    "DEFAULT_CROSSHAIR_OPACITY",
    "DEFAULT_ERASER_RADIUS",
    "DEFAULT_SECTION_ERASER_RADIUS",
    "DrawingTool",
    "EraserTool",
    "FullscreenCrosshairTool",
    "MAX_SECTION_ERASER_RADIUS",
    "MIN_SECTION_ERASER_RADIUS",
    "RulerMeasurement",
    "RulerTool",
    "SECTION_ERASER_WHEEL_STEP",
    "SectionEraserTool",
    "StrokeSizeController",
    "ToolType",
    "opacity_percent_to_alpha",
]
