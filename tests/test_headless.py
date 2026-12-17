"""Headless pytest suite for OSPR requiring no GUI or QApplication instance.

Covers:
- 45-degree angle-snapping math
- Axis-aligned ruler measurements (horizontal/vertical, HiDPI, multi-monitor)
- Eraser hit-testing across all stroke types (including full-screen crosshairs)
- Undo/redo stack behavior
- EraseStrokesCommand restoring erased strokes on undo
- Clear All undo/redo behavior
- Crosshair Ctrl+scroll line scaling, wheel accumulation, hit-testing, and HUD clamping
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
from ospr.tools.eraser_tool import EraserTool
from ospr.tools.fullscreen_crosshair_tool import (
    CROSSHAIR_ZOOM_LEVELS,
    FullscreenCrosshairTool,
)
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
# 7. Crosshair Ctrl+Scroll Line Scaling (Headless Math & State)
# ---------------------------------------------------------------------------


class TestCrosshairLineZoomHeadless:
    """Headless tests for FullscreenCrosshairTool zoom steps, widths, hit-testing, and HUD."""

    def test_discrete_zoom_steps_line_widths_and_clamping(self) -> None:
        tool = FullscreenCrosshairTool()
        expected_widths: tuple[int, ...] = (
            2,
            3,
            4,
            6,
            8,
            12,
            16,
            24,
            32,
            50,
            72,
            100,
            150,
            220,
            320,
            480,
            720,
            1080,
            1600,
            2400,
            3600,
        )
        assert tool.zoom_levels == CROSSHAIR_ZOOM_LEVELS
        assert tool.zoom_factor == 1.0
        assert tool.line_width == 2
        assert tool.is_zoomed is False

        # Scrolling down at 1.0x stays clamped and clears leftover delta
        assert tool.apply_wheel_delta(-120) is False
        assert tool.zoom_factor == 1.0
        assert tool.line_width == 2
        assert tool.pending_wheel_delta == 0

        # Step up through all discrete zoom levels (including 50px up to 3600px full-screen)
        seen_zooms: list[float] = [tool.zoom_factor]
        seen_widths: list[int] = [tool.line_width]
        for _ in range(len(CROSSHAIR_ZOOM_LEVELS) - 1):
            assert tool.apply_wheel_delta(120) is True
            seen_zooms.append(tool.zoom_factor)
            seen_widths.append(tool.line_width)
        assert tuple(seen_zooms) == CROSSHAIR_ZOOM_LEVELS
        assert tuple(seen_widths) == expected_widths
        assert 50 in seen_widths
        assert tool.zoom_factor == 1800.0
        assert tool.line_width == 3600
        assert tool.is_zoomed is True

        # Scrolling up at max clamps cleanly and clears leftover delta so reverse is immediate
        assert tool.apply_wheel_delta(360) is False
        assert tool.zoom_factor == 1800.0
        assert tool.pending_wheel_delta == 0

        # Immediate reverse down one step
        assert tool.apply_wheel_delta(-120) is True
        assert tool.zoom_factor == 1200.0
        assert tool.line_width == 2400

        # Step back down to 1.0x
        for _ in range(len(CROSSHAIR_ZOOM_LEVELS) - 2):
            assert tool.apply_wheel_delta(-120) is True
        assert tool.zoom_factor == 1.0
        assert tool.line_width == 2
        assert tool.is_zoomed is False

    def test_high_resolution_trackpad_wheel_delta_accumulation(self) -> None:
        tool = FullscreenCrosshairTool()
        assert tool.apply_wheel_delta(40) is False
        assert tool.apply_wheel_delta(40) is False
        assert tool.zoom_factor == 1.0
        assert tool.pending_wheel_delta == 80

        assert tool.apply_wheel_delta(40) is True
        assert tool.zoom_factor == 1.5
        assert tool.line_width == 3
        assert tool.pending_wheel_delta == 0

        # Single burst of +250 steps twice (2.0x -> 3.0x) with +10 remainder
        assert tool.apply_wheel_delta(250) is True
        assert tool.zoom_factor == 3.0
        assert tool.line_width == 6
        assert tool.pending_wheel_delta == 10

        # Zero delta is a safe no-op
        assert tool.apply_wheel_delta(0) is False
        assert tool.zoom_factor == 3.0

    def test_committed_stroke_preserves_scaled_line_width_and_hit_testing(self) -> None:
        committed: list[FullscreenCrosshairStroke] = []
        tool = FullscreenCrosshairTool(on_stroke_committed=committed.append)

        # Default 1.0x click stamps 2px crosshair
        tool.handle_mouse_press(QPoint(100, 100))
        assert committed[0].line_width == 2

        # Zoom to 6.0x (12px) and click -> stamps 12px crosshair while keeping zoom active
        tool.set_zoom_index(5)
        assert tool.line_width == 12
        tool.handle_mouse_press(QPoint(400, 300))
        assert committed[1].line_width == 12
        assert tool.line_width == 12

        # Thick 12px crosshair expands effective hit-test radius by (12 - 2)/2 = 5px
        thick = committed[1]
        assert thick.hit_test(QPoint(420, 320), 15.0) is True  # distance 20 <= 15 + 5
        assert thick.hit_test(QPoint(421, 321), 15.0) is False

        # Invalid line_width rejected
        with pytest.raises(ValueError, match="at least 1"):
            FullscreenCrosshairStroke(center_point=QPoint(0, 0), line_width=0)

    def test_strip_padding_hud_badge_clamping_and_reset_semantics(self) -> None:
        tool = FullscreenCrosshairTool()
        left_monitor = QRect(-1920, 0, 1920, 1080)
        tool.set_display_context(left_monitor)
        tool.handle_mouse_move(QPoint(-20, 1060))

        # At 1.0x, no HUD badge is rendered
        assert tool.hud_rect().isEmpty()
        assert tool.hud_dirty_rect().isEmpty()
        assert FullscreenCrosshairTool.strip_padding_for_width(2) == 12

        # At 12.0x (24px), strip padding expands and HUD flips inside negative monitor bounds
        tool.set_zoom_index(7)
        assert tool.line_width == 24
        assert tool.format_zoom_badge() == "12×  (24px)"
        assert tool.current_strip_padding() == 20

        hud = tool.hud_rect()
        assert not hud.isEmpty()
        assert left_monitor.contains(hud)
        assert hud.right() < -20
        assert hud.bottom() < 1060

        # At max 1800x (3600px full-screen), badge widens and stays clamped inside screen bounds
        tool.set_zoom_index(len(CROSSHAIR_ZOOM_LEVELS) - 1)
        assert tool.line_width == 3600
        assert tool.format_zoom_badge() == "1800×  (3600px)"
        assert tool.current_strip_padding() == 1808
        max_hud = tool.hud_rect()
        assert left_monitor.contains(max_hud)
        assert max_hud.width() > hud.width()

        # clear_preview hides preview while preserving zoom_factor
        tool.clear_preview()
        assert tool.cursor_position is None
        assert tool.zoom_factor == 1800.0
        assert tool.hud_rect().isEmpty()

        # reset_zoom returns cleanly to 1.0x (2px)
        tool.reset_zoom()
        assert tool.zoom_factor == 1.0
        assert tool.line_width == 2
