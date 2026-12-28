"""Versioned JSON schema models and strict codec for OSPR presets (ADR 1)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QPainterPath

from ospr.models.axis_aligned_ruler_stroke import AxisAlignedRulerStroke
from ospr.models.carved_stroke import CarvedStroke, StrokeStyleKind
from ospr.models.crosshair_segment_stroke import CrosshairSegmentStroke
from ospr.models.freehand_stroke import FreehandStroke
from ospr.models.fullscreen_crosshair_stroke import (
    DEFAULT_CROSSHAIR_LINE_WIDTH,
    FullscreenCrosshairStroke,
)
from ospr.models.straight_line_stroke import StraightLineStroke
from ospr.models.stroke import (
    DEFAULT_STROKE_LINE_WIDTH,
    MAX_STROKE_LINE_WIDTH,
    MIN_STROKE_LINE_WIDTH,
    Stroke,
)
from ospr.tools.eraser_tool import DEFAULT_ERASER_RADIUS
from ospr.tools.fullscreen_crosshair_tool import DEFAULT_CROSSHAIR_OPACITY
from ospr.tools.section_eraser_tool import (
    DEFAULT_SECTION_ERASER_RADIUS,
    MAX_SECTION_ERASER_RADIUS,
    MIN_SECTION_ERASER_RADIUS,
)

PRESET_SCHEMA_VERSION: int = 1
PRESET_FILE_EXTENSION: str = ".ospr.json"
PRESET_SLOT_COUNT: int = 10
MAX_PRESET_FILE_BYTES: int = 5 * 1024 * 1024  # 5 MiB strict UTF-8 JSON cap
MAX_PRESET_STROKES: int = 10_000
MAX_PRESET_POINTS: int = 100_000
MAX_PRESET_NAME_LENGTH: int = 64
MAX_ERASER_RADIUS: float = 500.0


class PresetValidationError(ValueError):
    """Raised when a preset file or payload violates schema or safety limits."""


def utc_now_iso() -> str:
    """Return the current UTC timestamp formatted as ISO-8601 (``YYYY-MM-DDTHH:MM:SSZ``)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def validate_slot_index(slot: int) -> int:
    """Validate that a preset slot index is an exact integer in ``1..10``."""
    if isinstance(slot, bool) or not isinstance(slot, int):
        raise PresetValidationError("Preset slot index must be an integer (1–10).")
    if not (1 <= slot <= PRESET_SLOT_COUNT):
        raise PresetValidationError(
            f"Preset slot index must be between 1 and {PRESET_SLOT_COUNT}."
        )
    return slot


def normalize_preset_name(name: str, *, allow_empty: bool = False) -> str:
    """Trim, sanitize control characters, and enforce ``<= 64`` char preset names."""
    if not isinstance(name, str):
        raise PresetValidationError("Preset name must be a string.")
    cleaned: str = " ".join(name.replace("\r", " ").replace("\n", " ").split())
    if not cleaned:
        if allow_empty:
            return "Untitled Preset"
        raise PresetValidationError("Preset name cannot be empty.")
    if len(cleaned) > MAX_PRESET_NAME_LENGTH:
        raise PresetValidationError(
            f"Preset name must be at most {MAX_PRESET_NAME_LENGTH} characters."
        )
    return cleaned


def _require_mapping(value: object, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise PresetValidationError(f"{label} must be a JSON object.")
    return value


def _require_int(
    value: object,
    label: str,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise PresetValidationError(f"{label} must be an integer.")
    if min_value is not None and value < min_value:
        raise PresetValidationError(f"{label} must be >= {min_value}.")
    if max_value is not None and value > max_value:
        raise PresetValidationError(f"{label} must be <= {max_value}.")
    return value


def _require_finite_number(
    value: object,
    label: str,
    *,
    min_value: float | None = None,
    max_value: float | None = None,
    strictly_positive: bool = False,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PresetValidationError(f"{label} must be a finite number.")
    numeric: float = float(value)
    if not math.isfinite(numeric):
        raise PresetValidationError(f"{label} must be finite.")
    if strictly_positive and numeric <= 0.0:
        raise PresetValidationError(f"{label} must be > 0.")
    if min_value is not None and numeric < min_value:
        raise PresetValidationError(f"{label} must be >= {min_value}.")
    if max_value is not None and numeric > max_value:
        raise PresetValidationError(f"{label} must be <= {max_value}.")
    return numeric


def _require_bool(value: object, label: str) -> bool:
    if not isinstance(value, bool):
        raise PresetValidationError(f"{label} must be a boolean.")
    return value


def _require_iso_timestamp(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PresetValidationError(f"{label} must be an ISO-8601 UTC string.")
    raw: str = value.strip()
    try:
        parsed: datetime = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise PresetValidationError(
            f"{label} is not a valid ISO-8601 timestamp."
        ) from exc
    if parsed.tzinfo is None:
        raise PresetValidationError(f"{label} must include timezone information.")
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _require_point(value: object, label: str) -> QPoint:
    if not isinstance(value, list) or len(value) != 2:
        raise PresetValidationError(f"{label} must be a [x, y] integer pair.")
    x: int = _require_int(value[0], f"{label}[0]")
    y: int = _require_int(value[1], f"{label}[1]")
    return QPoint(x, y)


def _require_screen_bounds(value: object, label: str) -> QRect | None:
    if value is None:
        return None
    if not isinstance(value, list) or len(value) != 4:
        raise PresetValidationError(
            f"{label} must be null or a [x, y, width, height] integer array."
        )
    x: int = _require_int(value[0], f"{label}[0]")
    y: int = _require_int(value[1], f"{label}[1]")
    w: int = _require_int(value[2], f"{label}[2]", min_value=1)
    h: int = _require_int(value[3], f"{label}[3]", min_value=1)
    return QRect(x, y, w, h)


def _serialize_screen_bounds(bounds: QRect | None) -> list[int] | None:
    if bounds is None:
        return None
    return [bounds.x(), bounds.y(), bounds.width(), bounds.height()]


def _serialize_painter_path_elements(path: QPainterPath) -> list[list[str | float]]:
    """Encode a ``QPainterPath`` losslessly as compact ``[op, x, y]`` tuples."""
    elements: list[list[str | float]] = []
    op_map: dict[QPainterPath.ElementType, str] = {
        QPainterPath.ElementType.MoveToElement: "M",
        QPainterPath.ElementType.LineToElement: "L",
        QPainterPath.ElementType.CurveToElement: "C",
        QPainterPath.ElementType.CurveToDataElement: "D",
    }
    count: int = path.elementCount()
    for index in range(count):
        elem = path.elementAt(index)
        op_code: str | None = op_map.get(elem.type)
        if op_code is None:
            raise PresetValidationError(f"Unsupported path element type: {elem.type}.")
        if not (math.isfinite(elem.x) and math.isfinite(elem.y)):
            raise PresetValidationError("CarvedStroke path contains non-finite coords.")
        elements.append([op_code, float(elem.x), float(elem.y)])
    return elements


def _deserialize_painter_path_elements(
    raw_elements: object,
    label: str,
) -> tuple[QPainterPath, int]:
    """Validate and reconstruct a ``QPainterPath`` from compact ``[op, x, y]`` items."""
    if not isinstance(raw_elements, list) or not raw_elements:
        raise PresetValidationError(f"{label} must be a non-empty array of elements.")

    parsed: list[tuple[str, float, float]] = []
    for idx, entry in enumerate(raw_elements):
        if not isinstance(entry, list) or len(entry) != 3:
            raise PresetValidationError(
                f"{label}[{idx}] must be an [op, x, y] element."
            )
        op = entry[0]
        if op not in ("M", "L", "C", "D"):
            raise PresetValidationError(f"{label}[{idx}] has invalid op {op!r}.")
        x: float = _require_finite_number(entry[1], f"{label}[{idx}].x")
        y: float = _require_finite_number(entry[2], f"{label}[{idx}].y")
        parsed.append((op, x, y))

    path: QPainterPath = QPainterPath()
    path.setFillRule(Qt.FillRule.OddEvenFill)
    cursor: int = 0
    total: int = len(parsed)
    has_subpath: bool = False
    while cursor < total:
        op, x, y = parsed[cursor]
        if op == "M":
            path.moveTo(x, y)
            has_subpath = True
            cursor += 1
        elif op == "L":
            if not has_subpath:
                raise PresetValidationError(f"{label} lineTo before moveTo.")
            path.lineTo(x, y)
            cursor += 1
        elif op == "C":
            if not has_subpath:
                raise PresetValidationError(f"{label} curveTo before moveTo.")
            if cursor + 2 >= total:
                raise PresetValidationError(f"{label} truncated curveTo sequence.")
            op1, x1, y1 = parsed[cursor + 1]
            op2, x2, y2 = parsed[cursor + 2]
            if op1 != "D" or op2 != "D":
                raise PresetValidationError(
                    f"{label} curveTo must be followed by two 'D' control points."
                )
            path.cubicTo(x, y, x1, y1, x2, y2)
            cursor += 3
        else:
            raise PresetValidationError(f"{label} unexpected 'D' element.")

    return path, total


def serialize_stroke(stroke: Stroke) -> dict[str, Any]:
    """Serialize any supported immutable OSPR stroke into a JSON dictionary."""
    if isinstance(stroke, FreehandStroke):
        return {
            "type": "freehand",
            "points": [[pt.x(), pt.y()] for pt in stroke.points],
            "line_width": int(stroke.line_width),
        }
    if isinstance(stroke, StraightLineStroke):
        return {
            "type": "straight_line",
            "start": [stroke.start_point.x(), stroke.start_point.y()],
            "end": [stroke.end_point.x(), stroke.end_point.y()],
            "line_width": int(stroke.line_width),
        }
    if isinstance(stroke, AxisAlignedRulerStroke):
        return {
            "type": "axis_aligned_ruler",
            "start": [stroke.start_point.x(), stroke.start_point.y()],
            "end": [stroke.end_point.x(), stroke.end_point.y()],
            "is_vertical": bool(stroke.is_vertical),
            "line_width": int(stroke.line_width),
        }
    if isinstance(stroke, FullscreenCrosshairStroke):
        return {
            "type": "fullscreen_crosshair",
            "center": [stroke.center_point.x(), stroke.center_point.y()],
            "line_width": int(stroke.line_width),
            "screen_bounds": _serialize_screen_bounds(stroke.screen_bounds),
        }
    if isinstance(stroke, CrosshairSegmentStroke):
        return {
            "type": "crosshair_segment",
            "start": [stroke.start_point.x(), stroke.start_point.y()],
            "end": [stroke.end_point.x(), stroke.end_point.y()],
            "line_width": int(stroke.line_width),
            "screen_bounds": _serialize_screen_bounds(stroke.screen_bounds),
        }
    if isinstance(stroke, CarvedStroke):
        if stroke.fill_path.isEmpty():
            raise PresetValidationError("CarvedStroke fill_path cannot be empty.")
        return {
            "type": "carved",
            "style_kind": stroke.style_kind.value,
            "line_width": int(stroke.line_width),
            "screen_bounds": _serialize_screen_bounds(stroke.screen_bounds),
            "elements": _serialize_painter_path_elements(stroke.fill_path),
        }
    raise PresetValidationError(f"Unsupported stroke model: {type(stroke).__name__}.")


def deserialize_stroke(raw: object, index: int) -> tuple[Stroke, int]:
    """Validate and deserialize a single stroke object, returning ``(stroke, point_count)``."""
    label: str = f"strokes[{index}]"
    data: Mapping[str, Any] = _require_mapping(raw, label)
    stroke_type: object = data.get("type")

    if stroke_type == "freehand":
        raw_points: object = data.get("points")
        if not isinstance(raw_points, list) or not raw_points:
            raise PresetValidationError(
                f"{label}.points must be a non-empty array of [x, y] pairs."
            )
        if len(raw_points) > MAX_PRESET_POINTS:
            raise PresetValidationError(
                f"{label}.points exceeds max {MAX_PRESET_POINTS} points."
            )
        points: tuple[QPoint, ...] = tuple(
            _require_point(pt, f"{label}.points[{pt_idx}]")
            for pt_idx, pt in enumerate(raw_points)
        )
        line_width: int = (
            _require_int(
                data["line_width"],
                f"{label}.line_width",
                min_value=1,
            )
            if "line_width" in data
            else DEFAULT_STROKE_LINE_WIDTH
        )
        return FreehandStroke(points=points, line_width=line_width), len(points)

    if stroke_type == "straight_line":
        start: QPoint = _require_point(data.get("start"), f"{label}.start")
        end: QPoint = _require_point(data.get("end"), f"{label}.end")
        line_width = (
            _require_int(data["line_width"], f"{label}.line_width", min_value=1)
            if "line_width" in data
            else DEFAULT_STROKE_LINE_WIDTH
        )
        return (
            StraightLineStroke(start_point=start, end_point=end, line_width=line_width),
            2,
        )

    if stroke_type == "axis_aligned_ruler":
        start = _require_point(data.get("start"), f"{label}.start")
        end = _require_point(data.get("end"), f"{label}.end")
        is_vertical: bool = _require_bool(
            data.get("is_vertical"), f"{label}.is_vertical"
        )
        line_width = (
            _require_int(data["line_width"], f"{label}.line_width", min_value=1)
            if "line_width" in data
            else DEFAULT_STROKE_LINE_WIDTH
        )
        return (
            AxisAlignedRulerStroke(
                start_point=start,
                end_point=end,
                is_vertical=is_vertical,
                line_width=line_width,
            ),
            2,
        )

    if stroke_type == "fullscreen_crosshair":
        center: QPoint = _require_point(data.get("center"), f"{label}.center")
        line_width = (
            _require_int(data["line_width"], f"{label}.line_width", min_value=1)
            if "line_width" in data
            else DEFAULT_CROSSHAIR_LINE_WIDTH
        )
        screen_bounds: QRect | None = (
            _require_screen_bounds(data["screen_bounds"], f"{label}.screen_bounds")
            if "screen_bounds" in data
            else None
        )
        return (
            FullscreenCrosshairStroke(
                center_point=center,
                line_width=line_width,
                screen_bounds=screen_bounds,
            ),
            1,
        )

    if stroke_type == "crosshair_segment":
        start = _require_point(data.get("start"), f"{label}.start")
        end = _require_point(data.get("end"), f"{label}.end")
        line_width = (
            _require_int(data["line_width"], f"{label}.line_width", min_value=1)
            if "line_width" in data
            else DEFAULT_CROSSHAIR_LINE_WIDTH
        )
        screen_bounds = (
            _require_screen_bounds(data["screen_bounds"], f"{label}.screen_bounds")
            if "screen_bounds" in data
            else None
        )
        return (
            CrosshairSegmentStroke(
                start_point=start,
                end_point=end,
                line_width=line_width,
                screen_bounds=screen_bounds,
            ),
            2,
        )

    if stroke_type == "carved":
        raw_style: object = data.get("style_kind")
        if not isinstance(raw_style, str):
            raise PresetValidationError(f"{label}.style_kind must be a string.")
        try:
            style_kind: StrokeStyleKind = StrokeStyleKind(raw_style)
        except ValueError as exc:
            raise PresetValidationError(
                f"{label}.style_kind is invalid: {raw_style!r}."
            ) from exc
        line_width = (
            _require_int(data["line_width"], f"{label}.line_width", min_value=1)
            if "line_width" in data
            else DEFAULT_STROKE_LINE_WIDTH
        )
        screen_bounds = (
            _require_screen_bounds(data["screen_bounds"], f"{label}.screen_bounds")
            if "screen_bounds" in data
            else None
        )
        raw_elements: object = data.get("elements")
        if isinstance(raw_elements, list) and len(raw_elements) > MAX_PRESET_POINTS:
            raise PresetValidationError(
                f"{label}.elements exceeds max {MAX_PRESET_POINTS} points."
            )
        fill_path, element_count = _deserialize_painter_path_elements(
            raw_elements, f"{label}.elements"
        )
        if fill_path.isEmpty():
            raise PresetValidationError(
                f"{label}.elements produces an empty CarvedStroke path."
            )
        return (
            CarvedStroke(
                fill_path=fill_path,
                style_kind=style_kind,
                line_width=line_width,
                screen_bounds=screen_bounds,
            ),
            element_count,
        )

    raise PresetValidationError(f"{label}.type is unsupported: {stroke_type!r}.")


@dataclass(frozen=True, slots=True)
class CanvasReference:
    """Display geometry captured when a preset was saved (ADR 1)."""

    width: int
    height: int
    virtual_origin_x: int = 0
    virtual_origin_y: int = 0
    primary_device_pixel_ratio: float = 1.0

    def __post_init__(self) -> None:
        _require_int(self.width, "canvas_reference.width", min_value=1)
        _require_int(self.height, "canvas_reference.height", min_value=1)
        _require_int(self.virtual_origin_x, "canvas_reference.virtual_origin_x")
        _require_int(self.virtual_origin_y, "canvas_reference.virtual_origin_y")
        dpr: float = _require_finite_number(
            self.primary_device_pixel_ratio,
            "canvas_reference.primary_device_pixel_ratio",
            strictly_positive=True,
        )
        object.__setattr__(self, "primary_device_pixel_ratio", dpr)

    def to_dict(self) -> dict[str, Any]:
        return {
            "width": self.width,
            "height": self.height,
            "virtual_origin_x": self.virtual_origin_x,
            "virtual_origin_y": self.virtual_origin_y,
            "primary_device_pixel_ratio": self.primary_device_pixel_ratio,
        }

    @classmethod
    def from_dict(cls, raw: object) -> CanvasReference:
        data: Mapping[str, Any] = _require_mapping(raw, "canvas_reference")
        return cls(
            width=_require_int(
                data.get("width"), "canvas_reference.width", min_value=1
            ),
            height=_require_int(
                data.get("height"), "canvas_reference.height", min_value=1
            ),
            virtual_origin_x=_require_int(
                data.get("virtual_origin_x"), "canvas_reference.virtual_origin_x"
            ),
            virtual_origin_y=_require_int(
                data.get("virtual_origin_y"), "canvas_reference.virtual_origin_y"
            ),
            primary_device_pixel_ratio=_require_finite_number(
                data.get("primary_device_pixel_ratio"),
                "canvas_reference.primary_device_pixel_ratio",
                strictly_positive=True,
            ),
        )


@dataclass(frozen=True, slots=True)
class ToolConfig:
    """Extensible tool configuration stored alongside preset strokes (ADR 1)."""

    eraser_radius: float = DEFAULT_ERASER_RADIUS
    crosshair_opacity: int = DEFAULT_CROSSHAIR_OPACITY
    section_eraser_radius: float = DEFAULT_SECTION_ERASER_RADIUS
    pen_line_width: int = DEFAULT_STROKE_LINE_WIDTH
    ruler_line_width: int = DEFAULT_STROKE_LINE_WIDTH

    def __post_init__(self) -> None:
        eraser: float = _require_finite_number(
            self.eraser_radius,
            "tool_config.eraser_radius",
            strictly_positive=True,
            max_value=MAX_ERASER_RADIUS,
        )
        opacity: int = _require_int(
            self.crosshair_opacity,
            "tool_config.crosshair_opacity",
            min_value=0,
            max_value=100,
        )
        section_radius: float = _require_finite_number(
            self.section_eraser_radius,
            "tool_config.section_eraser_radius",
            min_value=MIN_SECTION_ERASER_RADIUS,
            max_value=MAX_SECTION_ERASER_RADIUS,
        )
        pen_width: int = _require_int(
            self.pen_line_width,
            "tool_config.pen_line_width",
            min_value=MIN_STROKE_LINE_WIDTH,
            max_value=MAX_STROKE_LINE_WIDTH,
        )
        ruler_width: int = _require_int(
            self.ruler_line_width,
            "tool_config.ruler_line_width",
            min_value=MIN_STROKE_LINE_WIDTH,
            max_value=MAX_STROKE_LINE_WIDTH,
        )
        object.__setattr__(self, "eraser_radius", eraser)
        object.__setattr__(self, "crosshair_opacity", opacity)
        object.__setattr__(self, "section_eraser_radius", section_radius)
        object.__setattr__(self, "pen_line_width", pen_width)
        object.__setattr__(self, "ruler_line_width", ruler_width)

    def to_dict(self) -> dict[str, Any]:
        return {
            "eraser_radius": self.eraser_radius,
            "crosshair_opacity": self.crosshair_opacity,
            "section_eraser_radius": self.section_eraser_radius,
            "pen_line_width": self.pen_line_width,
            "ruler_line_width": self.ruler_line_width,
        }

    @classmethod
    def from_dict(cls, raw: object) -> ToolConfig:
        """Parse ``tool_config``, defaulting missing fields and ignoring unknown keys."""
        if raw is None:
            return cls()
        data: Mapping[str, Any] = _require_mapping(raw, "tool_config")
        return cls(
            eraser_radius=(
                _require_finite_number(
                    data["eraser_radius"],
                    "tool_config.eraser_radius",
                    strictly_positive=True,
                    max_value=MAX_ERASER_RADIUS,
                )
                if "eraser_radius" in data
                else DEFAULT_ERASER_RADIUS
            ),
            crosshair_opacity=(
                _require_int(
                    data["crosshair_opacity"],
                    "tool_config.crosshair_opacity",
                    min_value=0,
                    max_value=100,
                )
                if "crosshair_opacity" in data
                else DEFAULT_CROSSHAIR_OPACITY
            ),
            section_eraser_radius=(
                _require_finite_number(
                    data["section_eraser_radius"],
                    "tool_config.section_eraser_radius",
                    min_value=MIN_SECTION_ERASER_RADIUS,
                    max_value=MAX_SECTION_ERASER_RADIUS,
                )
                if "section_eraser_radius" in data
                else DEFAULT_SECTION_ERASER_RADIUS
            ),
            pen_line_width=(
                _require_int(
                    data["pen_line_width"],
                    "tool_config.pen_line_width",
                    min_value=MIN_STROKE_LINE_WIDTH,
                    max_value=MAX_STROKE_LINE_WIDTH,
                )
                if "pen_line_width" in data
                else DEFAULT_STROKE_LINE_WIDTH
            ),
            ruler_line_width=(
                _require_int(
                    data["ruler_line_width"],
                    "tool_config.ruler_line_width",
                    min_value=MIN_STROKE_LINE_WIDTH,
                    max_value=MAX_STROKE_LINE_WIDTH,
                )
                if "ruler_line_width" in data
                else DEFAULT_STROKE_LINE_WIDTH
            ),
        )


@dataclass(frozen=True, slots=True)
class Preset:
    """Immutable validated canvas preset stored as UTF-8 ``.ospr.json`` (ADR 1)."""

    name: str
    canvas_reference: CanvasReference
    strokes: tuple[Stroke, ...] = field(default_factory=tuple)
    tool_config: ToolConfig = field(default_factory=ToolConfig)
    schema_version: int = PRESET_SCHEMA_VERSION
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    def __post_init__(self) -> None:
        version: int = _require_int(self.schema_version, "schema_version", min_value=1)
        if version != PRESET_SCHEMA_VERSION:
            raise PresetValidationError(
                f"Unsupported preset schema_version: {version} "
                f"(expected {PRESET_SCHEMA_VERSION})."
            )
        normalized_name: str = normalize_preset_name(self.name)
        created: str = _require_iso_timestamp(self.created_at, "created_at")
        updated: str = _require_iso_timestamp(self.updated_at, "updated_at")
        if not isinstance(self.canvas_reference, CanvasReference):
            raise PresetValidationError("canvas_reference must be a CanvasReference.")
        if not isinstance(self.tool_config, ToolConfig):
            raise PresetValidationError("tool_config must be a ToolConfig.")
        strokes_tuple: tuple[Stroke, ...] = tuple(self.strokes)
        if len(strokes_tuple) > MAX_PRESET_STROKES:
            raise PresetValidationError(
                f"Preset exceeds maximum of {MAX_PRESET_STROKES} strokes."
            )

        object.__setattr__(self, "schema_version", version)
        object.__setattr__(self, "name", normalized_name)
        object.__setattr__(self, "created_at", created)
        object.__setattr__(self, "updated_at", updated)
        object.__setattr__(self, "strokes", strokes_tuple)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the preset into a deterministic JSON-compatible dictionary."""
        return {
            "schema_version": self.schema_version,
            "name": self.name,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "canvas_reference": self.canvas_reference.to_dict(),
            "strokes": [serialize_stroke(stroke) for stroke in self.strokes],
            "tool_config": self.tool_config.to_dict(),
        }

    @classmethod
    def from_dict(cls, raw: object) -> Preset:
        """Strictly validate and deserialize a parsed JSON document into ``Preset``."""
        data: Mapping[str, Any] = _require_mapping(raw, "preset")
        schema_version: int = _require_int(
            data.get("schema_version"), "schema_version", min_value=1
        )
        if schema_version != PRESET_SCHEMA_VERSION:
            raise PresetValidationError(
                f"Unsupported preset schema_version: {schema_version} "
                f"(expected {PRESET_SCHEMA_VERSION})."
            )

        name: str = normalize_preset_name(data.get("name"))  # type: ignore[arg-type]
        created_at: str = _require_iso_timestamp(data.get("created_at"), "created_at")
        updated_at: str = _require_iso_timestamp(data.get("updated_at"), "updated_at")
        canvas_reference: CanvasReference = CanvasReference.from_dict(
            data.get("canvas_reference")
        )

        raw_strokes: object = data.get("strokes")
        if not isinstance(raw_strokes, list):
            raise PresetValidationError("strokes must be a JSON array.")
        if len(raw_strokes) > MAX_PRESET_STROKES:
            raise PresetValidationError(
                f"Preset exceeds maximum of {MAX_PRESET_STROKES} strokes."
            )

        strokes: list[Stroke] = []
        total_points: int = 0
        for idx, raw_stroke in enumerate(raw_strokes):
            stroke, pt_count = deserialize_stroke(raw_stroke, idx)
            total_points += pt_count
            if total_points > MAX_PRESET_POINTS:
                raise PresetValidationError(
                    f"Preset exceeds maximum of {MAX_PRESET_POINTS} total points."
                )
            strokes.append(stroke)

        tool_config: ToolConfig = ToolConfig.from_dict(data.get("tool_config"))
        return cls(
            schema_version=schema_version,
            name=name,
            created_at=created_at,
            updated_at=updated_at,
            canvas_reference=canvas_reference,
            strokes=tuple(strokes),
            tool_config=tool_config,
        )


@dataclass(frozen=True, slots=True)
class PresetSlotSummary:
    """Lightweight immutable metadata summary for displaying a slot card (1–10)."""

    slot: int
    name: str
    is_occupied: bool
    stroke_count: int
    updated_at: str | None


__all__: list[str] = [
    "MAX_ERASER_RADIUS",
    "MAX_PRESET_FILE_BYTES",
    "MAX_PRESET_NAME_LENGTH",
    "MAX_PRESET_POINTS",
    "MAX_PRESET_STROKES",
    "PRESET_FILE_EXTENSION",
    "PRESET_SCHEMA_VERSION",
    "PRESET_SLOT_COUNT",
    "CanvasReference",
    "Preset",
    "PresetSlotSummary",
    "PresetValidationError",
    "ToolConfig",
    "deserialize_stroke",
    "normalize_preset_name",
    "serialize_stroke",
    "utc_now_iso",
    "validate_slot_index",
]
