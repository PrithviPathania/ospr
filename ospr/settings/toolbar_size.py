"""Toolbar size presets, custom scale math, and viewport clamping helpers (ADR 8)."""

from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPoint, QRect, QSize

from ospr.settings.models import (
    DEFAULT_TOOLBAR_SCALE_PERCENT,
    MAX_TOOLBAR_SCALE_PERCENT,
    MIN_TOOLBAR_SCALE_PERCENT,
    ToolbarSize,
)

# Minimum safe dimensions so every button (including Settings) and the drag handle
# remain reliably clickable and readable even at the 50% floor (WCAG 2.2 SC 2.5.8).
MIN_BUTTON_SIZE: int = 24
MIN_BUTTON_ICON_SIZE: int = 14
MIN_BUTTON_FONT_SIZE: int = 10
MIN_BUTTON_BORDER_RADIUS: int = 4
MIN_HANDLE_HEIGHT: int = 12
MIN_HANDLE_ICON_SIZE: int = 8
MIN_HANDLE_FONT_SIZE: int = 8
MIN_HANDLE_BORDER_RADIUS: int = 3
MIN_TOOLBAR_MARGIN: int = 4
MIN_TOOLBAR_SPACING: int = 2
MIN_SEPARATOR_HEIGHT: int = 1
MAX_SEPARATOR_HEIGHT: int = 4

TOOLBAR_SIZE_ORDER: tuple[ToolbarSize, ...] = (
    ToolbarSize.SMALL,
    ToolbarSize.MEDIUM,
    ToolbarSize.LARGE,
    ToolbarSize.EXTRA_LARGE,
)

TOOLBAR_SIZE_ALL_OPTIONS: tuple[ToolbarSize, ...] = (
    *TOOLBAR_SIZE_ORDER,
    ToolbarSize.CUSTOM,
)

TOOLBAR_SIZE_TO_PERCENT: dict[ToolbarSize, int] = {
    ToolbarSize.SMALL: 75,
    ToolbarSize.MEDIUM: 100,
    ToolbarSize.LARGE: 125,
    ToolbarSize.EXTRA_LARGE: 150,
}

TOOLBAR_SIZE_LABELS: dict[ToolbarSize, str] = {
    ToolbarSize.SMALL: "Small (0.75×)",
    ToolbarSize.MEDIUM: "Medium (1.0×)",
    ToolbarSize.LARGE: "Large (1.25×)",
    ToolbarSize.EXTRA_LARGE: "Extra Large (1.5×)",
    ToolbarSize.CUSTOM: "Custom",
}

TOOLBAR_SIZE_SHORT_LABELS: dict[ToolbarSize, str] = {
    ToolbarSize.SMALL: "Small",
    ToolbarSize.MEDIUM: "Medium",
    ToolbarSize.LARGE: "Large",
    ToolbarSize.EXTRA_LARGE: "Extra Large",
    ToolbarSize.CUSTOM: "Custom",
}


@dataclass(frozen=True, slots=True)
class ToolbarMetrics:
    """Exact integer logical-pixel layout metrics for ``FloatingToolbarWindow``."""

    scale: float
    button_size: int
    button_font_size: int
    button_icon_size: int
    button_border_radius: int
    handle_height: int
    handle_font_size: int
    handle_icon_size: int
    handle_border_radius: int
    margin: int
    spacing: int
    separator_height: int


TOOLBAR_METRICS: dict[ToolbarSize, ToolbarMetrics] = {
    ToolbarSize.SMALL: ToolbarMetrics(
        scale=0.75,
        button_size=34,
        button_font_size=14,
        button_icon_size=20,
        button_border_radius=6,
        handle_height=14,
        handle_font_size=9,
        handle_icon_size=12,
        handle_border_radius=4,
        margin=6,
        spacing=4,
        separator_height=1,
    ),
    ToolbarSize.MEDIUM: ToolbarMetrics(
        scale=1.00,
        button_size=46,
        button_font_size=18,
        button_icon_size=28,
        button_border_radius=8,
        handle_height=18,
        handle_font_size=12,
        handle_icon_size=16,
        handle_border_radius=6,
        margin=8,
        spacing=6,
        separator_height=2,
    ),
    ToolbarSize.LARGE: ToolbarMetrics(
        scale=1.25,
        button_size=58,
        button_font_size=22,
        button_icon_size=34,
        button_border_radius=10,
        handle_height=22,
        handle_font_size=15,
        handle_icon_size=20,
        handle_border_radius=8,
        margin=10,
        spacing=8,
        separator_height=2,
    ),
    ToolbarSize.EXTRA_LARGE: ToolbarMetrics(
        scale=1.50,
        button_size=68,
        button_font_size=26,
        button_icon_size=40,
        button_border_radius=12,
        handle_height=26,
        handle_font_size=18,
        handle_icon_size=24,
        handle_border_radius=9,
        margin=12,
        spacing=9,
        separator_height=2,
    ),
}

_PERCENT_TO_PRESET_METRICS: dict[int, ToolbarMetrics] = {
    TOOLBAR_SIZE_TO_PERCENT[size]: TOOLBAR_METRICS[size] for size in TOOLBAR_SIZE_ORDER
}


def clamp_toolbar_scale_percent(value: int | float) -> int:
    """Validate and clamp a custom toolbar scale percentage into ``[50, 250]``."""
    numeric: float = float(value)
    if not math.isfinite(numeric):
        raise ValueError("Toolbar scale percentage must be finite.")
    return max(
        MIN_TOOLBAR_SCALE_PERCENT,
        min(MAX_TOOLBAR_SCALE_PERCENT, round(numeric)),
    )


_CUSTOM_ANCHOR_POINTS: tuple[tuple[int, ToolbarMetrics], ...] = (
    (
        MIN_TOOLBAR_SCALE_PERCENT,
        ToolbarMetrics(
            scale=0.50,
            button_size=MIN_BUTTON_SIZE,
            button_font_size=MIN_BUTTON_FONT_SIZE,
            button_icon_size=MIN_BUTTON_ICON_SIZE,
            button_border_radius=MIN_BUTTON_BORDER_RADIUS,
            handle_height=MIN_HANDLE_HEIGHT,
            handle_font_size=MIN_HANDLE_FONT_SIZE,
            handle_icon_size=MIN_HANDLE_ICON_SIZE,
            handle_border_radius=MIN_HANDLE_BORDER_RADIUS,
            margin=MIN_TOOLBAR_MARGIN,
            spacing=3,
            separator_height=MIN_SEPARATOR_HEIGHT,
        ),
    ),
    (75, TOOLBAR_METRICS[ToolbarSize.SMALL]),
    (100, TOOLBAR_METRICS[ToolbarSize.MEDIUM]),
    (125, TOOLBAR_METRICS[ToolbarSize.LARGE]),
    (150, TOOLBAR_METRICS[ToolbarSize.EXTRA_LARGE]),
    (
        MAX_TOOLBAR_SCALE_PERCENT,
        ToolbarMetrics(
            scale=2.50,
            button_size=115,
            button_font_size=45,
            button_icon_size=70,
            button_border_radius=20,
            handle_height=45,
            handle_font_size=30,
            handle_icon_size=40,
            handle_border_radius=15,
            margin=20,
            spacing=15,
            separator_height=MAX_SEPARATOR_HEIGHT,
        ),
    ),
)


def _lerp_int(start: int, end: int, ratio: float) -> int:
    """Linearly interpolate between two anchor integers and round cleanly."""
    return round(start + ((end - start) * ratio))


def compute_toolbar_metrics_for_percent(scale_percent: int | float) -> ToolbarMetrics:
    """Compute crisp monotonic integer ``ToolbarMetrics`` for any scale in ``[50, 250]``.

    Piecewise-linearly interpolates between the curated ADR 8 preset anchors
    (``75``, ``100``, ``125``, ``150``) plus safe ``50%`` floor and ``250%`` ceiling
    anchors so every slider tick scales smoothly without 1 px jumps at preset seams
    and enforces WCAG 2.2 minimum target sizes and icon padding.
    """
    clamped: int = clamp_toolbar_scale_percent(scale_percent)
    preset_match: ToolbarMetrics | None = _PERCENT_TO_PRESET_METRICS.get(clamped)
    if preset_match is not None:
        return preset_match

    low_pct, low_m = _CUSTOM_ANCHOR_POINTS[0]
    high_pct, high_m = _CUSTOM_ANCHOR_POINTS[-1]
    for (p0, m0), (p1, m1) in zip(
        _CUSTOM_ANCHOR_POINTS, _CUSTOM_ANCHOR_POINTS[1:], strict=False
    ):
        if p0 <= clamped <= p1:
            low_pct, low_m = p0, m0
            high_pct, high_m = p1, m1
            break

    ratio: float = (clamped - low_pct) / (high_pct - low_pct)
    button_size: int = max(
        MIN_BUTTON_SIZE, _lerp_int(low_m.button_size, high_m.button_size, ratio)
    )
    button_icon_size: int = min(
        button_size - 6,
        max(
            MIN_BUTTON_ICON_SIZE,
            _lerp_int(low_m.button_icon_size, high_m.button_icon_size, ratio),
        ),
    )
    button_font_size: int = max(
        MIN_BUTTON_FONT_SIZE,
        _lerp_int(low_m.button_font_size, high_m.button_font_size, ratio),
    )
    button_border_radius: int = min(
        button_size // 3,
        max(
            MIN_BUTTON_BORDER_RADIUS,
            _lerp_int(low_m.button_border_radius, high_m.button_border_radius, ratio),
        ),
    )

    handle_height: int = max(
        MIN_HANDLE_HEIGHT, _lerp_int(low_m.handle_height, high_m.handle_height, ratio)
    )
    handle_icon_size: int = min(
        handle_height - 2,
        max(
            MIN_HANDLE_ICON_SIZE,
            _lerp_int(low_m.handle_icon_size, high_m.handle_icon_size, ratio),
        ),
    )
    handle_font_size: int = max(
        MIN_HANDLE_FONT_SIZE,
        _lerp_int(low_m.handle_font_size, high_m.handle_font_size, ratio),
    )
    handle_border_radius: int = min(
        handle_height // 2,
        max(
            MIN_HANDLE_BORDER_RADIUS,
            _lerp_int(low_m.handle_border_radius, high_m.handle_border_radius, ratio),
        ),
    )

    margin: int = max(MIN_TOOLBAR_MARGIN, _lerp_int(low_m.margin, high_m.margin, ratio))
    spacing: int = max(
        MIN_TOOLBAR_SPACING, _lerp_int(low_m.spacing, high_m.spacing, ratio)
    )
    separator_height: int = min(
        MAX_SEPARATOR_HEIGHT,
        max(
            MIN_SEPARATOR_HEIGHT,
            _lerp_int(low_m.separator_height, high_m.separator_height, ratio),
        ),
    )

    return ToolbarMetrics(
        scale=clamped / 100.0,
        button_size=button_size,
        button_font_size=button_font_size,
        button_icon_size=button_icon_size,
        button_border_radius=button_border_radius,
        handle_height=handle_height,
        handle_font_size=handle_font_size,
        handle_icon_size=handle_icon_size,
        handle_border_radius=handle_border_radius,
        margin=margin,
        spacing=spacing,
        separator_height=separator_height,
    )


def get_toolbar_metrics(
    size: ToolbarSize,
    custom_scale_percent: int = DEFAULT_TOOLBAR_SCALE_PERCENT,
) -> ToolbarMetrics:
    """Return frozen ``ToolbarMetrics`` for a preset or custom percentage."""
    if size is ToolbarSize.CUSTOM:
        return compute_toolbar_metrics_for_percent(custom_scale_percent)
    return TOOLBAR_METRICS[size]


def format_toolbar_size_label(
    size: ToolbarSize,
    custom_scale_percent: int = DEFAULT_TOOLBAR_SCALE_PERCENT,
) -> str:
    """Format a user-facing label for either a preset or a custom percentage."""
    if size is ToolbarSize.CUSTOM:
        return f"Custom ({clamp_toolbar_scale_percent(custom_scale_percent)}%)"
    return TOOLBAR_SIZE_LABELS[size]


def toolbar_size_to_percent(
    size: ToolbarSize,
    custom_scale_percent: int = DEFAULT_TOOLBAR_SCALE_PERCENT,
) -> int:
    """Return the integer scale percentage represented by ``size``."""
    if size is ToolbarSize.CUSTOM:
        return clamp_toolbar_scale_percent(custom_scale_percent)
    return TOOLBAR_SIZE_TO_PERCENT[size]


def is_toolbar_size_smaller(candidate: ToolbarSize, reference: ToolbarSize) -> bool:
    """Return True when preset ``candidate`` is strictly smaller than ``reference``."""
    if candidate is ToolbarSize.CUSTOM or reference is ToolbarSize.CUSTOM:
        return False
    return TOOLBAR_SIZE_ORDER.index(candidate) < TOOLBAR_SIZE_ORDER.index(reference)


def compute_toolbar_width(metrics: ToolbarMetrics) -> int:
    """Return total logical width of the single-column floating toolbar."""
    return (2 * metrics.margin) + metrics.button_size


def compute_toolbar_height(
    metrics: ToolbarMetrics,
    button_count: int,
    separator_count: int,
) -> int:
    """Return total logical height of the vertical floating toolbar.

    Assumes one drag handle above ``button_count`` square buttons and
    ``separator_count`` horizontal dividers (total gaps = buttons + separators).
    """
    safe_buttons: int = max(0, int(button_count))
    safe_separators: int = max(0, int(separator_count))
    gap_count: int = safe_buttons + safe_separators
    return (
        (2 * metrics.margin)
        + metrics.handle_height
        + (safe_buttons * metrics.button_size)
        + (safe_separators * metrics.separator_height)
        + (gap_count * metrics.spacing)
    )


def resolve_effective_toolbar_size(
    requested: ToolbarSize,
    button_count: int,
    separator_count: int,
    available_height: int,
    margin: int = 16,
    *,
    available_width: int | None = None,
) -> ToolbarSize:
    """Step preset ``requested`` down until the toolbar fits the available viewport.

    Never steps up above ``requested``, never mutates persisted preferences, and
    never steps below ``ToolbarSize.SMALL``. For ``ToolbarSize.CUSTOM``, use
    ``resolve_effective_custom_scale_percent()`` instead.
    """
    if requested is ToolbarSize.CUSTOM:
        return ToolbarSize.CUSTOM

    max_height: int = available_height - margin
    max_width: int | None = (
        available_width - margin if available_width is not None else None
    )
    requested_index: int = TOOLBAR_SIZE_ORDER.index(requested)
    for idx in range(requested_index, -1, -1):
        candidate: ToolbarSize = TOOLBAR_SIZE_ORDER[idx]
        metrics: ToolbarMetrics = TOOLBAR_METRICS[candidate]
        fits_height: bool = (
            compute_toolbar_height(metrics, button_count, separator_count) <= max_height
        )
        fits_width: bool = (
            max_width is None or compute_toolbar_width(metrics) <= max_width
        )
        if fits_height and fits_width:
            return candidate
    return ToolbarSize.SMALL


def resolve_effective_custom_scale_percent(
    requested_percent: int,
    button_count: int,
    separator_count: int,
    available_height: int,
    margin: int = 16,
    *,
    available_width: int | None = None,
) -> int:
    """Return the largest custom percentage ``<= requested_percent`` that fits on screen.

    Smoothly steps down in ``1%`` increments until both height (and optional width)
    fit inside ``available - margin``, flooring at ``MIN_TOOLBAR_SCALE_PERCENT`` (50%)
    so buttons and the Settings gear stay reachable even on tiny displays.
    """
    clamped_requested: int = clamp_toolbar_scale_percent(requested_percent)
    max_height: int = available_height - margin
    max_width: int | None = (
        available_width - margin if available_width is not None else None
    )
    for candidate_percent in range(
        clamped_requested, MIN_TOOLBAR_SCALE_PERCENT - 1, -1
    ):
        metrics: ToolbarMetrics = compute_toolbar_metrics_for_percent(candidate_percent)
        fits_height: bool = (
            compute_toolbar_height(metrics, button_count, separator_count) <= max_height
        )
        fits_width: bool = (
            max_width is None or compute_toolbar_width(metrics) <= max_width
        )
        if fits_height and fits_width:
            return candidate_percent
    return MIN_TOOLBAR_SCALE_PERCENT


def compute_clamped_position(
    current_rect: QRect,
    new_size: QSize,
    available_bounds: QRect,
    margin: int = 8,
) -> QPoint:
    """Reposition a resized or dropped toolbar while preserving its nearest edge anchor.

    A toolbar closer to the right edge of ``available_bounds`` stays right-anchored
    (expanding leftward instead of clipping off-screen). Vertical placement stays
    centered around the toolbar's previous vertical center. Both axes are clamped
    strictly inside ``available_bounds`` inset by ``margin`` (supporting negative
    multi-monitor coordinates).
    """
    new_width: int = max(1, new_size.width())
    new_height: int = max(1, new_size.height())

    bounds_left: int = available_bounds.left()
    bounds_right: int = available_bounds.left() + available_bounds.width()
    bounds_top: int = available_bounds.top()
    bounds_bottom: int = available_bounds.top() + available_bounds.height()

    current_left: int = current_rect.left()
    current_right: int = current_rect.left() + current_rect.width()
    distance_to_left: int = abs(current_left - bounds_left)
    distance_to_right: int = abs(bounds_right - current_right)

    if distance_to_right <= distance_to_left:
        target_x: int = current_right - new_width
    else:
        target_x = current_left

    min_x: int = bounds_left + margin
    max_x: int = bounds_right - margin - new_width
    if max_x >= min_x:
        target_x = max(min_x, min(target_x, max_x))
    else:
        target_x = bounds_left

    prior_center_y: int = current_rect.top() + (current_rect.height() // 2)
    target_y: int = prior_center_y - (new_height // 2)

    min_y: int = bounds_top + margin
    max_y: int = bounds_bottom - margin - new_height
    if max_y >= min_y:
        target_y = max(min_y, min(target_y, max_y))
    else:
        target_y = bounds_top

    return QPoint(target_x, target_y)


def compute_initial_toolbar_position(
    toolbar_size: QSize,
    available_bounds: QRect,
    margin: int = 12,
) -> QPoint:
    """Compute initial right-docked, vertically centered placement inside ``available_bounds``."""
    width: int = max(1, toolbar_size.width())
    height: int = max(1, toolbar_size.height())

    bounds_left: int = available_bounds.left()
    bounds_right: int = available_bounds.left() + available_bounds.width()
    bounds_top: int = available_bounds.top()
    bounds_bottom: int = available_bounds.top() + available_bounds.height()

    target_x: int = bounds_right - margin - width
    target_y: int = bounds_top + ((available_bounds.height() - height) // 2)

    min_x: int = bounds_left + margin
    max_x: int = bounds_right - margin - width
    if max_x >= min_x:
        target_x = max(min_x, min(target_x, max_x))
    else:
        target_x = bounds_left

    min_y: int = bounds_top + margin
    max_y: int = bounds_bottom - margin - height
    if max_y >= min_y:
        target_y = max(min_y, min(target_y, max_y))
    else:
        target_y = bounds_top

    return QPoint(target_x, target_y)


__all__: list[str] = [
    "DEFAULT_TOOLBAR_SCALE_PERCENT",
    "MAX_SEPARATOR_HEIGHT",
    "MAX_TOOLBAR_SCALE_PERCENT",
    "MIN_BUTTON_BORDER_RADIUS",
    "MIN_BUTTON_FONT_SIZE",
    "MIN_BUTTON_ICON_SIZE",
    "MIN_BUTTON_SIZE",
    "MIN_HANDLE_BORDER_RADIUS",
    "MIN_HANDLE_FONT_SIZE",
    "MIN_HANDLE_HEIGHT",
    "MIN_HANDLE_ICON_SIZE",
    "MIN_SEPARATOR_HEIGHT",
    "MIN_TOOLBAR_MARGIN",
    "MIN_TOOLBAR_SCALE_PERCENT",
    "MIN_TOOLBAR_SPACING",
    "TOOLBAR_METRICS",
    "TOOLBAR_SIZE_ALL_OPTIONS",
    "TOOLBAR_SIZE_LABELS",
    "TOOLBAR_SIZE_ORDER",
    "TOOLBAR_SIZE_SHORT_LABELS",
    "TOOLBAR_SIZE_TO_PERCENT",
    "ToolbarMetrics",
    "ToolbarSize",
    "clamp_toolbar_scale_percent",
    "compute_clamped_position",
    "compute_initial_toolbar_position",
    "compute_toolbar_height",
    "compute_toolbar_metrics_for_percent",
    "compute_toolbar_width",
    "format_toolbar_size_label",
    "get_toolbar_metrics",
    "is_toolbar_size_smaller",
    "resolve_effective_custom_scale_percent",
    "resolve_effective_toolbar_size",
    "toolbar_size_to_percent",
]
