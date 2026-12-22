"""Pure vector geometry helpers for capsule-swept partial-stroke erasing (ADR 4)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import pairwise

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QPainterPath, QPainterPathStroker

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
    Stroke,
    extra_stroke_half_width,
)

_MIN_SEGMENT_LENGTH: float = 1.0
_DEFAULT_SPLIT_DIRTY_PADDING: int = 12


@dataclass(frozen=True, slots=True)
class StrokeSplitResult:
    """Result of subtracting an eraser capsule from a single ``Stroke``."""

    fragments: tuple[Stroke, ...]
    modified: bool
    dirty_rect: QRect
    materialized_crosshair: FullscreenCrosshairStroke | None = None


def point_to_segment_distance(
    point: tuple[float, float] | QPoint,
    start: tuple[float, float] | QPoint,
    end: tuple[float, float] | QPoint,
) -> float:
    """Return the shortest Euclidean distance from ``point`` to closed segment ``start..end``."""
    px: float = float(point.x()) if isinstance(point, QPoint) else point[0]
    py: float = float(point.y()) if isinstance(point, QPoint) else point[1]
    ax: float = float(start.x()) if isinstance(start, QPoint) else start[0]
    ay: float = float(start.y()) if isinstance(start, QPoint) else start[1]
    bx: float = float(end.x()) if isinstance(end, QPoint) else end[0]
    by: float = float(end.y()) if isinstance(end, QPoint) else end[1]

    dx: float = bx - ax
    dy: float = by - ay
    seg_len_sq: float = dx * dx + dy * dy
    if seg_len_sq == 0.0:
        return math.hypot(px - ax, py - ay)

    t: float = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg_len_sq))
    proj_x: float = ax + t * dx
    proj_y: float = ay + t * dy
    return math.hypot(px - proj_x, py - proj_y)


def _segment_disk_interval(
    ax: float,
    ay: float,
    dx: float,
    dy: float,
    cx: float,
    cy: float,
    radius: float,
) -> tuple[float, float] | None:
    """Return parameter interval ``[lo, hi] ⊆ [0, 1]`` where ``A + t*d`` lies inside disk ``D(c, r)``."""
    fx: float = ax - cx
    fy: float = ay - cy
    aa: float = dx * dx + dy * dy
    r_sq: float = radius * radius
    cc: float = fx * fx + fy * fy - r_sq

    if aa == 0.0:
        return (0.0, 1.0) if cc <= 0.0 else None

    bb: float = fx * dx + fy * dy
    disc: float = bb * bb - aa * cc
    if disc < 0.0:
        return None

    sqrt_disc: float = math.sqrt(disc)
    lo: float = max(0.0, (-bb - sqrt_disc) / aa)
    hi: float = min(1.0, (-bb + sqrt_disc) / aa)
    if lo > hi:
        return None
    return (lo, hi)


def _clip_slab(
    lo: float,
    hi: float,
    val0: float,
    dval: float,
    bound_min: float,
    bound_max: float,
) -> tuple[float, float] | None:
    """Clip interval ``[lo, hi]`` to ``bound_min <= val0 + t * dval <= bound_max``."""
    if dval == 0.0:
        if val0 < bound_min or val0 > bound_max:
            return None
        return (lo, hi)

    inv: float = 1.0 / dval
    u1: float = (bound_min - val0) * inv
    u2: float = (bound_max - val0) * inv
    if u1 > u2:
        u1, u2 = u2, u1

    new_lo: float = max(lo, u1)
    new_hi: float = min(hi, u2)
    if new_lo > new_hi:
        return None
    return (new_lo, new_hi)


def _segment_capsule_removed_interval(
    ax: float,
    ay: float,
    bx: float,
    by: float,
    px: float,
    py: float,
    qx: float,
    qy: float,
    radius: float,
) -> tuple[float, float] | None:
    """Return the exact closed parameter interval ``[t0, t1] ⊆ [0, 1]`` inside capsule ``C(p, q, r)``.

    Decomposes the closed capsule into ``D(p, r) ∪ D(q, r) ∪ R(p, q, r)``. Because the
    capsule is convex, the union of non-empty sub-intervals is guaranteed to be a single
    contiguous interval ``[min(lo), max(hi)]``.
    """
    dx: float = bx - ax
    dy: float = by - ay
    intervals: list[tuple[float, float]] = []

    p_hit: tuple[float, float] | None = _segment_disk_interval(
        ax, ay, dx, dy, px, py, radius
    )
    if p_hit is not None:
        intervals.append(p_hit)

    ux: float = qx - px
    uy: float = qy - py
    spine_len: float = math.hypot(ux, uy)
    if spine_len > 0.0:
        q_hit: tuple[float, float] | None = _segment_disk_interval(
            ax, ay, dx, dy, qx, qy, radius
        )
        if q_hit is not None:
            intervals.append(q_hit)

        ex: float = ux / spine_len
        ey: float = uy / spine_len
        nx: float = -ey
        ny: float = ex

        fx: float = ax - px
        fy: float = ay - py
        s0: float = fx * ex + fy * ey
        ds: float = dx * ex + dy * ey
        w0: float = fx * nx + fy * ny
        dw: float = dx * nx + dy * ny

        clipped: tuple[float, float] | None = _clip_slab(
            0.0, 1.0, s0, ds, 0.0, spine_len
        )
        if clipped is not None:
            clipped = _clip_slab(clipped[0], clipped[1], w0, dw, -radius, radius)
        if clipped is not None:
            intervals.append(clipped)

    if not intervals:
        return None

    return (
        min(lo for lo, _ in intervals),
        max(hi for _, hi in intervals),
    )


def _round_cut_point_outward(
    start: QPoint,
    end: QPoint,
    t_cut: float,
    toward_start: bool,
    cap_start: QPoint,
    cap_end: QPoint,
    radius: float,
) -> QPoint | None:
    """Round cut point ``start + t_cut * (end - start)`` outward past ``radius``.

    Stepping along ``start..end`` in half-pixel increments keeps diagonal cuts closer
    to the true segment than independent axis floor/ceil while ensuring axis-aligned
    segments keep their locked coordinate exact and the rounded ``QPoint`` lies strictly
    outside the closed capsule (making repeat clicks at the same spot clean no-ops).
    """
    ax: float = float(start.x())
    ay: float = float(start.y())
    dx: float = float(end.x() - start.x())
    dy: float = float(end.y() - start.y())
    seg_len: float = math.hypot(dx, dy)

    candidate: QPoint = QPoint(
        round(ax + t_cut * dx),
        round(ay + t_cut * dy),
    )
    if point_to_segment_distance(candidate, cap_start, cap_end) > radius:
        return candidate

    if seg_len == 0.0:
        return None

    step_t: float = (-0.5 if toward_start else 0.5) / seg_len
    t_limit: float = 0.0 if toward_start else 1.0
    t_val: float = t_cut
    max_steps: int = math.ceil(seg_len * 2.0) + 4

    for _ in range(max_steps):
        if toward_start:
            if t_val <= t_limit:
                break
            t_val = max(t_limit, t_val + step_t)
        else:
            if t_val >= t_limit:
                break
            t_val = min(t_limit, t_val + step_t)

        candidate = QPoint(
            round(ax + t_val * dx),
            round(ay + t_val * dy),
        )
        if point_to_segment_distance(candidate, cap_start, cap_end) > radius:
            return candidate

    return None


def _segment_length(start: QPoint, end: QPoint) -> float:
    """Return Euclidean distance between two integer ``QPoint`` endpoints."""
    return math.hypot(float(end.x() - start.x()), float(end.y() - start.y()))


def _segment_dirty_rect(
    start: QPoint,
    end: QPoint,
    padding: int = _DEFAULT_SPLIT_DIRTY_PADDING,
) -> QRect:
    """Return a padded QRect covering the line segment from ``start`` to ``end``."""
    return QRect(start, end).normalized().adjusted(-padding, -padding, padding, padding)


def _capsule_aabb(cap_start: QPoint, cap_end: QPoint, radius: float) -> QRect:
    """Return an integer bounding box strictly enclosing capsule ``C(cap_start, cap_end, radius)``."""
    pad: int = math.ceil(radius) + 2
    return QRect(cap_start, cap_end).normalized().adjusted(-pad, -pad, pad, pad)


def subtract_capsule_from_segment(
    start: QPoint,
    end: QPoint,
    cap_start: QPoint,
    cap_end: QPoint,
    radius: float,
) -> list[tuple[QPoint, QPoint]] | None:
    """Subtract closed capsule ``C(cap_start, cap_end, radius)`` from segment ``start..end``.

    Returns:
        ``None`` if the segment does not intersect the capsule (caller should keep the
        original stroke untouched). Otherwise returns ``0``, ``1``, or ``2`` surviving
        sub-segments with integer ``QPoint`` endpoints strictly outside the capsule and
        length at least ``1.0 px``.
    """
    if not math.isfinite(radius) or radius < 0.0:
        raise ValueError("Capsule radius must be finite and non-negative.")
    removed: tuple[float, float] | None = _segment_capsule_removed_interval(
        float(start.x()),
        float(start.y()),
        float(end.x()),
        float(end.y()),
        float(cap_start.x()),
        float(cap_start.y()),
        float(cap_end.x()),
        float(cap_end.y()),
        radius,
    )
    if removed is None:
        return None

    t0, t1 = removed
    kept: list[tuple[QPoint, QPoint]] = []

    if t0 > 0.0:
        left_end: QPoint | None = _round_cut_point_outward(
            start,
            end,
            t0,
            toward_start=True,
            cap_start=cap_start,
            cap_end=cap_end,
            radius=radius,
        )
        if (
            left_end is not None
            and _segment_length(start, left_end) >= _MIN_SEGMENT_LENGTH
        ):
            kept.append((QPoint(start), left_end))

    if t1 < 1.0:
        right_start: QPoint | None = _round_cut_point_outward(
            start,
            end,
            t1,
            toward_start=False,
            cap_start=cap_start,
            cap_end=cap_end,
            radius=radius,
        )
        if (
            right_start is not None
            and _segment_length(right_start, end) >= _MIN_SEGMENT_LENGTH
        ):
            kept.append((right_start, QPoint(end)))

    return kept


def _extra_crosshair_half_width(line_width: int) -> float:
    """Return half-width expansion above the default ``2 px`` crosshair thickness."""
    return max(0.0, (line_width - DEFAULT_CROSSHAIR_LINE_WIDTH) / 2.0)


def _bounds_within_base_radius(
    screen_bounds: QRect | None,
    cap_start: QPoint,
    cap_end: QPoint,
    radius: float,
) -> bool:
    """Return True if capsule spine ``cap_start..cap_end`` lies within ``screen_bounds ± radius``.

    Uses exact inclusive bounds (``left..left+width-1``, ``top..top+height-1``) and
    base ``radius`` (never ``effective_radius``) to match ``FullscreenCrosshairStroke.hit_test``
    strictly per ADR 14.
    """
    if screen_bounds is None:
        return True
    bounds_left: float = float(screen_bounds.left())
    bounds_right: float = float(screen_bounds.left() + screen_bounds.width() - 1)
    bounds_top: float = float(screen_bounds.top())
    bounds_bottom: float = float(screen_bounds.top() + screen_bounds.height() - 1)
    cap_min_x: float = float(min(cap_start.x(), cap_end.x()))
    cap_max_x: float = float(max(cap_start.x(), cap_end.x()))
    cap_min_y: float = float(min(cap_start.y(), cap_end.y()))
    cap_max_y: float = float(max(cap_start.y(), cap_end.y()))
    return not (
        cap_max_x < bounds_left - radius
        or cap_min_x > bounds_right + radius
        or cap_max_y < bounds_top - radius
        or cap_min_y > bounds_bottom + radius
    )


def _crosshair_strip_padding(line_width: int) -> int:
    """Return safe dirty-rect padding enclosing a crosshair of ``line_width``."""
    return max(_DEFAULT_SPLIT_DIRTY_PADDING, (max(1, line_width) // 2) + 8)


def _append_unique_point(chain: list[QPoint], point: QPoint) -> None:
    """Append ``point`` to ``chain`` unless it duplicates the previous vertex."""
    if not chain or chain[-1] != point:
        chain.append(QPoint(point))


def _chain_to_freehand_stroke(
    chain: list[QPoint],
    *,
    line_width: int = DEFAULT_STROKE_LINE_WIDTH,
) -> FreehandStroke | None:
    """Build a ``FreehandStroke`` if ``chain`` has ``>= 2`` points and length ``>= 1 px``."""
    if len(chain) < 2:
        return None
    total_length: float = sum(_segment_length(a, b) for a, b in pairwise(chain))
    if total_length < _MIN_SEGMENT_LENGTH:
        return None
    return FreehandStroke(points=tuple(chain), line_width=line_width)


def _split_freehand_stroke(
    stroke: FreehandStroke,
    cap_start: QPoint,
    cap_end: QPoint,
    radius: float,
) -> StrokeSplitResult:
    """Split a ``FreehandStroke`` against a swept capsule, returning dirty Bezier bounds."""
    points: tuple[QPoint, ...] = stroke.points
    num_points: int = len(points)
    if num_points < 2:
        return StrokeSplitResult(
            fragments=(stroke,), modified=False, dirty_rect=QRect()
        )

    effective_radius: float = radius + extra_stroke_half_width(
        stroke.line_width, DEFAULT_STROKE_LINE_WIDTH
    )
    effective_aabb: QRect = _capsule_aabb(cap_start, cap_end, effective_radius)

    # O(1) AABB rejection before walking polyline segments
    if not stroke.bounding_rect(padding=0).intersects(effective_aabb):
        return StrokeSplitResult(
            fragments=(stroke,), modified=False, dirty_rect=QRect()
        )

    chains: list[list[QPoint]] = []
    current_chain: list[QPoint] = []
    modified: bool = False
    dirty_rect: QRect = QRect()
    num_segments: int = num_points - 1
    strip_pad: int = _crosshair_strip_padding(stroke.line_width)

    def flush_chain() -> None:
        nonlocal current_chain
        if current_chain:
            chains.append(current_chain)
            current_chain = []

    for seg_index in range(num_segments):
        seg_start: QPoint = points[seg_index]
        seg_end: QPoint = points[seg_index + 1]

        kept = subtract_capsule_from_segment(
            seg_start, seg_end, cap_start, cap_end, effective_radius
        )
        if kept is None:
            if not current_chain:
                current_chain = [QPoint(seg_start)]
            _append_unique_point(current_chain, seg_end)
            continue

        modified = True
        # Expand dirty rect to adjacent segments (i-1, i, i+1) so midpoint quadratic
        # Bezier curvature shifts outside the capsule rect repaint cleanly (ADR 4).
        for adj_index in range(max(0, seg_index - 1), min(num_segments, seg_index + 2)):
            adj_rect: QRect = _segment_dirty_rect(
                points[adj_index], points[adj_index + 1], strip_pad
            )
            dirty_rect = (
                adj_rect if dirty_rect.isEmpty() else dirty_rect.united(adj_rect)
            )

        if not kept:
            flush_chain()
            continue

        for piece_start, piece_end in kept:
            # Comparing directly against seg_start/seg_end ensures a discarded <1 px
            # stub on either side never bridges across an erased gap.
            if piece_start != seg_start:
                flush_chain()
            if not current_chain:
                current_chain = [QPoint(piece_start)]
            else:
                _append_unique_point(current_chain, piece_start)
            _append_unique_point(current_chain, piece_end)
            if piece_end != seg_end:
                flush_chain()

    flush_chain()

    if not modified:
        return StrokeSplitResult(
            fragments=(stroke,), modified=False, dirty_rect=QRect()
        )

    fragments: list[Stroke] = []
    for chain in chains:
        rebuilt: FreehandStroke | None = _chain_to_freehand_stroke(
            chain, line_width=stroke.line_width
        )
        if rebuilt is not None:
            fragments.append(rebuilt)

    return StrokeSplitResult(
        fragments=tuple(fragments),
        modified=True,
        dirty_rect=dirty_rect.united(effective_aabb),
    )


def _split_fullscreen_crosshair(
    stroke: FullscreenCrosshairStroke,
    cap_start: QPoint,
    cap_end: QPoint,
    radius: float,
    *,
    canvas_bounds: QRect | None,
) -> StrokeSplitResult:
    """Materialize a ``FullscreenCrosshairStroke`` into ``CrosshairSegmentStroke``s on hit."""
    if not _bounds_within_base_radius(stroke.screen_bounds, cap_start, cap_end, radius):
        return StrokeSplitResult(
            fragments=(stroke,), modified=False, dirty_rect=QRect()
        )

    bounds: QRect | None = (
        stroke.screen_bounds if stroke.screen_bounds is not None else canvas_bounds
    )
    if bounds is None or bounds.isEmpty():
        return StrokeSplitResult(
            fragments=(stroke,), modified=False, dirty_rect=QRect()
        )

    left: int = bounds.left()
    right: int = bounds.left() + bounds.width() - 1
    top: int = bounds.top()
    bottom: int = bounds.top() + bounds.height() - 1
    cx: int = stroke.center_point.x()
    cy: int = stroke.center_point.y()

    effective_radius: float = radius + _extra_crosshair_half_width(stroke.line_width)
    effective_aabb: QRect = _capsule_aabb(cap_start, cap_end, effective_radius)

    arms: list[tuple[QPoint, QPoint]] = []
    if (
        top - _crosshair_strip_padding(stroke.line_width)
        <= cy
        <= bottom + _crosshair_strip_padding(stroke.line_width)
    ):
        arms.append((QPoint(left, cy), QPoint(right, cy)))
    if (
        left - _crosshair_strip_padding(stroke.line_width)
        <= cx
        <= right + _crosshair_strip_padding(stroke.line_width)
    ):
        arms.append((QPoint(cx, top), QPoint(cx, bottom)))

    if not arms:
        return StrokeSplitResult(
            fragments=(stroke,), modified=False, dirty_rect=QRect()
        )

    any_hit: bool = False
    arm_results: list[
        tuple[tuple[QPoint, QPoint], list[tuple[QPoint, QPoint]] | None]
    ] = []
    for arm_start, arm_end in arms:
        if QRect(arm_start, arm_end).normalized().intersects(effective_aabb):
            kept = subtract_capsule_from_segment(
                arm_start, arm_end, cap_start, cap_end, effective_radius
            )
            if kept is not None:
                any_hit = True
            arm_results.append(((arm_start, arm_end), kept))
        else:
            arm_results.append(((arm_start, arm_end), None))

    if not any_hit:
        return StrokeSplitResult(
            fragments=(stroke,), modified=False, dirty_rect=QRect()
        )

    stored_bounds: QRect | None = (
        QRect(stroke.screen_bounds) if stroke.screen_bounds is not None else None
    )
    fragments: list[Stroke] = []
    for (arm_start, arm_end), kept in arm_results:
        pieces = [(arm_start, arm_end)] if kept is None else kept
        for piece_start, piece_end in pieces:
            if _segment_length(piece_start, piece_end) >= _MIN_SEGMENT_LENGTH:
                fragments.append(
                    CrosshairSegmentStroke(
                        start_point=piece_start,
                        end_point=piece_end,
                        line_width=stroke.line_width,
                        screen_bounds=stored_bounds,
                    )
                )

    dirty_rect: QRect = (
        effective_aabb.intersected(stroke.screen_bounds)
        if stroke.screen_bounds is not None
        else effective_aabb
    )
    return StrokeSplitResult(
        fragments=tuple(fragments),
        modified=True,
        dirty_rect=dirty_rect,
        materialized_crosshair=stroke,
    )


def _build_capsule_path(
    cap_start: QPoint,
    cap_end: QPoint,
    radius: float,
) -> QPainterPath:
    """Build the exact 2D capsule ``C(cap_start, cap_end, radius)`` using strictly eraser radius."""
    if radius <= 0.0:
        return QPainterPath()
    if cap_start == cap_end:
        disk: QPainterPath = QPainterPath()
        disk.addEllipse(QPointF(cap_start), radius, radius)
        return disk
    seg: QPainterPath = QPainterPath()
    seg.moveTo(QPointF(cap_start))
    seg.lineTo(QPointF(cap_end))
    stroker: QPainterPathStroker = QPainterPathStroker()
    stroker.setWidth(radius * 2.0)
    stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
    stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return stroker.createStroke(seg)


def _split_subpaths(path: QPainterPath) -> list[QPainterPath]:
    """Split a ``QPainterPath`` into individual closed subpaths preserving Bezier curves."""
    subpaths: list[QPainterPath] = []
    current: QPainterPath | None = None
    index: int = 0
    count: int = path.elementCount()
    while index < count:
        element = path.elementAt(index)
        if element.type == QPainterPath.ElementType.MoveToElement:
            if current is not None and not current.isEmpty():
                subpaths.append(current)
            current = QPainterPath()
            current.setFillRule(Qt.FillRule.OddEvenFill)
            current.moveTo(element.x, element.y)
            index += 1
        elif element.type == QPainterPath.ElementType.LineToElement:
            if current is not None:
                current.lineTo(element.x, element.y)
            index += 1
        elif element.type == QPainterPath.ElementType.CurveToElement:
            if current is not None and index + 2 < count:
                ctrl1 = path.elementAt(index + 1)
                ctrl2 = path.elementAt(index + 2)
                current.cubicTo(
                    element.x,
                    element.y,
                    ctrl1.x,
                    ctrl1.y,
                    ctrl2.x,
                    ctrl2.y,
                )
            index += 3
        else:
            index += 1
    if current is not None and not current.isEmpty():
        subpaths.append(current)
    return subpaths


def _split_carved_islands(path: QPainterPath) -> list[QPainterPath]:
    """Partition a carved ``QPainterPath`` into disjoint islands, keeping holes with their island."""
    subpaths: list[QPainterPath] = _split_subpaths(path)
    if len(subpaths) <= 1:
        return subpaths

    bboxes: list[QRectF] = [sub.boundingRect() for sub in subpaths]
    areas: list[float] = [box.width() * box.height() for box in bboxes]
    parents: list[int | None] = [None] * len(subpaths)

    for idx, sub in enumerate(subpaths):
        best_parent: int | None = None
        best_area: float = float("inf")
        sub_box: QRectF = bboxes[idx]
        sub_area: float = areas[idx]
        for cand_idx, cand in enumerate(subpaths):
            if cand_idx == idx or areas[cand_idx] <= sub_area:
                continue
            if not bboxes[cand_idx].contains(sub_box):
                continue
            if cand.contains(sub) and areas[cand_idx] < best_area:
                best_area = areas[cand_idx]
                best_parent = cand_idx
        parents[idx] = best_parent

    def _containment_depth(idx: int) -> int:
        depth: int = 0
        seen: set[int] = {idx}
        parent = parents[idx]
        while parent is not None and parent not in seen:
            seen.add(parent)
            depth += 1
            parent = parents[parent]
        return depth

    depths: list[int] = [_containment_depth(i) for i in range(len(subpaths))]
    islands: dict[int, QPainterPath] = {}
    for idx, sub in enumerate(subpaths):
        if depths[idx] % 2 == 0:
            island: QPainterPath = QPainterPath(sub)
            island.setFillRule(Qt.FillRule.OddEvenFill)
            islands[idx] = island

    for idx, sub in enumerate(subpaths):
        if depths[idx] % 2 == 1:
            parent_idx = parents[idx]
            if parent_idx is not None and parent_idx in islands:
                islands[parent_idx].addPath(sub)

    return list(islands.values())


def _stroke_to_outline_path(
    stroke: Stroke,
    *,
    canvas_bounds: QRect | None = None,
) -> (
    tuple[
        QPainterPath,
        StrokeStyleKind,
        int,
        QRect | None,
        FullscreenCrosshairStroke | None,
    ]
    | None
):
    """Convert any supported ``Stroke`` into its exact 2D filled outline ``QPainterPath``."""
    if isinstance(stroke, CarvedStroke):
        if stroke.fill_path.isEmpty():
            return None
        return (
            stroke.fill_path,
            stroke.style_kind,
            stroke.line_width,
            stroke.screen_bounds,
            None,
        )

    if isinstance(stroke, FreehandStroke):
        if stroke.painter_path.isEmpty():
            return None
        stroker: QPainterPathStroker = QPainterPathStroker()
        stroker.setWidth(float(stroke.line_width))
        stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
        stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        outline: QPainterPath = stroker.createStroke(stroke.painter_path)
        if outline.isEmpty() and stroke.points:
            half_w: float = stroke.line_width / 2.0
            outline.addEllipse(QPointF(stroke.points[0]), half_w, half_w)
        if outline.isEmpty():
            return None
        return (outline, StrokeStyleKind.FREEHAND, stroke.line_width, None, None)

    if isinstance(stroke, StraightLineStroke):
        if stroke.start_point == stroke.end_point:
            half_w = stroke.line_width / 2.0
            outline = QPainterPath()
            outline.addEllipse(QPointF(stroke.start_point), half_w, half_w)
        else:
            line: QPainterPath = QPainterPath()
            line.moveTo(QPointF(stroke.start_point))
            line.lineTo(QPointF(stroke.end_point))
            stroker = QPainterPathStroker()
            stroker.setWidth(float(stroke.line_width))
            stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
            outline = stroker.createStroke(line)
        if outline.isEmpty():
            return None
        return (outline, StrokeStyleKind.STRAIGHT_LINE, stroke.line_width, None, None)

    if isinstance(stroke, AxisAlignedRulerStroke):
        if stroke.start_point == stroke.end_point:
            half_w = stroke.line_width / 2.0
            outline = QPainterPath()
            outline.addRect(
                QRectF(
                    float(stroke.start_point.x()) - half_w,
                    float(stroke.start_point.y()) - half_w,
                    float(stroke.line_width),
                    float(stroke.line_width),
                )
            )
        else:
            line = QPainterPath()
            line.moveTo(QPointF(stroke.start_point))
            line.lineTo(QPointF(stroke.end_point))
            stroker = QPainterPathStroker()
            stroker.setWidth(float(stroke.line_width))
            stroker.setCapStyle(Qt.PenCapStyle.SquareCap)
            outline = stroker.createStroke(line)
        if outline.isEmpty():
            return None
        return (outline, StrokeStyleKind.RULER, stroke.line_width, None, None)

    if isinstance(stroke, CrosshairSegmentStroke):
        if stroke.start_point == stroke.end_point:
            return None
        line = QPainterPath()
        line.moveTo(QPointF(stroke.start_point))
        line.lineTo(QPointF(stroke.end_point))
        stroker = QPainterPathStroker()
        stroker.setWidth(float(stroke.line_width))
        stroker.setCapStyle(Qt.PenCapStyle.FlatCap)
        outline = stroker.createStroke(line)
        if stroke.screen_bounds is not None:
            bounds_clip: QPainterPath = QPainterPath()
            bounds_clip.addRect(QRectF(stroke.screen_bounds))
            outline = outline.intersected(bounds_clip)
        if outline.isEmpty():
            return None
        return (
            outline,
            StrokeStyleKind.CROSSHAIR,
            stroke.line_width,
            stroke.screen_bounds,
            None,
        )

    if isinstance(stroke, FullscreenCrosshairStroke):
        bounds: QRect | None = (
            stroke.screen_bounds if stroke.screen_bounds is not None else canvas_bounds
        )
        if bounds is None or bounds.isEmpty():
            return None
        half_w = stroke.line_width / 2.0
        h_path: QPainterPath = QPainterPath()
        h_path.addRect(
            QRectF(
                float(bounds.left()),
                float(stroke.center_point.y()) - half_w,
                float(bounds.width()),
                float(stroke.line_width),
            )
        )
        v_path: QPainterPath = QPainterPath()
        v_path.addRect(
            QRectF(
                float(stroke.center_point.x()) - half_w,
                float(bounds.top()),
                float(stroke.line_width),
                float(bounds.height()),
            )
        )
        bounds_clip = QPainterPath()
        bounds_clip.addRect(QRectF(bounds))
        outline = h_path.united(v_path).intersected(bounds_clip)
        if outline.isEmpty():
            return None
        return (
            outline,
            StrokeStyleKind.CROSSHAIR,
            stroke.line_width,
            stroke.screen_bounds,
            stroke,
        )

    return None


def _carve_stroke_2d(
    stroke: Stroke,
    cap_start: QPoint,
    cap_end: QPoint,
    radius: float,
    *,
    canvas_bounds: QRect | None = None,
) -> StrokeSplitResult:
    """Subtract the exact 2D eraser capsule from a stroke's 2D outline (no width inflation)."""
    capsule: QPainterPath = _build_capsule_path(cap_start, cap_end, radius)
    if capsule.isEmpty():
        return StrokeSplitResult(
            fragments=(stroke,), modified=False, dirty_rect=QRect()
        )

    cap_aabb: QRect = _capsule_aabb(cap_start, cap_end, radius)
    cap_aabb_f: QRectF = QRectF(cap_aabb)

    # Fast O(1) AABB rejection before stroking wide curves into 2D outlines
    if isinstance(stroke, CarvedStroke):
        if not stroke.fill_path.boundingRect().intersects(cap_aabb_f):
            return StrokeSplitResult(
                fragments=(stroke,), modified=False, dirty_rect=QRect()
            )
    elif isinstance(stroke, FreehandStroke):
        stroke_pad: int = math.ceil(stroke.line_width / 2.0) + 2
        if not stroke.bounding_rect(padding=stroke_pad).intersects(cap_aabb):
            return StrokeSplitResult(
                fragments=(stroke,), modified=False, dirty_rect=QRect()
            )
    elif isinstance(
        stroke, (StraightLineStroke, AxisAlignedRulerStroke, CrosshairSegmentStroke)
    ):
        stroke_pad = math.ceil(stroke.line_width / 2.0) + 2
        if not _segment_dirty_rect(
            stroke.start_point, stroke.end_point, stroke_pad
        ).intersects(cap_aabb):
            return StrokeSplitResult(
                fragments=(stroke,), modified=False, dirty_rect=QRect()
            )

    outline_info = _stroke_to_outline_path(stroke, canvas_bounds=canvas_bounds)
    if outline_info is None:
        return StrokeSplitResult(
            fragments=(stroke,), modified=False, dirty_rect=QRect()
        )

    outline, style_kind, line_width, screen_bounds, materialized = outline_info
    if not outline.intersects(capsule):
        return StrokeSplitResult(
            fragments=(stroke,), modified=False, dirty_rect=QRect()
        )

    remaining: QPainterPath = outline.subtracted(capsule)
    dirty_rect: QRect = cap_aabb.adjusted(-4, -4, 4, 4)

    fragments: list[Stroke] = []
    if not remaining.isEmpty():
        for island in _split_carved_islands(remaining):
            island_box: QRectF = island.boundingRect()
            if (
                island_box.width() < _MIN_SEGMENT_LENGTH
                and island_box.height() < _MIN_SEGMENT_LENGTH
            ):
                dirty_rect = dirty_rect.united(
                    island_box.toAlignedRect().adjusted(-4, -4, 4, 4)
                )
                continue
            fragments.append(
                CarvedStroke(
                    fill_path=island,
                    style_kind=style_kind,
                    line_width=line_width,
                    screen_bounds=screen_bounds,
                )
            )

    if screen_bounds is not None:
        dirty_rect = dirty_rect.intersected(screen_bounds)

    return StrokeSplitResult(
        fragments=tuple(fragments),
        modified=True,
        dirty_rect=dirty_rect,
        materialized_crosshair=materialized,
    )


def subtract_capsule_from_stroke(
    stroke: Stroke,
    cap_start: QPoint,
    cap_end: QPoint,
    radius: float,
    *,
    canvas_bounds: QRect | None = None,
) -> StrokeSplitResult:
    """Subtract closed capsule ``C(cap_start, cap_end, radius)`` from any ``Stroke``.

    Returns untouched ``StrokeSplitResult(fragments=(stroke,), modified=False, ...)``
    when the stroke is not intersected.
    """
    if not math.isfinite(radius) or radius < 0.0:
        raise ValueError("Capsule radius must be finite and non-negative.")

    if isinstance(stroke, CarvedStroke):
        if not _bounds_within_base_radius(
            stroke.screen_bounds, cap_start, cap_end, radius
        ):
            return StrokeSplitResult(
                fragments=(stroke,), modified=False, dirty_rect=QRect()
            )
        return _carve_stroke_2d(
            stroke, cap_start, cap_end, radius, canvas_bounds=canvas_bounds
        )

    if isinstance(stroke, StraightLineStroke):
        if stroke.line_width > DEFAULT_STROKE_LINE_WIDTH:
            return _carve_stroke_2d(stroke, cap_start, cap_end, radius)
        effective_radius: float = radius + extra_stroke_half_width(
            stroke.line_width, DEFAULT_STROKE_LINE_WIDTH
        )
        effective_aabb: QRect = _capsule_aabb(cap_start, cap_end, effective_radius)
        if (
            not QRect(stroke.start_point, stroke.end_point)
            .normalized()
            .intersects(effective_aabb)
        ):
            return StrokeSplitResult(
                fragments=(stroke,), modified=False, dirty_rect=QRect()
            )
        kept = subtract_capsule_from_segment(
            stroke.start_point, stroke.end_point, cap_start, cap_end, effective_radius
        )
        if kept is None:
            return StrokeSplitResult(
                fragments=(stroke,), modified=False, dirty_rect=QRect()
            )
        return StrokeSplitResult(
            fragments=tuple(
                StraightLineStroke(
                    start_point=s,
                    end_point=e,
                    line_width=stroke.line_width,
                )
                for s, e in kept
            ),
            modified=True,
            dirty_rect=_segment_dirty_rect(
                stroke.start_point,
                stroke.end_point,
                _crosshair_strip_padding(stroke.line_width),
            ).united(effective_aabb),
        )

    if isinstance(stroke, AxisAlignedRulerStroke):
        if stroke.line_width > DEFAULT_STROKE_LINE_WIDTH:
            return _carve_stroke_2d(stroke, cap_start, cap_end, radius)
        effective_radius = radius + extra_stroke_half_width(
            stroke.line_width, DEFAULT_STROKE_LINE_WIDTH
        )
        effective_aabb = _capsule_aabb(cap_start, cap_end, effective_radius)
        if (
            not QRect(stroke.start_point, stroke.end_point)
            .normalized()
            .intersects(effective_aabb)
        ):
            return StrokeSplitResult(
                fragments=(stroke,), modified=False, dirty_rect=QRect()
            )
        kept = subtract_capsule_from_segment(
            stroke.start_point, stroke.end_point, cap_start, cap_end, effective_radius
        )
        if kept is None:
            return StrokeSplitResult(
                fragments=(stroke,), modified=False, dirty_rect=QRect()
            )
        return StrokeSplitResult(
            fragments=tuple(
                AxisAlignedRulerStroke(
                    start_point=s,
                    end_point=e,
                    is_vertical=stroke.is_vertical,
                    line_width=stroke.line_width,
                )
                for s, e in kept
            ),
            modified=True,
            dirty_rect=_segment_dirty_rect(
                stroke.start_point,
                stroke.end_point,
                _crosshair_strip_padding(stroke.line_width),
            ).united(effective_aabb),
        )

    if isinstance(stroke, CrosshairSegmentStroke):
        if not _bounds_within_base_radius(
            stroke.screen_bounds, cap_start, cap_end, radius
        ):
            return StrokeSplitResult(
                fragments=(stroke,), modified=False, dirty_rect=QRect()
            )
        if stroke.line_width > 2.0 * radius:
            return _carve_stroke_2d(stroke, cap_start, cap_end, radius)
        effective_radius = radius + _extra_crosshair_half_width(stroke.line_width)
        effective_aabb = _capsule_aabb(cap_start, cap_end, effective_radius)
        if (
            not QRect(stroke.start_point, stroke.end_point)
            .normalized()
            .intersects(effective_aabb)
        ):
            return StrokeSplitResult(
                fragments=(stroke,), modified=False, dirty_rect=QRect()
            )
        kept = subtract_capsule_from_segment(
            stroke.start_point, stroke.end_point, cap_start, cap_end, effective_radius
        )
        if kept is None:
            return StrokeSplitResult(
                fragments=(stroke,), modified=False, dirty_rect=QRect()
            )
        dirty: QRect = _segment_dirty_rect(
            stroke.start_point,
            stroke.end_point,
            _crosshair_strip_padding(stroke.line_width),
        ).united(effective_aabb)
        if stroke.screen_bounds is not None:
            dirty = dirty.intersected(stroke.screen_bounds)
        return StrokeSplitResult(
            fragments=tuple(
                CrosshairSegmentStroke(
                    start_point=s,
                    end_point=e,
                    line_width=stroke.line_width,
                    screen_bounds=stroke.screen_bounds,
                )
                for s, e in kept
            ),
            modified=True,
            dirty_rect=dirty,
        )

    if isinstance(stroke, FreehandStroke):
        if stroke.line_width > DEFAULT_STROKE_LINE_WIDTH:
            return _carve_stroke_2d(stroke, cap_start, cap_end, radius)
        return _split_freehand_stroke(stroke, cap_start, cap_end, radius)

    if isinstance(stroke, FullscreenCrosshairStroke):
        if not _bounds_within_base_radius(
            stroke.screen_bounds, cap_start, cap_end, radius
        ):
            return StrokeSplitResult(
                fragments=(stroke,), modified=False, dirty_rect=QRect()
            )
        if stroke.line_width > 2.0 * radius:
            return _carve_stroke_2d(
                stroke,
                cap_start,
                cap_end,
                radius,
                canvas_bounds=canvas_bounds,
            )
        return _split_fullscreen_crosshair(
            stroke,
            cap_start,
            cap_end,
            radius,
            canvas_bounds=canvas_bounds,
        )

    return StrokeSplitResult(fragments=(stroke,), modified=False, dirty_rect=QRect())
