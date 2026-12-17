"""State, geometry, and volatile-RAM pixmap helper for the crosshair zoom magnifier."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from itertools import pairwise

from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QColor, QPixmap

ZOOM_LEVELS: tuple[float, ...] = (1.0, 2.0, 3.0, 4.0, 6.0, 8.0, 12.0, 16.0)
DEFAULT_LOUPE_SIZE: int = 160
DEFAULT_WHEEL_DELTA_PER_STEP: int = 120
DEFAULT_LOUPE_BORDER_WIDTH: int = 2
DEFAULT_LOUPE_BADGE_HEIGHT: int = 24
DEFAULT_LOUPE_SCREEN_MARGIN: int = 8
DEFAULT_LOUPE_BASE_OFFSET: int = 24
DEFAULT_SOURCE_CLEARANCE: int = 12
DEFAULT_GUIDE_GAP_PADDING: int = 2
PIXEL_GRID_MIN_ZOOM: float = 4.0


@dataclass(frozen=True, slots=True)
class MagnifierPatchGeometry:
    """Logical source patch bounds in overlay-local and screen-local coordinates.

    Attributes:
        requested_local_rect: Unclamped odd-sized square centered on the cursor in
            overlay-local logical coordinates.
        clamped_local_rect: Intersection of ``requested_local_rect`` with the active
            screen's overlay-local bounds.
        capture_screen_rect: ``clamped_local_rect`` translated into screen-local
            logical coordinates suitable for ``QScreen.grabWindow(0, x, y, w, h)``.
        source_size: Side length (always odd) of ``requested_local_rect`` in logical px.
        half_size: Integer half-extent ``source_size // 2`` around the cursor pixel.
    """

    requested_local_rect: QRect
    clamped_local_rect: QRect
    capture_screen_rect: QRect
    source_size: int
    half_size: int


@dataclass(frozen=True, slots=True)
class MagnifierLayout:
    """Computed overlay-local rectangles for rendering the offset magnifier loupe.

    Attributes:
        frame_rect: Outer bounding rectangle of the loupe card (viewport + badge + border).
        viewport_rect: Inner square region where magnified pixels are clipped and drawn.
        badge_rect: Compact footer bar inside ``frame_rect`` displaying zoom & coordinates.
        center_pixel_rect: Exact integer-scaled rectangle of the target cursor pixel inside
            ``viewport_rect``.
        patch_origin: Overlay-local top-left position of the scaled ``requested_local_rect``.
        zoom_int: Integer magnification multiplier matching the active zoom step.
    """

    frame_rect: QRect
    viewport_rect: QRect
    badge_rect: QRect
    center_pixel_rect: QRect
    patch_origin: QPoint
    zoom_int: int


@dataclass(frozen=True, slots=True)
class LoupeThemeColors:
    """Color tokens for the magnifier loupe chrome (compatible with ADR 7 theming)."""

    border: QColor = field(default_factory=lambda: QColor(148, 163, 184, 210))
    badge_bg: QColor = field(default_factory=lambda: QColor(17, 24, 39, 235))
    badge_text: QColor = field(default_factory=lambda: QColor(255, 255, 255, 255))
    matte_bg: QColor = field(default_factory=lambda: QColor(24, 24, 28, 255))
    grid_line: QColor = field(default_factory=lambda: QColor(255, 255, 255, 42))
    fallback_text: QColor = field(default_factory=lambda: QColor(203, 213, 225, 235))
    reticle_outer: QColor = field(default_factory=lambda: QColor(15, 23, 42, 235))
    reticle_inner: QColor = field(default_factory=lambda: QColor(192, 132, 252, 250))


class CrosshairMagnifier:
    """Manages discrete crosshair zoom levels, offset placement, and transient captures.

    Privacy invariant: Any captured ``QPixmap`` is held strictly in volatile RAM on this
    instance and discarded immediately on ``clear_capture()`` or ``reset()``. Nothing is
    ever written to disk, logged, serialized, or transmitted.
    """

    def __init__(
        self,
        loupe_size: int = DEFAULT_LOUPE_SIZE,
        zoom_levels: tuple[float, ...] = ZOOM_LEVELS,
        theme_colors: LoupeThemeColors | None = None,
    ) -> None:
        """Initialize the magnifier at ``1.0×`` (inactive, zero overhead).

        Args:
            loupe_size: Logical width and height of the square magnification viewport.
            zoom_levels: Ordered ascending discrete magnification levels starting at ``1.0``.
            theme_colors: Optional color palette for loupe chrome.
        """
        if loupe_size <= 0:
            raise ValueError("loupe_size must be strictly positive")
        if not zoom_levels or zoom_levels[0] != 1.0:
            raise ValueError("zoom_levels must be non-empty and start with 1.0")
        if any(later <= earlier for earlier, later in pairwise(zoom_levels)):
            raise ValueError("zoom_levels must be strictly increasing")

        self._loupe_size: int = loupe_size
        self._zoom_levels: tuple[float, ...] = zoom_levels
        self._zoom_index: int = 0
        self._pending_wheel_delta: int = 0
        self._theme_colors: LoupeThemeColors = (
            theme_colors if theme_colors is not None else LoupeThemeColors()
        )

        # Transient volatile-RAM capture state (always None at 1.0x or when hidden)
        self._captured_pixmap: QPixmap | None = None
        self._captured_patch: MagnifierPatchGeometry | None = None
        self._capture_failed: bool = False

    @property
    def zoom_levels(self) -> tuple[float, ...]:
        """Return the configured ascending discrete magnification levels."""
        return self._zoom_levels

    @property
    def zoom_index(self) -> int:
        """Return the current index into ``zoom_levels``."""
        return self._zoom_index

    @property
    def zoom_factor(self) -> float:
        """Return the active magnification multiplier (``1.0`` when inactive)."""
        return self._zoom_levels[self._zoom_index]

    @property
    def is_active(self) -> bool:
        """Return True whenever magnification is strictly above ``1.0×``."""
        return self.zoom_factor > 1.0

    @property
    def loupe_size(self) -> int:
        """Return the logical side length of the square loupe viewport."""
        return self._loupe_size

    @property
    def pending_wheel_delta(self) -> int:
        """Return the accumulated unconsumed wheel angle delta."""
        return self._pending_wheel_delta

    @property
    def theme_colors(self) -> LoupeThemeColors:
        """Return the active chrome color tokens for the loupe."""
        return self._theme_colors

    @property
    def captured_pixmap(self) -> QPixmap | None:
        """Return the transient captured QPixmap, or None when unavailable/inactive."""
        return self._captured_pixmap

    @property
    def captured_patch(self) -> MagnifierPatchGeometry | None:
        """Return the patch geometry matching ``captured_pixmap``, if any."""
        return self._captured_patch

    @property
    def capture_failed(self) -> bool:
        """Return True when the most recent screen capture returned a null pixmap."""
        return self._capture_failed

    def set_theme_colors(
        self,
        *,
        border: QColor | None = None,
        badge_bg: QColor | None = None,
        badge_text: QColor | None = None,
    ) -> None:
        """Update themed loupe chrome colors (supporting live ADR 7 theme toggles)."""
        current = self._theme_colors
        self._theme_colors = LoupeThemeColors(
            border=border if border is not None else current.border,
            badge_bg=badge_bg if badge_bg is not None else current.badge_bg,
            badge_text=badge_text if badge_text is not None else current.badge_text,
            matte_bg=current.matte_bg,
            grid_line=current.grid_line,
            fallback_text=current.fallback_text,
            reticle_outer=current.reticle_outer,
            reticle_inner=current.reticle_inner,
        )

    def apply_wheel_delta(
        self,
        delta_y: int,
        step_delta: int = DEFAULT_WHEEL_DELTA_PER_STEP,
    ) -> bool:
        """Accumulate vertical wheel angle delta and step magnification discretely.

        Args:
            delta_y: Vertical wheel delta (typically ``QWheelEvent.angleDelta().y()``).
            step_delta: Threshold per discrete zoom step (defaults to ``120``).

        Returns:
            True if ``zoom_index`` changed, False otherwise.
        """
        if delta_y == 0 or step_delta <= 0:
            return False

        self._pending_wheel_delta += delta_y
        previous_index: int = self._zoom_index
        max_index: int = len(self._zoom_levels) - 1

        while self._pending_wheel_delta >= step_delta:
            if self._zoom_index < max_index:
                self._zoom_index += 1
                self._pending_wheel_delta -= step_delta
            else:
                self._pending_wheel_delta = 0
                break

        while self._pending_wheel_delta <= -step_delta:
            if self._zoom_index > 0:
                self._zoom_index -= 1
                self._pending_wheel_delta += step_delta
            else:
                self._pending_wheel_delta = 0
                break

        if not self.is_active:
            self.clear_capture()

        return self._zoom_index != previous_index

    def set_zoom_index(self, index: int) -> None:
        """Set ``zoom_index`` directly (clamped to valid bounds)."""
        max_index: int = len(self._zoom_levels) - 1
        self._zoom_index = max(0, min(index, max_index))
        self._pending_wheel_delta = 0
        if not self.is_active:
            self.clear_capture()

    def set_captured_pixmap(
        self,
        pixmap: QPixmap | None,
        patch: MagnifierPatchGeometry,
    ) -> None:
        """Store a transient volatile-RAM capture, or record graceful fallback if null."""
        if not self.is_active:
            self.clear_capture()
            return

        if pixmap is None or pixmap.isNull():
            self._captured_pixmap = None
            self._captured_patch = patch
            self._capture_failed = True
            return

        self._captured_pixmap = pixmap
        self._captured_patch = patch
        self._capture_failed = False

    def clear_capture(self) -> None:
        """Immediately release the transient captured QPixmap while keeping ``zoom_factor``."""
        self._captured_pixmap = None
        self._captured_patch = None
        self._capture_failed = False

    def reset(self) -> None:
        """Reset zoom to ``1.0×``, clear accumulated wheel delta, and discard any capture."""
        self._zoom_index = 0
        self._pending_wheel_delta = 0
        self.clear_capture()

    def source_patch_size(self, zoom_factor: float | None = None) -> int:
        """Return the odd logical side length of the source patch for ``zoom_factor``."""
        factor: float = self.zoom_factor if zoom_factor is None else zoom_factor
        if factor <= 1.0:
            return 0
        raw_size: int = max(1, math.ceil(self._loupe_size / factor))
        return raw_size if raw_size % 2 == 1 else raw_size + 1

    def clearance_offset(self, zoom_factor: float | None = None) -> int:
        """Return the cursor-to-loupe offset guaranteeing zero source-patch overlap."""
        source_size: int = self.source_patch_size(zoom_factor)
        if source_size <= 0:
            return DEFAULT_LOUPE_BASE_OFFSET
        return max(
            DEFAULT_LOUPE_BASE_OFFSET,
            math.ceil(source_size / 2) + DEFAULT_SOURCE_CLEARANCE,
        )

    def passive_guide_gap_half(self, zoom_factor: float | None = None) -> int:
        """Return half-extent of the clear gap in the passive dotted crosshair lines."""
        source_size: int = self.source_patch_size(zoom_factor)
        if source_size <= 0:
            return 0
        return (source_size // 2) + DEFAULT_GUIDE_GAP_PADDING

    def compute_patch_geometry(
        self,
        cursor: QPoint,
        screen_bounds: QRect,
    ) -> MagnifierPatchGeometry:
        """Compute requested, screen-clamped, and screen-local capture rectangles.

        Args:
            cursor: Cursor position in overlay-local logical coordinates.
            screen_bounds: Active screen bounds in overlay-local logical coordinates.

        Returns:
            ``MagnifierPatchGeometry`` describing the exact patch to grab.
        """
        source_size: int = self.source_patch_size()
        half_size: int = source_size // 2
        if source_size <= 0:
            empty = QRect()
            return MagnifierPatchGeometry(
                requested_local_rect=empty,
                clamped_local_rect=empty,
                capture_screen_rect=empty,
                source_size=0,
                half_size=0,
            )

        requested_local: QRect = QRect(
            cursor.x() - half_size,
            cursor.y() - half_size,
            source_size,
            source_size,
        )
        clamped_local: QRect = requested_local.intersected(screen_bounds)
        if clamped_local.isEmpty():
            capture_screen = QRect()
        else:
            capture_screen = QRect(
                clamped_local.x() - screen_bounds.x(),
                clamped_local.y() - screen_bounds.y(),
                clamped_local.width(),
                clamped_local.height(),
            )

        return MagnifierPatchGeometry(
            requested_local_rect=requested_local,
            clamped_local_rect=clamped_local,
            capture_screen_rect=capture_screen,
            source_size=source_size,
            half_size=half_size,
        )

    def compute_layout(
        self,
        cursor: QPoint,
        screen_bounds: QRect,
    ) -> MagnifierLayout:
        """Compute quadrant-flipped, screen-clamped loupe geometry around ``cursor``."""
        border: int = DEFAULT_LOUPE_BORDER_WIDTH
        badge_height: int = DEFAULT_LOUPE_BADGE_HEIGHT
        margin: int = DEFAULT_LOUPE_SCREEN_MARGIN

        frame_width: int = self._loupe_size + (border * 2)
        frame_height: int = self._loupe_size + badge_height + (border * 2)
        offset: int = self.clearance_offset()

        bounds_left: int = screen_bounds.left()
        bounds_right: int = screen_bounds.left() + screen_bounds.width()
        bounds_top: int = screen_bounds.top()
        bounds_bottom: int = screen_bounds.top() + screen_bounds.height()

        # Default placement: bottom-right of cursor, flipping left/up near edges
        frame_x: int = cursor.x() + offset
        if frame_x + frame_width > bounds_right - margin:
            frame_x = cursor.x() - offset - frame_width

        frame_y: int = cursor.y() + offset
        if frame_y + frame_height > bounds_bottom - margin:
            frame_y = cursor.y() - offset - frame_height

        # Final clamp inside active screen bounds
        min_left: int = bounds_left + margin
        max_left: int = bounds_right - margin - frame_width
        if max_left >= min_left:
            frame_x = max(min_left, min(frame_x, max_left))
        else:
            frame_x = bounds_left

        min_top: int = bounds_top + margin
        max_top: int = bounds_bottom - margin - frame_height
        if max_top >= min_top:
            frame_y = max(min_top, min(frame_y, max_top))
        else:
            frame_y = bounds_top

        frame_rect: QRect = QRect(frame_x, frame_y, frame_width, frame_height)
        viewport_rect: QRect = QRect(
            frame_x + border,
            frame_y + border,
            self._loupe_size,
            self._loupe_size,
        )
        badge_rect: QRect = QRect(
            frame_x + border,
            viewport_rect.y() + viewport_rect.height(),
            self._loupe_size,
            badge_height,
        )

        zoom_int: int = max(1, round(self.zoom_factor))
        source_size: int = self.source_patch_size()
        half_size: int = source_size // 2
        scaled_patch_size: int = source_size * zoom_int
        patch_origin_x: int = (
            viewport_rect.x() + (viewport_rect.width() - scaled_patch_size) // 2
        )
        patch_origin_y: int = (
            viewport_rect.y() + (viewport_rect.height() - scaled_patch_size) // 2
        )
        center_pixel_rect: QRect = QRect(
            patch_origin_x + (half_size * zoom_int),
            patch_origin_y + (half_size * zoom_int),
            zoom_int,
            zoom_int,
        )

        return MagnifierLayout(
            frame_rect=frame_rect,
            viewport_rect=viewport_rect,
            badge_rect=badge_rect,
            center_pixel_rect=center_pixel_rect,
            patch_origin=QPoint(patch_origin_x, patch_origin_y),
            zoom_int=zoom_int,
        )

    def format_badge_text(
        self,
        cursor: QPoint,
        screen_bounds: QRect,
        device_pixel_ratio: float,
    ) -> str:
        """Format the compact zoom & physical-pixel coordinate badge (matching RulerTool)."""
        dpr: float = float(device_pixel_ratio) if device_pixel_ratio > 0.0 else 1.0
        phys_x: int = round((cursor.x() - screen_bounds.left()) * dpr)
        phys_y: int = round((cursor.y() - screen_bounds.top()) * dpr)
        zoom_label: str = (
            f"{int(self.zoom_factor)}×"
            if self.zoom_factor.is_integer()
            else f"{self.zoom_factor:g}×"
        )
        return f"{zoom_label}  ({phys_x}, {phys_y})"
