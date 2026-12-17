"""Headless pytest suite for OSPR requiring no GUI or QApplication instance.

Covers:
- 45-degree angle-snapping math
- Axis-aligned ruler measurements (horizontal/vertical, HiDPI, multi-monitor)
- Eraser hit-testing across all stroke types (including full-screen crosshairs)
- Undo/redo stack behavior
- EraseStrokesCommand restoring erased strokes on undo
- Clear All undo/redo behavior
- Crosshair zoom magnifier steps, wheel accumulation, offset clamping, and patch geometry
"""

from __future__ import annotations

import math

import pytest
from PySide6.QtCore import QPoint, QRect, Qt

from ospr.history import (
    AddStrokeCommand,
    ClearAllStrokesCommand,
    EraseStrokesCommand,
    HistoryManager,
    UndoRedoHistory,
)
from ospr.models import (
    AxisAlignedRulerStroke,
    FreehandStroke,
    FullscreenCrosshairStroke,
    StraightLineStroke,
)
from ospr.overlay.screen_drawing_overlay_window import ScreenDrawingOverlayWindow
from ospr.tools.crosshair_magnifier import ZOOM_LEVELS, CrosshairMagnifier
from ospr.tools.eraser_tool import EraserTool
from ospr.tools.fullscreen_crosshair_tool import FullscreenCrosshairTool
from ospr.tools.ruler_tool import RulerMeasurement, RulerTool

# ---------------------------------------------------------------------------
# 1. Angle-Snapping Math
# ---------------------------------------------------------------------------


class TestAngleSnappingMath:
    """Headless tests for ScreenDrawingOverlayWindow.snap_angle_45."""

    def test_zero_length_vector_returns_origin(self) -> None:
        origin = QPoint(125, 240)
        snapped = ScreenDrawingOverlayWindow.snap_angle_45(origin, QPoint(125, 240))
        assert snapped == origin

    @pytest.mark.parametrize(
        ("angle_deg", "expected_snapped_deg"),
        [
            (0.0, 0.0),
            (15.0, 0.0),
            (-15.0, 0.0),
            (30.0, 45.0),
            (45.0, 45.0),
            (60.0, 45.0),
            (80.0, 90.0),
            (90.0, 90.0),
            (105.0, 90.0),
            (125.0, 135.0),
            (135.0, 135.0),
            (150.0, 135.0),
            (170.0, 180.0),
            (180.0, 180.0),
            (-170.0, -180.0),
            (-140.0, -135.0),
            (-135.0, -135.0),
            (-100.0, -90.0),
            (-90.0, -90.0),
            (-80.0, -90.0),
            (-50.0, -45.0),
            (-45.0, -45.0),
            (-30.0, -45.0),
        ],
    )
    def test_snaps_to_nearest_45_degree_ray_preserving_distance(
        self, angle_deg: float, expected_snapped_deg: float
    ) -> None:
        origin = QPoint(400, 300)
        radius = 200.0
        raw_dx = round(radius * math.cos(math.radians(angle_deg)))
        raw_dy = round(radius * math.sin(math.radians(angle_deg)))
        target = QPoint(origin.x() + raw_dx, origin.y() + raw_dy)
        expected_distance = math.hypot(raw_dx, raw_dy)

        snapped = ScreenDrawingOverlayWindow.snap_angle_45(origin, target)

        expected_x = round(
            origin.x() + expected_distance * math.cos(math.radians(expected_snapped_deg))
        )
        expected_y = round(
            origin.y() + expected_distance * math.sin(math.radians(expected_snapped_deg))
        )
        assert snapped == QPoint(expected_x, expected_y)

        snapped_distance = math.hypot(snapped.x() - origin.x(), snapped.y() - origin.y())
        assert abs(snapped_distance - expected_distance) <= 1.0

    def test_snapping_with_negative_multi_monitor_coordinates(self) -> None:
        origin = QPoint(-800, -400)
        # Slightly below horizontal pointing right -> snaps to exact 0 deg
        target = QPoint(-600, -385)
        snapped = ScreenDrawingOverlayWindow.snap_angle_45(origin, target)
        assert snapped.y() == origin.y()
        assert snapped.x() > origin.x()
        expected_dist = math.hypot(200, 15)
        assert snapped.x() == round(origin.x() + expected_dist)


# ---------------------------------------------------------------------------
# 2. Ruler Measurements
# ---------------------------------------------------------------------------


class TestRulerMeasurements:
    """Headless tests for RulerTool measurements, axis constraints, and HiDPI math."""

    def test_horizontal_default_and_mid_drag_vertical_toggle(self) -> None:
        committed: list[AxisAlignedRulerStroke] = []
        tool = RulerTool(on_stroke_committed=committed.append)
        tool.set_display_context(QRect(0, 0, 1920, 1080), device_pixel_ratio=1.0)

        tool.handle_mouse_press(QPoint(100, 200))
        tool.handle_mouse_move(QPoint(450, 520))
        assert not tool.is_vertical
        assert tool.end_position == QPoint(450, 200)

        # Toggle vertical mid-drag via Shift modifier
        tool.set_modifiers(Qt.KeyboardModifier.ShiftModifier)
        assert tool.is_vertical
        assert tool.end_position == QPoint(100, 520)

        # Toggle back to horizontal mid-drag
        tool.set_modifiers(Qt.KeyboardModifier.NoModifier)
        assert not tool.is_vertical
        assert tool.end_position == QPoint(450, 200)

        tool.handle_mouse_release(QPoint(450, 520))
        assert len(committed) == 1
        assert committed[0].is_vertical is False
        assert committed[0].start_point == QPoint(100, 200)
        assert committed[0].end_point == QPoint(450, 200)
        assert committed[0].pixel_distance == 350

    @pytest.mark.parametrize(
        ("bounds", "dpr", "start", "end", "vertical", "expected"),
        [
            # Standard 1080p horizontal left-to-right
            (QRect(0, 0, 1920, 1080), 1.0, QPoint(200, 300), QPoint(700, 350), False, (500, 200, 1220)),
            # 4K at 200% scaling (1920x1080 logical, dpr=2.0) horizontal right-to-left
            (QRect(0, 0, 1920, 1080), 2.0, QPoint(600, 300), QPoint(100, 450), False, (1000, 200, 2640)),
            # 150% scaling vertical bottom-to-top
            (QRect(0, 0, 1920, 1080), 1.5, QPoint(500, 500), QPoint(700, 100), True, (600, 150, 870)),
            # Secondary monitor offset at x=1920, dpr=1.25 horizontal
            (QRect(1920, 0, 1280, 720), 1.25, QPoint(2020, 40), QPoint(2420, 90), False, (500, 125, 975)),
            # Negative left monitor offset at x=-1920, dpr=1.0 vertical
            (QRect(-1920, 0, 1920, 1080), 1.0, QPoint(-1000, 120), QPoint(-800, 620), True, (500, 120, 460)),
        ],
    )
    def test_physical_pixel_measurements_and_edge_sum(
        self,
        bounds: QRect,
        dpr: float,
        start: QPoint,
        end: QPoint,
        vertical: bool,
        expected: tuple[int, int, int],
    ) -> None:
        tool = RulerTool()
        tool.set_display_context(bounds, device_pixel_ratio=dpr)
        tool.set_vertical_mode(vertical)
        tool.handle_mouse_press(start)
        tool.handle_mouse_move(end)

        measurement: RulerMeasurement = tool.compute_measurement()
        expected_len, expected_start_edge, expected_end_edge = expected

        assert measurement.is_vertical is vertical
        assert measurement.device_pixel_ratio == dpr
        assert measurement.length_px == expected_len
        assert measurement.start_edge_px == expected_start_edge
        assert measurement.end_edge_px == expected_end_edge

        logical_span = bounds.height() if vertical else bounds.width()
        assert (
            measurement.start_edge_px + measurement.length_px + measurement.end_edge_px
            == round(logical_span * dpr)
        )

    def test_label_formatting_for_horizontal_and_vertical(self) -> None:
        tool = RulerTool()
        tool.set_display_context(QRect(0, 0, 1000, 800), device_pixel_ratio=1.0)

        tool.handle_mouse_press(QPoint(100, 200))
        tool.handle_mouse_move(QPoint(350, 200))
        assert tool.format_measurement_label() == "Length: 250px  |  Left: 100px  |  Right: 650px"

        tool.set_vertical_mode(True)
        tool.handle_mouse_move(QPoint(350, 500))
        assert tool.format_measurement_label() == "Length: 300px  |  Top: 200px  |  Bottom: 300px"

    def test_out_of_bounds_clamps_edge_distances_to_zero(self) -> None:
        tool = RulerTool()
        tool.set_display_context(QRect(0, 0, 1000, 800), device_pixel_ratio=1.0)
        tool.handle_mouse_press(QPoint(-50, 100))
        tool.handle_mouse_move(QPoint(1100, 100))

        measurement = tool.compute_measurement()
        assert measurement.length_px == 1150
        assert measurement.start_edge_px == 0
        assert measurement.end_edge_px == 0

    def test_zero_length_click_and_cancel_do_not_commit(self) -> None:
        committed: list[AxisAlignedRulerStroke] = []
        tool = RulerTool(on_stroke_committed=committed.append)

        tool.handle_mouse_press(QPoint(100, 100))
        tool.handle_mouse_release(QPoint(100, 100))
        assert committed == []

        tool.handle_mouse_press(QPoint(100, 100))
        tool.handle_mouse_move(QPoint(300, 100))
        tool.cancel()
        assert not tool.is_dragging
        tool.handle_mouse_release(QPoint(300, 100))
        assert committed == []

    def test_axis_aligned_ruler_stroke_pixel_distance(self) -> None:
        horizontal = AxisAlignedRulerStroke(QPoint(400, 50), QPoint(150, 50), is_vertical=False)
        vertical = AxisAlignedRulerStroke(QPoint(50, 120), QPoint(50, 480), is_vertical=True)
        assert horizontal.pixel_distance == 250
        assert vertical.pixel_distance == 360


# ---------------------------------------------------------------------------
# 3. Eraser Hit-Testing (Including Crosshair Strokes)
# ---------------------------------------------------------------------------


class TestEraserHitTesting:
    """Headless tests for Stroke.hit_test across all stroke models and EraserTool."""

    def test_crosshair_hit_test_horizontal_vertical_and_diagonal_miss(self) -> None:
        crosshair = FullscreenCrosshairStroke(center_point=QPoint(400, 300))
        radius = 15.0

        # Exact center
        assert crosshair.hit_test(QPoint(400, 300), radius) is True
        # Far right along horizontal axis (exact boundary)
        assert crosshair.hit_test(QPoint(1800, 315), radius) is True
        # Far left along horizontal axis (inside boundary)
        assert crosshair.hit_test(QPoint(0, 290), radius) is True
        # Far below along vertical axis (exact boundary)
        assert crosshair.hit_test(QPoint(385, 1050), radius) is True
        # Far above along vertical axis (inside boundary)
        assert crosshair.hit_test(QPoint(410, 5), radius) is True

        # Just outside radius from BOTH horizontal and vertical axes
        assert crosshair.hit_test(QPoint(416, 316), radius) is False
        assert crosshair.hit_test(QPoint(0, 0), radius) is False
        assert crosshair.hit_test(QPoint(1800, 1050), radius) is False

    def test_straight_line_hit_test_boundaries_and_degenerate_segment(self) -> None:
        line = StraightLineStroke(start_point=QPoint(100, 100), end_point=QPoint(200, 100))

        # Midpoint and exact perpendicular boundary
        assert line.hit_test(QPoint(150, 100), 10.0) is True
        assert line.hit_test(QPoint(150, 110), 10.0) is True
        assert line.hit_test(QPoint(150, 111), 10.0) is False

        # Beyond endpoint within and outside radius
        assert line.hit_test(QPoint(210, 100), 10.0) is True
        assert line.hit_test(QPoint(211, 100), 10.0) is False

        # Degenerate zero-length segment acts like a point
        dot = StraightLineStroke(start_point=QPoint(50, 50), end_point=QPoint(50, 50))
        assert dot.hit_test(QPoint(53, 54), 5.0) is True  # hypot(3, 4) == 5.0
        assert dot.hit_test(QPoint(54, 54), 5.0) is False  # hypot(4, 4) > 5.0

    def test_ruler_stroke_hit_test_horizontal_and_vertical(self) -> None:
        h_ruler = AxisAlignedRulerStroke(QPoint(50, 100), QPoint(250, 100), is_vertical=False)
        v_ruler = AxisAlignedRulerStroke(QPoint(300, 50), QPoint(300, 250), is_vertical=True)

        assert h_ruler.hit_test(QPoint(120, 108), 10.0) is True
        assert h_ruler.hit_test(QPoint(120, 112), 10.0) is False
        assert v_ruler.hit_test(QPoint(290, 200), 10.0) is True
        assert v_ruler.hit_test(QPoint(289, 200), 10.0) is False

    def test_freehand_stroke_hit_test_multi_segment_and_degenerate(self) -> None:
        polyline = FreehandStroke(
            points=(QPoint(10, 10), QPoint(60, 10), QPoint(60, 80), QPoint(120, 80))
        )
        assert polyline.hit_test(QPoint(35, 18), 10.0) is True
        assert polyline.hit_test(QPoint(68, 45), 10.0) is True
        assert polyline.hit_test(QPoint(125, 80), 10.0) is True
        assert polyline.hit_test(QPoint(10, 80), 10.0) is False

        # Fewer than 2 points never hits
        assert FreehandStroke(points=()).hit_test(QPoint(0, 0), 50.0) is False
        assert FreehandStroke(points=(QPoint(10, 10),)).hit_test(QPoint(10, 10), 50.0) is False

    def test_eraser_tool_click_and_interpolated_drag_including_crosshair(self) -> None:
        history = UndoRedoHistory()
        freehand = FreehandStroke(points=(QPoint(100, 100), QPoint(100, 160)))
        straight = StraightLineStroke(QPoint(220, 100), QPoint(220, 160))
        ruler = AxisAlignedRulerStroke(QPoint(340, 100), QPoint(340, 160), is_vertical=True)
        crosshair = FullscreenCrosshairStroke(QPoint(460, 500))
        far_away = StraightLineStroke(QPoint(900, 900), QPoint(950, 900))

        for stroke in (freehand, straight, ruler, crosshair, far_away):
            history.add_stroke(stroke)

        eraser = EraserTool(history=history, radius=12.0)

        # Single fast horizontal sweep at y=130 jumps from x=50 to x=500,
        # intersecting freehand, straight, ruler, and the crosshair's vertical arm at x=460.
        eraser.handle_mouse_press(QPoint(50, 130))
        eraser.handle_mouse_move(QPoint(500, 130))
        eraser.handle_mouse_release(QPoint(500, 130))

        assert history.strokes == (far_away,)

    def test_eraser_tool_rejects_non_positive_radius(self) -> None:
        history = UndoRedoHistory()
        with pytest.raises(ValueError, match="strictly positive"):
            EraserTool(history=history, radius=0.0)
        with pytest.raises(ValueError, match="strictly positive"):
            EraserTool(history=history, radius=-4.0)


# ---------------------------------------------------------------------------
# 4. Undo/Redo Behavior
# ---------------------------------------------------------------------------


class TestUndoRedoBehavior:
    """Headless tests for UndoRedoHistory and HistoryManager stack semantics."""

    def test_empty_history_undo_redo_are_safe_noops(self) -> None:
        history = UndoRedoHistory()
        assert history.strokes == ()
        assert history.can_undo is False
        assert history.can_redo is False
        assert history.undo_count == 0
        assert history.redo_count == 0
        assert history.undo() is None
        assert history.redo() is None

    def test_multi_step_add_undo_redo_and_redo_stack_invalidation(self) -> None:
        history = UndoRedoHistory()
        s1 = StraightLineStroke(QPoint(0, 0), QPoint(50, 0))
        s2 = AxisAlignedRulerStroke(QPoint(0, 20), QPoint(80, 20))
        s3 = FullscreenCrosshairStroke(QPoint(100, 100))

        history.execute(AddStrokeCommand(history.stroke_list, s1))
        history.execute(AddStrokeCommand(history.stroke_list, s2))
        history.execute(AddStrokeCommand(history.stroke_list, s3))
        assert history.strokes == (s1, s2, s3)
        assert history.undo_count == 3
        assert history.redo_count == 0

        # Undo two steps
        history.undo()
        assert history.strokes == (s1, s2)
        history.undo()
        assert history.strokes == (s1,)
        assert history.undo_count == 1
        assert history.redo_count == 2
        assert history.can_redo is True

        # Redo one step
        history.redo()
        assert history.strokes == (s1, s2)
        assert history.undo_count == 2
        assert history.redo_count == 1

        # Executing a new command invalidates the redo stack
        s4 = FreehandStroke(points=(QPoint(1, 1), QPoint(9, 9)))
        history.add_stroke(s4)
        assert history.can_redo is False
        assert history.redo_count == 0
        assert history.strokes == (s1, s2, s4)

    def test_clear_redo_stack_return_value(self) -> None:
        history = UndoRedoHistory()
        assert history.clear_redo_stack() is False

        history.add_stroke(StraightLineStroke(QPoint(0, 0), QPoint(10, 10)))
        history.undo()
        assert history.can_redo is True
        assert history.clear_redo_stack() is True
        assert history.can_redo is False
        assert history.clear_redo_stack() is False

    def test_history_manager_compatibility_facade(self) -> None:
        manager = HistoryManager()
        s1 = StraightLineStroke(QPoint(1, 2), QPoint(3, 4))
        manager.record_stroke(s1)
        assert manager.strokes == (s1,)
        cleared = manager.clear_all_strokes()
        assert cleared == (s1,)
        assert manager.strokes == ()
        manager.undo()
        assert manager.strokes == (s1,)
        manager.redo()
        assert manager.strokes == ()


# ---------------------------------------------------------------------------
# 5. EraseStrokesCommand Restoring Strokes on Undo
# ---------------------------------------------------------------------------


class TestEraseStrokesCommandUndo:
    """Headless tests verifying EraseStrokesCommand restores strokes in exact z-order."""

    def test_direct_erase_command_restores_non_contiguous_strokes_in_order(self) -> None:
        history = UndoRedoHistory()
        s0 = FreehandStroke(points=(QPoint(0, 0), QPoint(10, 0)))
        s1 = StraightLineStroke(QPoint(0, 20), QPoint(50, 20))
        s2 = FullscreenCrosshairStroke(QPoint(100, 100))
        s3 = AxisAlignedRulerStroke(QPoint(0, 40), QPoint(80, 40))

        for s in (s0, s1, s2, s3):
            history.add_stroke(s)

        cmd = EraseStrokesCommand(history.stroke_list, [s0, s2])
        history.execute(cmd)
        assert history.strokes == (s1, s3)
        assert cmd.erased_strokes == (s0, s2)
        assert cmd.affected_strokes == (s0, s2)

        # Undo restores both erased strokes to their exact original indices
        undone = history.undo()
        assert undone is cmd
        assert history.strokes == (s0, s1, s2, s3)

        # Redo removes them again
        redone = history.redo()
        assert redone is cmd
        assert history.strokes == (s1, s3)

    def test_eraser_tool_batch_erase_undo_restores_z_order_including_crosshair(self) -> None:
        history = UndoRedoHistory()
        s0 = StraightLineStroke(QPoint(20, 50), QPoint(40, 50))
        s1 = StraightLineStroke(QPoint(20, 500), QPoint(40, 500))  # untouched
        s2 = FullscreenCrosshairStroke(QPoint(120, 300))
        s3 = AxisAlignedRulerStroke(QPoint(200, 50), QPoint(240, 50))
        s4 = FreehandStroke(points=(QPoint(300, 500), QPoint(340, 500)))  # untouched

        for s in (s0, s1, s2, s3, s4):
            history.add_stroke(s)

        committed_commands: list[EraseStrokesCommand] = []
        eraser = EraserTool(
            history=history,
            radius=15.0,
            on_command_committed=committed_commands.append,
        )

        # Drag horizontally at y=50, erasing s0, s2 (vertical arm at x=120), and s3
        eraser.handle_mouse_press(QPoint(30, 50))
        eraser.handle_mouse_move(QPoint(220, 50))
        eraser.handle_mouse_release(QPoint(220, 50))

        assert len(committed_commands) == 1
        assert history.strokes == (s1, s4)

        # Single undo restores s0, s2, s3 at their exact original positions
        history.undo()
        assert history.strokes == (s0, s1, s2, s3, s4)

        # Single redo erases them again
        history.redo()
        assert history.strokes == (s1, s4)

    def test_eraser_tool_cancel_mid_drag_preserves_undoability(self) -> None:
        history = UndoRedoHistory()
        crosshair = FullscreenCrosshairStroke(QPoint(100, 100))
        history.add_stroke(crosshair)

        eraser = EraserTool(history=history, radius=15.0)
        eraser.handle_mouse_press(QPoint(100, 100))
        assert history.strokes == ()

        # Cancel mid-gesture (e.g., switching tools or standby) must still commit undo entry
        eraser.cancel()
        assert not eraser.is_erasing
        assert history.can_undo is True

        history.undo()
        assert history.strokes == (crosshair,)


# ---------------------------------------------------------------------------
# 6. Clear All Being Undoable
# ---------------------------------------------------------------------------


class TestClearAllUndoable:
    """Headless tests verifying Clear All is fully undoable and redoable."""

    def test_clear_all_restores_all_stroke_types_on_undo(self) -> None:
        history = UndoRedoHistory()
        strokes = (
            FreehandStroke(points=(QPoint(10, 10), QPoint(30, 30))),
            StraightLineStroke(QPoint(40, 40), QPoint(90, 40)),
            AxisAlignedRulerStroke(QPoint(10, 100), QPoint(210, 100)),
            FullscreenCrosshairStroke(QPoint(320, 240)),
        )
        for stroke in strokes:
            history.add_stroke(stroke)

        clear_cmd = history.clear_all()
        assert isinstance(clear_cmd, ClearAllStrokesCommand)
        assert clear_cmd.cleared_strokes == strokes
        assert history.strokes == ()
        assert history.can_undo is True
        assert history.can_redo is False

        # Undo restores every stroke in exact original order
        history.undo()
        assert history.strokes == strokes
        assert history.can_redo is True

        # Redo clears all again
        history.redo()
        assert history.strokes == ()

        # Undo again, then draw a new stroke -> redo stack is cleared
        history.undo()
        new_stroke = StraightLineStroke(QPoint(0, 0), QPoint(15, 15))
        history.add_stroke(new_stroke)
        assert history.can_redo is False
        assert history.strokes == (*strokes, new_stroke)

    def test_clear_all_on_empty_canvas_is_noop(self) -> None:
        history = UndoRedoHistory()
        assert history.clear_all() is None
        assert history.can_undo is False
        assert history.undo_count == 0


# ---------------------------------------------------------------------------
# 7. Crosshair Zoom Magnifier (Headless Math & State)
# ---------------------------------------------------------------------------


class TestCrosshairMagnifierHeadless:
    """Headless tests for CrosshairMagnifier zoom steps, wheel deltas, and geometry."""

    def test_discrete_zoom_steps_and_clamping_at_boundaries(self) -> None:
        mag = CrosshairMagnifier()
        assert mag.zoom_levels == (1.0, 2.0, 3.0, 4.0, 6.0, 8.0, 12.0, 16.0)
        assert mag.zoom_factor == 1.0
        assert mag.is_active is False

        # Scrolling down at 1.0x stays clamped at 1.0x and clears leftover delta
        assert mag.apply_wheel_delta(-120) is False
        assert mag.zoom_factor == 1.0
        assert mag.pending_wheel_delta == 0

        # Step up through every discrete magnification level
        seen: list[float] = [mag.zoom_factor]
        for _ in range(len(ZOOM_LEVELS) - 1):
            assert mag.apply_wheel_delta(120) is True
            seen.append(mag.zoom_factor)
        assert tuple(seen) == ZOOM_LEVELS
        assert mag.zoom_factor == 16.0
        assert mag.is_active is True

        # Scrolling up at 16.0x clamps cleanly and clears leftover delta so reverse is immediate
        assert mag.apply_wheel_delta(360) is False
        assert mag.zoom_factor == 16.0
        assert mag.pending_wheel_delta == 0

        # Immediate reverse down one step
        assert mag.apply_wheel_delta(-120) is True
        assert mag.zoom_factor == 12.0

        # Step all the way back down to 1.0x
        for _ in range(len(ZOOM_LEVELS) - 2):
            assert mag.apply_wheel_delta(-120) is True
        assert mag.zoom_factor == 1.0
        assert mag.is_active is False

    def test_high_resolution_trackpad_wheel_delta_accumulation(self) -> None:
        mag = CrosshairMagnifier()
        # 40 + 40 = 80 (< 120): no step yet
        assert mag.apply_wheel_delta(40) is False
        assert mag.apply_wheel_delta(40) is False
        assert mag.zoom_factor == 1.0
        assert mag.pending_wheel_delta == 80

        # +40 reaches 120 -> steps to 2.0x with 0 remainder
        assert mag.apply_wheel_delta(40) is True
        assert mag.zoom_factor == 2.0
        assert mag.pending_wheel_delta == 0

        # Single burst of +250 steps twice (3.0x -> 4.0x) with +10 remainder
        assert mag.apply_wheel_delta(250) is True
        assert mag.zoom_factor == 4.0
        assert mag.pending_wheel_delta == 10

        # Zero delta is a safe no-op
        assert mag.apply_wheel_delta(0) is False
        assert mag.zoom_factor == 4.0

    @pytest.mark.parametrize(
        ("zoom_index", "expected_zoom", "expected_source_size", "expected_offset"),
        [
            (1, 2.0, 81, 53),
            (2, 3.0, 55, 40),
            (3, 4.0, 41, 33),
            (4, 6.0, 27, 26),
            (5, 8.0, 21, 24),
            (6, 12.0, 15, 24),
            (7, 16.0, 11, 24),
        ],
    )
    def test_odd_source_patch_and_zero_overlap_clearance(
        self,
        zoom_index: int,
        expected_zoom: float,
        expected_source_size: int,
        expected_offset: int,
    ) -> None:
        mag = CrosshairMagnifier(loupe_size=160)
        mag.set_zoom_index(zoom_index)
        assert mag.zoom_factor == expected_zoom
        assert mag.source_patch_size() == expected_source_size
        assert mag.source_patch_size() % 2 == 1
        assert mag.clearance_offset() == expected_offset

        screen = QRect(0, 0, 1920, 1080)
        # Verify zero overlap between loupe frame and source patch in all 4 quadrants
        for cursor in (
            QPoint(500, 400),  # bottom-right
            QPoint(1880, 400),  # flips left
            QPoint(500, 1050),  # flips up
            QPoint(1880, 1050),  # flips left & up
        ):
            patch = mag.compute_patch_geometry(cursor, screen)
            layout = mag.compute_layout(cursor, screen)
            assert not layout.frame_rect.intersects(patch.requested_local_rect)
            assert screen.contains(layout.frame_rect)
            assert layout.center_pixel_rect.width() == int(expected_zoom)
            assert layout.center_pixel_rect.height() == int(expected_zoom)

    def test_negative_multi_monitor_patch_clamping_and_quadrant_flip(self) -> None:
        mag = CrosshairMagnifier(loupe_size=160)
        mag.set_zoom_index(5)  # 8.0x -> source_size=21, half=10
        left_monitor = QRect(-1920, 0, 1920, 1080)

        # Cursor near top-left corner of negative-offset monitor
        corner_cursor = QPoint(-1918, 2)
        patch = mag.compute_patch_geometry(corner_cursor, left_monitor)
        assert patch.requested_local_rect == QRect(-1928, -8, 21, 21)
        assert patch.clamped_local_rect == QRect(-1920, 0, 13, 13)
        assert patch.capture_screen_rect == QRect(0, 0, 13, 13)

        layout = mag.compute_layout(corner_cursor, left_monitor)
        assert left_monitor.contains(layout.frame_rect)
        assert layout.frame_rect.left() > corner_cursor.x()
        assert layout.frame_rect.top() > corner_cursor.y()
        assert not layout.frame_rect.intersects(patch.requested_local_rect)

        # Cursor near bottom-right corner of negative-offset monitor (right edge is x=0)
        br_cursor = QPoint(-20, 1060)
        br_layout = mag.compute_layout(br_cursor, left_monitor)
        assert left_monitor.contains(br_layout.frame_rect)
        assert br_layout.frame_rect.right() < br_cursor.x()
        assert br_layout.frame_rect.bottom() < br_cursor.y()

    def test_badge_formatting_physical_pixels_and_reset_semantics(self) -> None:
        tool = FullscreenCrosshairTool()
        tool.set_display_context(QRect(1920, 0, 1280, 720), device_pixel_ratio=1.5)
        tool.handle_mouse_move(QPoint(2120, 100))
        tool.magnifier.set_zoom_index(5)  # 8.0x

        badge = tool.magnifier.format_badge_text(
            QPoint(2120, 100),
            tool.screen_bounds,
            tool.device_pixel_ratio,
        )
        assert badge == "8×  (300, 150)"
        assert not tool.loupe_rect().isEmpty()
        assert not tool.loupe_dirty_rect().isEmpty()

        # Null capture marks graceful fallback without requiring QApplication
        patch = tool.magnifier.compute_patch_geometry(QPoint(2120, 100), tool.screen_bounds)
        tool.magnifier.set_captured_pixmap(None, patch)
        assert tool.magnifier.capture_failed is True

        # clear_preview hides preview & discards capture state while preserving zoom_factor
        tool.clear_preview()
        assert tool.cursor_position is None
        assert tool.zoom_factor == 8.0
        assert tool.magnifier.capture_failed is False
        assert tool.loupe_rect().isEmpty()

        # reset_zoom returns to 1.0x
        tool.reset_zoom()
        assert tool.zoom_factor == 1.0
        assert tool.magnifier.is_active is False
