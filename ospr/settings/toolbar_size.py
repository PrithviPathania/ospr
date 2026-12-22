"""Toolbar size presets, integer metrics, and viewport clamping helpers (ADR 8)."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPoint, QRect, QSize

from ospr.settings.models import ToolbarSize

TOOLBAR_SIZE_ORDER: tuple[ToolbarSize, ...] = (
    ToolbarSize.SMALL,
    ToolbarSize.MEDIUM,
    ToolbarSize.LARGE,
    ToolbarSize.EXTRA_LARGE,
)

TOOLBAR_SIZE_LABELS: dict[ToolbarSize, str] = {
    ToolbarSize.SMALL: "Small (0.75×)",
    ToolbarSize.MEDIUM: "Medium (1.0×)",
    ToolbarSize.LARGE: "Large (1.25×)",
    ToolbarSize.EXTRA_LARGE: "Extra Large (1.5×)",
}

TOOLBAR_SIZE_SHORT_LABELS: dict[ToolbarSize, str] = {
    ToolbarSize.SMALL: "Small",
    ToolbarSize.MEDIUM: "Medium",
    ToolbarSize.LARGE: "Large",
    ToolbarSize.EXTRA_LARGE: "Extra Large",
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


def get_toolbar_metrics(size: ToolbarSize) -> ToolbarMetrics:
    """Return the frozen ``ToolbarMetrics`` preset matching ``size``."""
    return TOOLBAR_METRICS[size]


def is_toolbar_size_smaller(candidate: ToolbarSize, reference: ToolbarSize) -> bool:
    """Return True when ``candidate`` is strictly smaller than ``reference``."""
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
) -> ToolbarSize:
    """Step ``requested`` down until the toolbar fits ``available_height - margin``.

    Never steps up above ``requested``, never mutates persisted preferences, and
    never steps below ``ToolbarSize.SMALL``.
    """
    max_height: int = available_height - margin
    requested_index: int = TOOLBAR_SIZE_ORDER.index(requested)
    for idx in range(requested_index, -1, -1):
        candidate: ToolbarSize = TOOLBAR_SIZE_ORDER[idx]
        if (
            compute_toolbar_height(
                TOOLBAR_METRICS[candidate],
                button_count,
                separator_count,
            )
            <= max_height
        ):
            return candidate
    return ToolbarSize.SMALL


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
    "TOOLBAR_METRICS",
    "TOOLBAR_SIZE_LABELS",
    "TOOLBAR_SIZE_ORDER",
    "TOOLBAR_SIZE_SHORT_LABELS",
    "ToolbarMetrics",
    "ToolbarSize",
    "compute_clamped_position",
    "compute_initial_toolbar_position",
    "compute_toolbar_height",
    "compute_toolbar_width",
    "get_toolbar_metrics",
    "is_toolbar_size_smaller",
    "resolve_effective_toolbar_size",
]
