"""Headless pytest suite for OSPR requiring no GUI or QApplication instance.

Covers:
- 45-degree angle-snapping math
- Axis-aligned ruler measurements (horizontal/vertical, HiDPI, multi-monitor)
- Eraser hit-testing across all stroke types (including full-screen crosshairs)
- Undo/redo stack behavior
- EraseStrokesCommand restoring erased strokes on undo
- Clear All undo/redo behavior
- Crosshair Ctrl+scroll line scaling, wheel accumulation, hit-testing, and HUD clamping
- Crosshair opacity conversion, preview alpha scaling, and left-anchored popup geometry (ADR 12)
- Non-destructive marking visibility state, eraser filtering, and F1–F8 bindings (ADR 13)
- Single-screen crosshair bounds validation, hit-test isolation, and bounded dirty rects (ADR 14)
"""

from __future__ import annotations

import ast
import getpass
import importlib
import json
import logging
import math
import os
import plistlib
import socket
import stat
import sys
import tomllib
import types
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest
from pynput import keyboard
from PySide6.QtCore import (
    QPoint,
    QProcessEnvironment,
    QRect,
    QSize,
    QStandardPaths,
    Qt,
)
from PySide6.QtGui import QPainterPath

from ospr import __version__
from ospr.app import main as ospr_main
from ospr.app import parse_cli_args
from ospr.diagnostics import (
    CRASH_LOG_FILENAME,
    LOG_FILENAME,
    MAX_CRASH_LOG_BYTES,
    MAX_LOG_FIELD_CHARS,
    JsonLinesFormatter,
    RedactingFilter,
    build_system_info_text,
    cap_crash_log,
    cleanup_old_logs,
    export_support_bundle,
    get_user_log_dir,
    log_event,
    log_once,
    redact_text,
    reset_log_once_cache,
    setup_diagnostic_logging,
)
from ospr.history import (
    AddStrokeCommand,
    ClearAllStrokesCommand,
    EraseStrokesCommand,
    HistoryManager,
    ReplaceStrokesCommand,
    UndoRedoHistory,
)
from ospr.hotkeys import (
    MOD_ALT,
    MOD_CTRL,
    MOD_META,
    MOD_NONE,
    MOD_SHIFT,
    GlobalHotkeyListener,
    HotkeyBindings,
    HotkeyChord,
    normalize_pynput_base_key,
)
from ospr.models import (
    DEFAULT_STROKE_LINE_WIDTH,
    MAX_STROKE_LINE_WIDTH,
    MIN_STROKE_LINE_WIDTH,
    AxisAlignedRulerStroke,
    CarvedStroke,
    CrosshairSegmentStroke,
    FreehandStroke,
    FullscreenCrosshairStroke,
    StraightLineStroke,
    StrokeStyleKind,
)
from ospr.models.stroke_geometry import (
    subtract_capsule_from_segment,
    subtract_capsule_from_stroke,
)
from ospr.overlay.screen_drawing_overlay_window import (
    MarkingVisibilityState,
    ScreenDrawingOverlayWindow,
)
from ospr.presets import (
    MAX_PRESET_FILE_BYTES,
    MAX_PRESET_POINTS,
    MAX_PRESET_STROKES,
    PRESET_SCHEMA_VERSION,
    CanvasReference,
    Preset,
    PresetManager,
    PresetStore,
    PresetValidationError,
    ToolConfig,
    build_preset_from_canvas,
    format_slot_filename,
    normalize_preset_name,
    validate_slot_index,
)
from ospr.settings import (
    COPYRIGHT_NOTICE,
    DARK_PALETTE,
    DEFAULT_TOOLBAR_SCALE_PERCENT,
    DEPLOYMENT_AND_PLATFORM_TEXT,
    GPL_LEGAL_NOTICE,
    HOME_PAGE_URL,
    LIGHT_PALETTE,
    MAX_SETTINGS_FILE_BYTES,
    MAX_TOOLBAR_SCALE_PERCENT,
    MIN_TOOLBAR_SCALE_PERCENT,
    PRIVACY_CONTACT,
    SETTINGS_BACKUP_SUFFIX,
    SETTINGS_SCHEMA_VERSION,
    SOURCE_REPOSITORY_URL,
    TOOLBAR_METRICS,
    TOOLBAR_SIZE_ALL_OPTIONS,
    TOOLBAR_SIZE_ORDER,
    AppSettings,
    KeybindSettings,
    KeybindValidationError,
    SettingsManager,
    SettingsStore,
    ThemeMode,
    ToolbarSize,
    build_deployment_and_platform_text,
    build_dialog_stylesheet,
    build_drag_handle_stylesheet,
    build_keybind_groups,
    build_privacy_and_pipa_text,
    build_separator_stylesheet,
    build_toolbar_button_stylesheet,
    clamp_toolbar_scale_percent,
    compute_clamped_position,
    compute_initial_toolbar_position,
    compute_toolbar_height,
    compute_toolbar_metrics_for_percent,
    compute_toolbar_width,
    find_conflicting_action,
    format_runtime_summary,
    format_token_label,
    format_toolbar_size_label,
    format_version_label,
    get_theme_palette,
    get_toolbar_metrics,
    get_user_config_dir,
    hotkey_bindings_to_tokens,
    hotkey_value_to_token,
    interpret_qt_key,
    is_toolbar_size_smaller,
    load_license_text,
    load_third_party_notices_text,
    parse_css_color_rgba,
    resolve_effective_custom_scale_percent,
    resolve_effective_toolbar_size,
    token_to_hotkey_value,
    tokens_to_hotkey_bindings,
    toolbar_size_to_percent,
    validate_keybind_token,
)
from ospr.settings.toolbar_size import MIN_BUTTON_SIZE, MIN_HANDLE_HEIGHT
from ospr.toolbar.tool_context_popup import compute_left_anchored_popup_position
from ospr.tools.eraser_tool import DEFAULT_ERASER_RADIUS, EraserTool
from ospr.tools.fullscreen_crosshair_tool import (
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
    SectionEraserTool,
)
from ospr.tools.stroke_size_control import StrokeSizeController
from ospr.version import (
    DEFAULT_BUILD_CHANNEL,
    DEFAULT_BUILD_DATE,
    DEFAULT_BUILD_NUMBER,
    DEFAULT_GIT_COMMIT,
    BuildInfo,
    get_build_info,
)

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
            origin.x()
            + expected_distance * math.cos(math.radians(expected_snapped_deg))
        )
        expected_y = round(
            origin.y()
            + expected_distance * math.sin(math.radians(expected_snapped_deg))
        )
        assert snapped == QPoint(expected_x, expected_y)

        snapped_distance = math.hypot(
            snapped.x() - origin.x(), snapped.y() - origin.y()
        )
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
            (
                QRect(0, 0, 1920, 1080),
                1.0,
                QPoint(200, 300),
                QPoint(700, 350),
                False,
                (500, 200, 1220),
            ),
            # 4K at 200% scaling (1920x1080 logical, dpr=2.0) horizontal right-to-left
            (
                QRect(0, 0, 1920, 1080),
                2.0,
                QPoint(600, 300),
                QPoint(100, 450),
                False,
                (1000, 200, 2640),
            ),
            # 150% scaling vertical bottom-to-top
            (
                QRect(0, 0, 1920, 1080),
                1.5,
                QPoint(500, 500),
                QPoint(700, 100),
                True,
                (600, 150, 870),
            ),
            # Secondary monitor offset at x=1920, dpr=1.25 horizontal
            (
                QRect(1920, 0, 1280, 720),
                1.25,
                QPoint(2020, 40),
                QPoint(2420, 90),
                False,
                (500, 125, 975),
            ),
            # Negative left monitor offset at x=-1920, dpr=1.0 vertical
            (
                QRect(-1920, 0, 1920, 1080),
                1.0,
                QPoint(-1000, 120),
                QPoint(-800, 620),
                True,
                (500, 120, 460),
            ),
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
        assert (
            tool.format_measurement_label()
            == "Length: 250px  |  Left: 100px  |  Right: 650px"
        )

        tool.set_vertical_mode(True)
        tool.handle_mouse_move(QPoint(350, 500))
        assert (
            tool.format_measurement_label()
            == "Length: 300px  |  Top: 200px  |  Bottom: 300px"
        )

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
        horizontal = AxisAlignedRulerStroke(
            QPoint(400, 50), QPoint(150, 50), is_vertical=False
        )
        vertical = AxisAlignedRulerStroke(
            QPoint(50, 120), QPoint(50, 480), is_vertical=True
        )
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
        line = StraightLineStroke(
            start_point=QPoint(100, 100), end_point=QPoint(200, 100)
        )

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
        h_ruler = AxisAlignedRulerStroke(
            QPoint(50, 100), QPoint(250, 100), is_vertical=False
        )
        v_ruler = AxisAlignedRulerStroke(
            QPoint(300, 50), QPoint(300, 250), is_vertical=True
        )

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
        assert (
            FreehandStroke(points=(QPoint(10, 10),)).hit_test(QPoint(10, 10), 50.0)
            is False
        )

    def test_eraser_tool_click_and_interpolated_drag_including_crosshair(self) -> None:
        history = UndoRedoHistory()
        freehand = FreehandStroke(points=(QPoint(100, 100), QPoint(100, 160)))
        straight = StraightLineStroke(QPoint(220, 100), QPoint(220, 160))
        ruler = AxisAlignedRulerStroke(
            QPoint(340, 100), QPoint(340, 160), is_vertical=True
        )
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

    def test_direct_erase_command_restores_non_contiguous_strokes_in_order(
        self,
    ) -> None:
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

    def test_eraser_tool_batch_erase_undo_restores_z_order_including_crosshair(
        self,
    ) -> None:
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


# ---------------------------------------------------------------------------
# 8. Crosshair Opacity & Left-Anchored Popup Geometry (ADR 12)
# ---------------------------------------------------------------------------


class TestCrosshairOpacityAndPopupGeometryHeadless:
    """Headless tests for opacity_percent_to_alpha, preview alpha scaling, and popup placement."""

    @pytest.mark.parametrize(
        ("percent", "max_alpha", "expected"),
        [
            (-25, 255, 0),
            (0, 255, 0),
            (50, 255, 128),
            (86, 255, 219),
            (100, 255, 255),
            (150, 255, 255),
            (86, 150, 129),
            (86, 134, 115),
            (0, 150, 0),
            (100, 150, 150),
        ],
    )
    def test_opacity_percent_to_alpha_clamping_and_scaling(
        self, percent: int, max_alpha: int, expected: int
    ) -> None:
        assert opacity_percent_to_alpha(percent, max_alpha) == expected

    def test_crosshair_tool_preview_alpha_scaling(self) -> None:
        tool = FullscreenCrosshairTool()
        assert tool.opacity_percent == DEFAULT_CROSSHAIR_OPACITY == 86
        assert tool.passive_guide_alpha == 129
        assert tool.scaled_preview_alpha == 115

        tool.set_opacity(0)
        assert tool.opacity_percent == 0
        assert tool.passive_guide_alpha == 0
        assert tool.scaled_preview_alpha == 0

        tool.set_opacity(100)
        assert tool.opacity_percent == 100
        assert tool.passive_guide_alpha == 150
        assert tool.scaled_preview_alpha == 134

        # Out-of-range values clamp cleanly to [0, 100]
        tool.set_opacity(-50)
        assert tool.opacity_percent == 0
        tool.set_opacity(250)
        assert tool.opacity_percent == 100

    def test_popup_left_positioning_right_flip_and_negative_monitor_clamping(
        self,
    ) -> None:
        popup_size = QSize(220, 96)

        # 1. Default right-docked toolbar -> opens cleanly to the LEFT of the toolbar
        primary = QRect(0, 0, 1920, 1080)
        toolbar_right = QRect(1850, 200, 62, 460)
        button_right = QRect(1858, 360, 46, 46)
        pos_left = compute_left_anchored_popup_position(
            button_right, toolbar_right, popup_size, primary
        )
        assert pos_left.x() == toolbar_right.left() - 8 - popup_size.width()
        assert pos_left.y() == (360 + 23) - (96 // 2)
        assert primary.contains(QRect(pos_left, popup_size))

        # 2. Toolbar dragged to far left edge -> flips to the RIGHT of the toolbar
        toolbar_left = QRect(12, 200, 62, 460)
        button_left = QRect(20, 360, 46, 46)
        pos_flipped = compute_left_anchored_popup_position(
            button_left, toolbar_left, popup_size, primary
        )
        assert pos_flipped.x() == toolbar_left.right() + 1 + 8
        assert primary.contains(QRect(pos_flipped, popup_size))

        # 3. Negative-offset left monitor (-1920..0) -> both normal left and flipped right clamp
        left_monitor = QRect(-1920, -200, 1920, 1080)
        toolbar_neg_right = QRect(-100, 100, 62, 460)
        button_neg_right = QRect(-92, 260, 46, 46)
        pos_neg_left = compute_left_anchored_popup_position(
            button_neg_right, toolbar_neg_right, popup_size, left_monitor
        )
        assert pos_neg_left.x() == toolbar_neg_right.left() - 8 - popup_size.width()
        assert left_monitor.contains(QRect(pos_neg_left, popup_size))

        toolbar_neg_far_left = QRect(-1910, -195, 62, 460)
        button_neg_top = QRect(-1902, -190, 46, 46)
        pos_neg_flipped = compute_left_anchored_popup_position(
            button_neg_top, toolbar_neg_far_left, popup_size, left_monitor
        )
        assert pos_neg_flipped.x() == toolbar_neg_far_left.right() + 1 + 8
        assert pos_neg_flipped.y() == left_monitor.top() + 8
        assert left_monitor.contains(QRect(pos_neg_flipped, popup_size))


# ---------------------------------------------------------------------------
# 9. Non-Destructive Marking Visibility, Eraser Skipping & Hotkeys (ADR 13)
# ---------------------------------------------------------------------------


class TestMarkingVisibilityAndBindingsHeadless:
    """Headless tests for MarkingVisibilityState, EraserTool visibility filtering, and F1-F8."""

    def test_visibility_state_all_stroke_types_and_hide_all_mask(self) -> None:
        freehand = FreehandStroke(points=(QPoint(0, 0), QPoint(50, 50)))
        straight = StraightLineStroke(QPoint(10, 10), QPoint(80, 10))
        ruler = AxisAlignedRulerStroke(QPoint(10, 40), QPoint(150, 40))
        crosshair = FullscreenCrosshairStroke(QPoint(200, 200))

        default_state = MarkingVisibilityState()
        for stroke in (freehand, straight, ruler, crosshair):
            assert default_state.is_stroke_visible(stroke) is True

        # Hide Pen hides both Freehand and StraightLine only
        pen_hidden = MarkingVisibilityState(hide_pen=True)
        assert pen_hidden.is_stroke_visible(freehand) is False
        assert pen_hidden.is_stroke_visible(straight) is False
        assert pen_hidden.is_stroke_visible(ruler) is True
        assert pen_hidden.is_stroke_visible(crosshair) is True

        # Hide Rulers hides Ruler only
        ruler_hidden = MarkingVisibilityState(hide_rulers=True)
        assert ruler_hidden.is_stroke_visible(freehand) is True
        assert ruler_hidden.is_stroke_visible(straight) is True
        assert ruler_hidden.is_stroke_visible(ruler) is False
        assert ruler_hidden.is_stroke_visible(crosshair) is True

        # Hide Crosshairs hides Crosshair only
        cross_hidden = MarkingVisibilityState(hide_crosshairs=True)
        assert cross_hidden.is_stroke_visible(freehand) is True
        assert cross_hidden.is_stroke_visible(straight) is True
        assert cross_hidden.is_stroke_visible(ruler) is True
        assert cross_hidden.is_stroke_visible(crosshair) is False

        # Hide All overrides everything while preserving per-category flags
        all_hidden = MarkingVisibilityState(hide_all=True, hide_rulers=True)
        for stroke in (freehand, straight, ruler, crosshair):
            assert all_hidden.is_stroke_visible(stroke) is False

        # unhidden_for_stroke clears hide_all and the matching category only
        after_pen = all_hidden.unhidden_for_stroke(freehand)
        assert after_pen == MarkingVisibilityState(
            hide_all=False,
            hide_pen=False,
            hide_rulers=True,
            hide_crosshairs=False,
        )
        assert after_pen.is_stroke_visible(freehand) is True
        assert after_pen.is_stroke_visible(ruler) is False

    def test_eraser_tool_skips_hidden_strokes(self) -> None:
        history = UndoRedoHistory()
        pen = StraightLineStroke(QPoint(50, 100), QPoint(150, 100))
        ruler = AxisAlignedRulerStroke(QPoint(50, 100), QPoint(150, 100))
        crosshair = FullscreenCrosshairStroke(QPoint(100, 100))
        for stroke in (pen, ruler, crosshair):
            history.add_stroke(stroke)

        state = MarkingVisibilityState(hide_crosshairs=True, hide_rulers=True)
        eraser = EraserTool(
            history=history,
            radius=18.0,
            is_stroke_visible=lambda stroke: state.is_stroke_visible(stroke),
        )
        eraser.handle_mouse_press(QPoint(100, 100))
        eraser.handle_mouse_release(QPoint(100, 100))

        # Only visible pen stroke was erased; hidden ruler and crosshair stay untouched
        assert history.strokes == (ruler, crosshair)

        # With hide_all=True, erasing hits nothing at all
        state = MarkingVisibilityState(hide_all=True)
        eraser.handle_mouse_press(QPoint(100, 100))
        eraser.handle_mouse_release(QPoint(100, 100))
        assert history.strokes == (ruler, crosshair)

    def test_hotkey_bindings_eight_keys_and_uniqueness(self) -> None:
        defaults = HotkeyBindings()
        assert defaults.toggle_drawing == keyboard.Key.f1
        assert defaults.toggle_ruler == keyboard.Key.f2
        assert defaults.clear_all == keyboard.Key.f3
        assert defaults.toggle_crosshair == keyboard.Key.f4
        assert defaults.toggle_hide_all == keyboard.Key.f5
        assert defaults.toggle_hide_pen == keyboard.Key.f6
        assert defaults.toggle_hide_ruler == keyboard.Key.f7
        assert defaults.toggle_hide_crosshair == keyboard.Key.f8

        with pytest.raises(ValueError, match="distinct"):
            HotkeyBindings(
                toggle_hide_all=keyboard.Key.f1,
            )
        with pytest.raises(ValueError, match="distinct"):
            HotkeyBindings(
                toggle_hide_pen=keyboard.Key.f8,
            )


# ---------------------------------------------------------------------------
# 10. Single-Screen Crosshair Bounds (ADR 14)
# ---------------------------------------------------------------------------


class TestSingleScreenCrosshairBoundsHeadless:
    """Headless tests for monitor-confined crosshair hit-testing, validation, and dirty rects."""

    def test_screen_bounds_validation_and_immutability(self) -> None:
        with pytest.raises(ValueError, match="non-empty"):
            FullscreenCrosshairStroke(
                center_point=QPoint(100, 100), screen_bounds=QRect()
            )
        with pytest.raises(ValueError, match="non-empty"):
            FullscreenCrosshairStroke(
                center_point=QPoint(100, 100),
                screen_bounds=QRect(0, 0, 0, 300),
            )
        with pytest.raises(ValueError, match="non-empty"):
            FullscreenCrosshairStroke(
                center_point=QPoint(100, 100),
                screen_bounds=QRect(0, 0, 400, -10),
            )

        mutable_bounds = QRect(0, 0, 400, 300)
        stroke = FullscreenCrosshairStroke(
            center_point=QPoint(200, 150),
            screen_bounds=mutable_bounds,
        )
        mutable_bounds.setWidth(999)
        assert stroke.screen_bounds == QRect(0, 0, 400, 300)

    def test_hit_test_confined_to_owning_monitor_even_at_3600px(self) -> None:
        mon1 = QRect(0, 0, 400, 300)
        mon2 = QRect(400, 0, 400, 300)
        neg_mon = QRect(-1920, 0, 1920, 1080)

        # Standard 2px crosshair on Monitor 1
        thin = FullscreenCrosshairStroke(
            center_point=QPoint(200, 150),
            line_width=2,
            screen_bounds=mon1,
        )
        assert thin.hit_test(QPoint(50, 150), 15.0) is True
        assert thin.hit_test(QPoint(399, 150), 15.0) is True
        # Deep on Monitor 2 along same y=150 -> rejected
        assert thin.hit_test(QPoint(450, 150), 15.0) is False
        assert thin.hit_test(QPoint(mon2.center().x(), 150), 15.0) is False

        # Wide 50px and full-screen 3600px crosshairs on Monitor 1 still reject Monitor 2!
        for wide_px in (50, 3600):
            wide = FullscreenCrosshairStroke(
                center_point=QPoint(350, 150),
                line_width=wide_px,
                screen_bounds=mon1,
            )
            assert wide.hit_test(QPoint(380, 165), 15.0) is True
            # Even though effective_radius for 3600px is ~1814px, Monitor 2 (x=450) is rejected
            assert wide.hit_test(QPoint(450, 150), 15.0) is False

        # Negative-offset left monitor rejects primary monitor coordinates
        neg_wide = FullscreenCrosshairStroke(
            center_point=QPoint(-100, 400),
            line_width=3600,
            screen_bounds=neg_mon,
        )
        assert neg_wide.hit_test(QPoint(-500, 400), 15.0) is True
        assert neg_wide.hit_test(QPoint(100, 400), 15.0) is False

        # Legacy screen_bounds=None preserves unbounded full-canvas behavior
        legacy = FullscreenCrosshairStroke(
            center_point=QPoint(200, 150), screen_bounds=None
        )
        assert legacy.hit_test(QPoint(750, 150), 15.0) is True

    def test_dirty_rects_confined_to_screen_bounds(self) -> None:
        mon1 = QRect(0, 0, 400, 300)
        h_strip, v_strip = FullscreenCrosshairTool.dirty_rects_for_point(
            QPoint(390, 150),
            canvas_width=800,
            canvas_height=300,
            padding=1808,  # 3600px width padding
            screen_bounds=mon1,
        )
        assert mon1.contains(h_strip)
        assert mon1.contains(v_strip)
        assert h_strip.right() <= 399
        assert v_strip.right() <= 399

        # Negative monitor coordinates
        neg_mon = QRect(-1920, 0, 1920, 1080)
        nh, nv = FullscreenCrosshairTool.dirty_rects_for_point(
            QPoint(-50, 500),
            canvas_width=3840,
            canvas_height=1080,
            padding=50,
            screen_bounds=neg_mon,
        )
        assert neg_mon.contains(nh)
        assert neg_mon.contains(nv)

        # Legacy screen_bounds=None spans full canvas width/height
        lh, lv = FullscreenCrosshairTool.dirty_rects_for_point(
            QPoint(200, 150),
            canvas_width=800,
            canvas_height=300,
            padding=12,
        )
        assert lh.width() == 800
        assert lv.height() == 300


# ---------------------------------------------------------------------------
# 11. Partial-Stroke (Section) Radius Eraser & Capsule Splitting (ADR 4)
# ---------------------------------------------------------------------------


class TestPartialStrokeSectionEraserHeadless:
    """Headless tests for vector capsule splitting, ReplaceStrokesCommand, and SectionEraserTool."""

    def test_subtract_capsule_from_segment_two_one_zero_miss_and_outward_rounding(
        self,
    ) -> None:
        # Miss returns None
        assert (
            subtract_capsule_from_segment(
                QPoint(0, 100),
                QPoint(200, 100),
                QPoint(100, 200),
                QPoint(100, 200),
                12.0,
            )
            is None
        )

        # Center circle cut yields 2 fragments strictly outside radius (repeat-click no-op)
        two = subtract_capsule_from_segment(
            QPoint(0, 100), QPoint(200, 100), QPoint(100, 100), QPoint(100, 100), 12.4
        )
        assert two is not None and len(two) == 2
        assert two[0] == (QPoint(0, 100), QPoint(87, 100))
        assert two[1] == (QPoint(113, 100), QPoint(200, 100))
        for seg_start, seg_end in two:
            assert (
                StraightLineStroke(seg_start, seg_end).hit_test(QPoint(100, 100), 12.4)
                is False
            )

        # Exact integer boundary rounds strictly outward so hit_test returns False
        exact = subtract_capsule_from_segment(
            QPoint(0, 100), QPoint(200, 100), QPoint(100, 100), QPoint(100, 100), 12.0
        )
        assert exact == [
            (QPoint(0, 100), QPoint(87, 100)),
            (QPoint(113, 100), QPoint(200, 100)),
        ]

        # Trimming end yields 1 fragment
        one = subtract_capsule_from_segment(
            QPoint(0, 100), QPoint(100, 100), QPoint(100, 100), QPoint(100, 100), 12.0
        )
        assert one == [(QPoint(0, 100), QPoint(87, 100))]

        # Fully covered segment yields 0 fragments
        zero = subtract_capsule_from_segment(
            QPoint(95, 100), QPoint(105, 100), QPoint(100, 100), QPoint(100, 100), 12.0
        )
        assert zero == []

        # Discards < 1 px stub left at boundary
        stub = subtract_capsule_from_segment(
            QPoint(87, 100), QPoint(200, 100), QPoint(100, 100), QPoint(100, 100), 12.0
        )
        assert stub == [(QPoint(113, 100), QPoint(200, 100))]

        # Exact tangent touch nicks cleanly and stays strictly outside radius
        tangent = subtract_capsule_from_segment(
            QPoint(0, 100), QPoint(200, 100), QPoint(100, 112), QPoint(100, 112), 12.0
        )
        assert tangent is not None and len(tangent) == 2
        assert tangent[0] == (QPoint(0, 100), QPoint(99, 100))
        assert tangent[1] == (QPoint(101, 100), QPoint(200, 100))

    def test_fast_drag_capsule_sweep_leaves_no_scalloped_beads(self) -> None:
        # Sweep fast from (50, 80) to (350, 80) parallel to a line at y=86 with radius=12
        # (well within capsule, even though discrete circle stepping would leave gaps on diagonal leaps)
        line = StraightLineStroke(QPoint(0, 86), QPoint(400, 86))
        result = subtract_capsule_from_stroke(
            line, QPoint(50, 80), QPoint(350, 80), 12.0
        )
        assert result.modified is True
        assert len(result.fragments) == 2
        left_frag, right_frag = result.fragments
        assert isinstance(left_frag, StraightLineStroke)
        assert isinstance(right_frag, StraightLineStroke)
        # Entire swept horizontal span [50..350] removed in one clean cut (zero beads inside!)
        assert left_frag.end_point.x() < 50
        assert right_frag.start_point.x() > 350

        # Also sweep diagonally across a vertical line across a 500px jump
        vline = StraightLineStroke(QPoint(200, 0), QPoint(200, 400))
        v_result = subtract_capsule_from_stroke(
            vline, QPoint(0, 0), QPoint(400, 400), 10.0
        )
        assert v_result.modified is True
        assert len(v_result.fragments) == 2

    def test_straight_line_and_ruler_splitting_preserves_axis_and_orientation(
        self,
    ) -> None:
        # Horizontal straight line -> 2 / 1 / 0 fragments
        h_line = StraightLineStroke(QPoint(0, 100), QPoint(200, 100))
        r2 = subtract_capsule_from_stroke(
            h_line, QPoint(100, 100), QPoint(100, 100), 10.0
        )
        assert r2.modified is True
        assert len(r2.fragments) == 2
        assert all(isinstance(f, StraightLineStroke) for f in r2.fragments)

        r1 = subtract_capsule_from_stroke(
            h_line, QPoint(200, 100), QPoint(200, 100), 10.0
        )
        assert r1.modified is True
        assert len(r1.fragments) == 1

        r0 = subtract_capsule_from_stroke(
            h_line, QPoint(100, 100), QPoint(100, 100), 120.0
        )
        assert r0.modified is True
        assert r0.fragments == ()

        # Horizontal ruler keeps locked y and is_vertical=False
        h_ruler = AxisAlignedRulerStroke(
            QPoint(20, 150), QPoint(220, 150), is_vertical=False
        )
        hr = subtract_capsule_from_stroke(
            h_ruler, QPoint(120, 153), QPoint(120, 153), 12.0
        )
        assert hr.modified is True
        assert len(hr.fragments) == 2
        for frag in hr.fragments:
            assert isinstance(frag, AxisAlignedRulerStroke)
            assert frag.is_vertical is False
            assert frag.start_point.y() == 150
            assert frag.end_point.y() == 150
            assert frag.pixel_distance < h_ruler.pixel_distance

        # Vertical ruler keeps locked x and is_vertical=True
        v_ruler = AxisAlignedRulerStroke(
            QPoint(300, 20), QPoint(300, 220), is_vertical=True
        )
        vr = subtract_capsule_from_stroke(
            v_ruler, QPoint(304, 120), QPoint(304, 120), 12.0
        )
        assert vr.modified is True
        assert len(vr.fragments) == 2
        for frag in vr.fragments:
            assert isinstance(frag, AxisAlignedRulerStroke)
            assert frag.is_vertical is True
            assert frag.start_point.x() == 300
            assert frag.end_point.x() == 300

    def test_freehand_multi_cut_sparse_two_point_discard_and_dirty_rect(self) -> None:
        # Multi-point polyline cut twice in one fast vertical sweep across a U-shape
        u_shape = FreehandStroke(
            points=(
                QPoint(50, 50),
                QPoint(250, 50),
                QPoint(250, 150),
                QPoint(50, 150),
            )
        )
        result = subtract_capsule_from_stroke(
            u_shape, QPoint(150, 20), QPoint(150, 180), 12.0
        )
        # Cutting both arms of a U-shape yields 3 fragments: top-left, middle C, bottom-left
        assert result.modified is True
        assert len(result.fragments) == 3
        for frag in result.fragments:
            assert isinstance(frag, FreehandStroke)
            assert len(frag.points) >= 2
            assert not frag.painter_path.isEmpty()
            assert frag.hit_test(QPoint(150, 50), 12.0) is False
            assert frag.hit_test(QPoint(150, 150), 12.0) is False
        # Dirty rect expands to adjacent segment bounds for Bezier safety
        assert result.dirty_rect.contains(QPoint(50, 50))
        assert result.dirty_rect.contains(QPoint(250, 150))

        # Sparse 2-point FreehandStroke splits cleanly into 2 valid >= 2-point strokes
        sparse = FreehandStroke(points=(QPoint(0, 100), QPoint(200, 100)))
        sparse_res = subtract_capsule_from_stroke(
            sparse, QPoint(100, 100), QPoint(100, 100), 12.0
        )
        assert sparse_res.modified is True
        assert len(sparse_res.fragments) == 2
        for frag in sparse_res.fragments:
            assert isinstance(frag, FreehandStroke)
            assert len(frag.points) == 2

        # Short stroke leaving only < 2-point / sub-pixel stub discards degenerate remnants
        tiny = FreehandStroke(points=(QPoint(95, 100), QPoint(105, 100)))
        tiny_res = subtract_capsule_from_stroke(
            tiny, QPoint(100, 100), QPoint(100, 100), 12.0
        )
        assert tiny_res.modified is True
        assert tiny_res.fragments == ()

        # Regression: discarded <1 px left stub on a middle segment must NOT bridge gap
        bridge_check = FreehandStroke(
            points=(QPoint(0, 100), QPoint(87, 100), QPoint(200, 100))
        )
        bridge_res = subtract_capsule_from_stroke(
            bridge_check, QPoint(100, 100), QPoint(100, 100), 12.0
        )
        assert bridge_res.modified is True
        assert len(bridge_res.fragments) == 2
        left_b, right_b = bridge_res.fragments
        assert isinstance(left_b, FreehandStroke)
        assert isinstance(right_b, FreehandStroke)
        assert left_b.points[-1].x() == 87
        assert right_b.points[0].x() == 113

        # Duplicate consecutive points do not yield invalid strokes
        dupes = FreehandStroke(
            points=(QPoint(10, 100), QPoint(10, 100), QPoint(12, 100))
        )
        dupes_res = subtract_capsule_from_stroke(
            dupes, QPoint(12, 100), QPoint(12, 100), 2.0
        )
        assert dupes_res.modified is True
        assert dupes_res.fragments == ()

    def test_crosshair_materialization_reslicing_and_monitor_bounds(self) -> None:
        mon1 = QRect(0, 0, 400, 300)
        crosshair = FullscreenCrosshairStroke(
            center_point=QPoint(200, 150),
            line_width=12,
            screen_bounds=mon1,
        )

        # Hit on Monitor 2 must NOT materialize Monitor 1's crosshair (ADR 14)
        miss_mon2 = subtract_capsule_from_stroke(
            crosshair, QPoint(450, 150), QPoint(450, 150), 12.0
        )
        assert miss_mon2.modified is False
        assert miss_mon2.fragments == (crosshair,)

        # Regression (ADR 14): click just outside right + base_radius (399 + 12 = 411 -> 413)
        # must still reject a wide 3600px crosshair despite capsule AABB margin
        wide_mon1 = FullscreenCrosshairStroke(
            center_point=QPoint(350, 150),
            line_width=3600,
            screen_bounds=mon1,
        )
        miss_edge = subtract_capsule_from_stroke(
            wide_mon1, QPoint(413, 150), QPoint(413, 150), 12.0
        )
        assert miss_edge.modified is False
        assert miss_edge.fragments == (wide_mon1,)

        # Materializing/erasing wide crosshair keeps dirty_rect strictly inside Monitor 1
        hit_wide = subtract_capsule_from_stroke(
            FullscreenCrosshairStroke(
                center_point=QPoint(350, 150),
                line_width=50,
                screen_bounds=mon1,
            ),
            QPoint(390, 150),
            QPoint(390, 150),
            12.0,
        )
        assert hit_wide.modified is True
        assert mon1.contains(hit_wide.dirty_rect)

        # Slicing a wide CrosshairSegmentStroke also keeps dirty_rect strictly inside Monitor 1
        wide_seg = CrosshairSegmentStroke(
            QPoint(0, 150), QPoint(399, 150), line_width=50, screen_bounds=mon1
        )
        hit_seg = subtract_capsule_from_stroke(
            wide_seg, QPoint(390, 150), QPoint(390, 150), 12.0
        )
        assert hit_seg.modified is True
        assert mon1.contains(hit_seg.dirty_rect)

        # Negative or non-finite capsule radius is rejected explicitly
        with pytest.raises(ValueError, match="non-negative"):
            subtract_capsule_from_segment(
                QPoint(0, 0), QPoint(10, 0), QPoint(5, 0), QPoint(5, 0), -2.0
            )
        with pytest.raises(ValueError, match="finite"):
            subtract_capsule_from_stroke(
                wide_seg, QPoint(5, 150), QPoint(5, 150), float("nan")
            )

        # Empty click inside Monitor 1 away from both arms must NOT materialize
        miss_empty = subtract_capsule_from_stroke(
            crosshair, QPoint(50, 50), QPoint(50, 50), 12.0
        )
        assert miss_empty.modified is False
        assert miss_empty.fragments == (crosshair,)

        # Cut right at center intersection -> 4 CrosshairSegmentStroke fragments
        center_cut = subtract_capsule_from_stroke(
            crosshair, QPoint(200, 150), QPoint(200, 150), 12.0
        )
        assert center_cut.modified is True
        assert center_cut.materialized_crosshair is crosshair
        assert len(center_cut.fragments) == 4
        for seg in center_cut.fragments:
            assert isinstance(seg, CrosshairSegmentStroke)
            assert seg.line_width == 12
            assert seg.screen_bounds == mon1
            assert seg.hit_test(QPoint(200, 150), 12.0) is False

        # Re-slicing one emitted segment works directly
        first_seg = center_cut.fragments[0]
        assert isinstance(first_seg, CrosshairSegmentStroke)
        mid = QPoint(
            (first_seg.start_point.x() + first_seg.end_point.x()) // 2,
            (first_seg.start_point.y() + first_seg.end_point.y()) // 2,
        )
        resliced = subtract_capsule_from_stroke(first_seg, mid, mid, 12.0)
        assert resliced.modified is True
        assert len(resliced.fragments) == 2
        assert all(isinstance(s, CrosshairSegmentStroke) for s in resliced.fragments)

        # Legacy unbounded crosshair falls back to canvas_bounds when provided
        legacy = FullscreenCrosshairStroke(center_point=QPoint(100, 100))
        no_bounds = subtract_capsule_from_stroke(
            legacy, QPoint(50, 100), QPoint(50, 100), 12.0, canvas_bounds=None
        )
        assert no_bounds.modified is False
        with_bounds = subtract_capsule_from_stroke(
            legacy,
            QPoint(50, 100),
            QPoint(50, 100),
            12.0,
            canvas_bounds=QRect(0, 0, 500, 400),
        )
        assert with_bounds.modified is True
        assert len(with_bounds.fragments) == 3

        # CrosshairSegmentStroke validation and visibility grouping (ADR 13)
        with pytest.raises(ValueError, match="at least 1"):
            CrosshairSegmentStroke(QPoint(0, 0), QPoint(10, 0), line_width=0)
        with pytest.raises(ValueError, match="non-empty"):
            CrosshairSegmentStroke(QPoint(0, 0), QPoint(10, 0), screen_bounds=QRect())

        seg_sample = CrosshairSegmentStroke(
            QPoint(0, 150), QPoint(100, 150), line_width=2, screen_bounds=mon1
        )
        assert MarkingVisibilityState().is_stroke_visible(seg_sample) is True
        assert (
            MarkingVisibilityState(hide_crosshairs=True).is_stroke_visible(seg_sample)
            is False
        )
        assert (
            MarkingVisibilityState(hide_all=True).is_stroke_visible(seg_sample) is False
        )
        assert (
            MarkingVisibilityState(hide_pen=True, hide_rulers=True).is_stroke_visible(
                seg_sample
            )
            is True
        )
        assert (
            MarkingVisibilityState(hide_all=True, hide_crosshairs=True)
            .unhidden_for_stroke(seg_sample)
            .hide_crosshairs
            is False
        )

    def test_chained_resplit_single_undo_redo_and_mid_drag_cancel(self) -> None:
        history = UndoRedoHistory()
        line = StraightLineStroke(QPoint(0, 100), QPoint(300, 100))
        untouched = AxisAlignedRulerStroke(
            QPoint(0, 300), QPoint(200, 300), is_vertical=False
        )
        history.add_stroke(line)
        history.add_stroke(untouched)

        committed: list[ReplaceStrokesCommand] = []
        redo_cleared: list[bool] = []
        tool = SectionEraserTool(
            history=history,
            radius=10.0,
            on_command_committed=committed.append,
            on_redo_cleared=lambda: redo_cleared.append(True),
        )

        # Populate redo stack to verify first split clears redo once
        extra = StraightLineStroke(QPoint(0, 50), QPoint(50, 50))
        history.add_stroke(extra)
        history.undo()
        assert history.can_redo is True

        # Single drag cuts line at x=80 -> (left, right), then re-splits right at x=200!
        tool.handle_mouse_press(QPoint(80, 100))
        assert len(history.strokes) == 3  # 2 fragments + untouched
        assert history.can_redo is False
        assert redo_cleared == [True]

        # Move off line (y=150) then back onto right fragment at x=200 to chain re-split
        tool.handle_mouse_move(QPoint(80, 150))
        tool.handle_mouse_move(QPoint(200, 150))
        tool.handle_mouse_move(QPoint(200, 100))
        assert len(history.strokes) == 4  # 3 fragments + untouched
        tool.handle_mouse_release(QPoint(200, 100))

        assert len(committed) == 1
        cmd = committed[0]
        assert isinstance(cmd, ReplaceStrokesCommand)
        # Single undo restores original un-split line in exact original z-order
        history.undo()
        assert history.strokes == (line, untouched)
        # Single redo restores all 3 split fragments
        history.redo()
        assert len(history.strokes) == 4
        assert history.strokes[-1] is untouched

        # Mid-drag cancel() commits already-split strokes so undo stays intact
        tool.handle_mouse_press(QPoint(30, 100))
        tool.cancel()
        assert not tool.is_erasing
        assert len(committed) == 2
        history.undo()
        assert len(history.strokes) == 4

    def test_visibility_filtering_radius_validation_wheel_and_alt_right_resize(
        self,
    ) -> None:
        history = UndoRedoHistory()
        pen = StraightLineStroke(QPoint(0, 100), QPoint(200, 100))
        ruler = AxisAlignedRulerStroke(QPoint(0, 100), QPoint(200, 100))
        history.add_stroke(pen)
        history.add_stroke(ruler)

        state = MarkingVisibilityState(hide_rulers=True)
        radius_events: list[float] = []
        tool = SectionEraserTool(
            history=history,
            radius=DEFAULT_SECTION_ERASER_RADIUS,
            on_radius_changed=radius_events.append,
            is_stroke_visible=lambda s: state.is_stroke_visible(s),
        )
        assert tool.radius == DEFAULT_SECTION_ERASER_RADIUS == 12.0

        # Hidden ruler stays intact while visible pen splits
        tool.handle_mouse_press(QPoint(100, 100))
        tool.handle_mouse_release(QPoint(100, 100))
        assert len(history.strokes) == 3
        assert history.strokes[-1] is ruler

        # Radius validation and clamping
        with pytest.raises(ValueError, match="strictly positive"):
            SectionEraserTool(history=history, radius=0.0)
        with pytest.raises(ValueError, match="strictly positive"):
            SectionEraserTool(history=history, radius=-5.0)
        with pytest.raises(ValueError, match="finite"):
            tool.set_radius(float("nan"))
        with pytest.raises(ValueError, match="finite"):
            tool.set_radius(float("inf"))

        assert tool.set_radius(0.5) is True
        assert tool.radius == MIN_SECTION_ERASER_RADIUS == 2.0
        assert tool.set_radius(500.0) is True
        assert tool.radius == MAX_SECTION_ERASER_RADIUS == 200.0
        assert tool.set_radius(200.0) is False

        # Wheel delta accumulation and immediate reverse after clamping
        assert tool.apply_wheel_delta(240) is False
        assert tool.radius == 200.0
        assert tool.pending_wheel_delta == 0
        assert tool.apply_wheel_delta(-60) is False
        assert tool.pending_wheel_delta == -60
        assert tool.apply_wheel_delta(-60) is True
        assert tool.radius == 198.0
        assert tool.pending_wheel_delta == 0

        # Alt + Right-Click drag: enlarge outward, shrink inward, no bounce past center, cancel reverts
        tool.set_radius(30.0)
        tool.begin_radius_resize(QPoint(200, 200))
        assert tool.is_resizing_radius is True
        assert tool.preview_center == QPoint(170, 200)

        # Left-click press during resize must NOT erase
        before_count = len(history.strokes)
        tool.handle_mouse_press(QPoint(100, 100))
        assert len(history.strokes) == before_count

        # Drag outward -> enlarges
        tool.update_radius_resize(QPoint(250, 200))
        assert tool.radius == 80.0
        # Drag inward -> shrinks
        tool.update_radius_resize(QPoint(190, 200))
        assert tool.radius == 20.0
        # Drag past center to the left -> clamps to MIN without bouncing larger
        tool.update_radius_resize(QPoint(120, 200))
        assert tool.radius == MIN_SECTION_ERASER_RADIUS
        # Cancel reverts to starting radius (30.0)
        tool.cancel()
        assert tool.is_resizing_radius is False
        assert tool.radius == 30.0

        # Normal end keeps updated radius
        tool.begin_radius_resize(QPoint(200, 200))
        tool.update_radius_resize(QPoint(230, 200))
        tool.end_radius_resize(QPoint(230, 200))
        assert tool.is_resizing_radius is False
        assert tool.radius == 60.0
        assert len(radius_events) > 0

    def test_whole_stroke_eraser_set_radius_and_default_constant(self) -> None:
        history = UndoRedoHistory()
        eraser = EraserTool(history=history)
        assert eraser.radius == DEFAULT_ERASER_RADIUS == 18.0
        eraser.set_radius(24.5)
        assert eraser.radius == 24.5
        with pytest.raises(ValueError, match="strictly positive"):
            eraser.set_radius(0.0)
        with pytest.raises(ValueError, match="strictly positive"):
            eraser.set_radius(float("nan"))


# ---------------------------------------------------------------------------
# 12. Pen & Ruler Stroke Sizing (ADR 16)
# ---------------------------------------------------------------------------


class TestPenAndRulerStrokeSizingHeadless:
    """Headless tests for line_width models, hit-testing, splitting, and StrokeSizeController."""

    def test_line_width_validation_defensive_copy_and_hit_test_expansion(self) -> None:
        # Invalid line_width rejected on all three models
        for factory in (
            lambda: FreehandStroke(points=(QPoint(0, 0), QPoint(10, 0)), line_width=0),
            lambda: StraightLineStroke(QPoint(0, 0), QPoint(10, 0), line_width=0),
            lambda: AxisAlignedRulerStroke(QPoint(0, 0), QPoint(10, 0), line_width=-1),
        ):
            with pytest.raises(ValueError, match="at least 1"):
                factory()

        # Defensive QPoint copy preserves immutability
        start = QPoint(10, 20)
        end = QPoint(110, 20)
        line = StraightLineStroke(start, end, line_width=23)
        ruler = AxisAlignedRulerStroke(start, end, is_vertical=False, line_width=23)
        start.setX(999)
        assert line.start_point == QPoint(10, 20)
        assert ruler.start_point == QPoint(10, 20)

        # Default 3px width preserves exact search_radius; 23px expands by (23 - 3)/2 = 10px
        thin_line = StraightLineStroke(QPoint(0, 100), QPoint(200, 100))
        assert thin_line.line_width == DEFAULT_STROKE_LINE_WIDTH == 3
        assert thin_line.hit_test(QPoint(100, 110), 10.0) is True
        assert thin_line.hit_test(QPoint(100, 111), 10.0) is False

        assert line.hit_test(QPoint(60, 40), 10.0) is True  # dist 20 <= 10 + 10
        assert line.hit_test(QPoint(60, 41), 10.0) is False
        assert ruler.hit_test(QPoint(60, 40), 10.0) is True
        assert ruler.hit_test(QPoint(60, 41), 10.0) is False

        thick_fh = FreehandStroke(
            points=(QPoint(0, 100), QPoint(200, 100)), line_width=23
        )
        assert thick_fh.hit_test(QPoint(100, 120), 10.0) is True
        assert thick_fh.hit_test(QPoint(100, 121), 10.0) is False

    def test_section_eraser_carves_wide_strokes_at_exact_eraser_radius(
        self,
    ) -> None:
        # 100px wide Pen and Ruler strokes must carve at the ERASER's radius (not 100px!)
        thick_fh = FreehandStroke(
            points=(QPoint(50, 200), QPoint(350, 200)), line_width=100
        )
        thick_line = StraightLineStroke(
            QPoint(50, 200), QPoint(350, 200), line_width=100
        )
        thick_ruler = AxisAlignedRulerStroke(
            QPoint(50, 200), QPoint(350, 200), is_vertical=False, line_width=100
        )

        # 1. Tiny 2px eraser nibbling the top rim (y=151) removes ONLY ~2px, leaving the rest intact
        nibbled = subtract_capsule_from_stroke(
            thick_fh, QPoint(200, 151), QPoint(200, 151), 2.0
        )
        assert nibbled.modified is True
        assert len(nibbled.fragments) == 1
        carved_fh = nibbled.fragments[0]
        assert isinstance(carved_fh, CarvedStroke)
        assert carved_fh.style_kind is StrokeStyleKind.FREEHAND
        assert carved_fh.line_width == 100
        assert carved_fh.hit_test(QPoint(200, 151), 0.0) is False
        assert carved_fh.hit_test(QPoint(200, 156), 0.0) is True
        assert carved_fh.hit_test(QPoint(200, 200), 0.0) is True
        assert carved_fh.hit_test(QPoint(200, 248), 0.0) is True

        # 2. Small (2px) vs large (35px) hole punched in center differs strictly by eraser radius
        small_hole_res = subtract_capsule_from_stroke(
            thick_line, QPoint(200, 200), QPoint(200, 200), 2.0
        )
        assert small_hole_res.modified is True
        assert len(small_hole_res.fragments) == 1
        small_holed = small_hole_res.fragments[0]
        assert isinstance(small_holed, CarvedStroke)
        assert small_holed.style_kind is StrokeStyleKind.STRAIGHT_LINE
        assert small_holed.hit_test(QPoint(200, 200), 0.0) is False
        assert small_holed.hit_test(QPoint(200, 204), 0.0) is True
        assert small_holed.hit_test(QPoint(220, 200), 0.0) is True
        # Clicking strictly inside the already-erased 2px hole is a clean no-op
        noop_inside_hole = subtract_capsule_from_stroke(
            small_holed, QPoint(200, 200), QPoint(200, 200), 1.0
        )
        assert noop_inside_hole.modified is False

        big_hole_res = subtract_capsule_from_stroke(
            thick_line, QPoint(200, 200), QPoint(200, 200), 35.0
        )
        assert big_hole_res.modified is True
        assert len(big_hole_res.fragments) == 1
        big_holed = big_hole_res.fragments[0]
        assert isinstance(big_holed, CarvedStroke)
        assert big_holed.hit_test(QPoint(200, 200), 0.0) is False
        assert big_holed.hit_test(QPoint(200, 225), 0.0) is False
        assert big_holed.hit_test(QPoint(225, 200), 0.0) is False
        assert big_holed.hit_test(QPoint(200, 240), 0.0) is True

        # 3. Sweeping a 2px eraser completely across a 100px ruler splits into 2 islands ~4px apart
        split_ruler = subtract_capsule_from_stroke(
            thick_ruler, QPoint(200, 120), QPoint(200, 280), 2.0
        )
        assert split_ruler.modified is True
        assert len(split_ruler.fragments) == 2
        assert all(
            isinstance(f, CarvedStroke)
            and f.style_kind is StrokeStyleKind.RULER
            and f.line_width == 100
            for f in split_ruler.fragments
        )
        carved_islands = [
            f for f in split_ruler.fragments if isinstance(f, CarvedStroke)
        ]
        assert len(carved_islands) == 2
        left_island, right_island = sorted(
            carved_islands, key=lambda s: s.bounding_rect().left()
        )
        # Gap between islands matches 2px*2 = 4px (NOT 100px!)
        gap_px = (
            right_island.fill_path.boundingRect().left()
            - left_island.fill_path.boundingRect().right()
        )
        assert 3.5 <= gap_px <= 4.5
        # Whole-stroke hit-test targets each island independently
        assert left_island.hit_test(QPoint(100, 200), 5.0) is True
        assert right_island.hit_test(QPoint(100, 200), 5.0) is False

        # 4. MarkingVisibilityState preserves ADR 13 per-category hiding on CarvedStroke
        assert (
            MarkingVisibilityState(hide_pen=True).is_stroke_visible(carved_fh) is False
        )
        assert (
            MarkingVisibilityState(hide_rulers=True).is_stroke_visible(carved_fh)
            is True
        )
        assert (
            MarkingVisibilityState(hide_rulers=True).is_stroke_visible(left_island)
            is False
        )
        assert (
            MarkingVisibilityState(hide_pen=True).is_stroke_visible(left_island) is True
        )
        mon1 = QRect(0, 0, 400, 300)
        carved_xhair = subtract_capsule_from_stroke(
            FullscreenCrosshairStroke(
                QPoint(200, 150), line_width=50, screen_bounds=mon1
            ),
            QPoint(200, 150),
            QPoint(200, 150),
            4.0,
        ).fragments[0]
        assert isinstance(carved_xhair, CarvedStroke)
        assert carved_xhair.style_kind is StrokeStyleKind.CROSSHAIR
        assert (
            MarkingVisibilityState(hide_crosshairs=True).is_stroke_visible(carved_xhair)
            is False
        )
        assert carved_xhair.hit_test(QPoint(420, 150), 12.0) is False

    def test_stroke_size_controller_validation_wheel_and_alt_right_resize(self) -> None:
        changes: list[int] = []
        ctrl = StrokeSizeController(on_width_changed=changes.append)
        assert ctrl.line_width == DEFAULT_STROKE_LINE_WIDTH == 3
        assert ctrl.min_width == MIN_STROKE_LINE_WIDTH == 1
        assert ctrl.max_width == MAX_STROKE_LINE_WIDTH == 100

        with pytest.raises(ValueError, match="strictly positive"):
            ctrl.set_line_width(0)
        with pytest.raises(ValueError, match="strictly positive"):
            ctrl.set_line_width(-4)
        with pytest.raises(ValueError, match="finite"):
            ctrl.set_line_width(float("nan"))

        assert ctrl.set_line_width(250) is True
        assert ctrl.line_width == 100
        assert ctrl.apply_wheel_delta(240) is False
        assert ctrl.pending_wheel_delta == 0
        assert ctrl.apply_wheel_delta(-60) is False
        assert ctrl.pending_wheel_delta == -60
        assert ctrl.apply_wheel_delta(-60) is True
        assert ctrl.line_width == 99

        # Alt + Right-Click rim-anchored resize: outward enlarges, inward shrinks,
        # crossing past center clamps to min_width without bouncing larger, cancel reverts
        ctrl.set_line_width(20)
        ctrl.begin_resize(QPoint(200, 200))
        assert ctrl.is_resizing is True
        assert ctrl.preview_center == QPoint(190, 200)

        ctrl.update_resize(QPoint(220, 200))  # dx=30 -> diameter=60
        assert ctrl.line_width == 60
        ctrl.update_resize(QPoint(198, 200))  # dx=8 -> diameter=16
        assert ctrl.line_width == 16
        ctrl.update_resize(QPoint(150, 200))  # dx=-40 <= 0 -> min_width=1
        assert ctrl.line_width == 1
        assert ctrl.cancel_resize() is True
        assert ctrl.is_resizing is False
        assert ctrl.line_width == 20

        # Normal end keeps resized width
        ctrl.begin_resize(QPoint(200, 200))
        ctrl.update_resize(QPoint(215, 200))  # dx=25 -> diameter=50
        ctrl.end_resize(QPoint(215, 200))
        assert ctrl.is_resizing is False
        assert ctrl.line_width == 50
        assert len(changes) > 0

    def test_ruler_tool_commits_line_width_and_scales_hud_offset(self) -> None:
        committed: list[AxisAlignedRulerStroke] = []
        tool = RulerTool(on_stroke_committed=committed.append, line_width=24)
        tool.set_display_context(QRect(0, 0, 1000, 800), device_pixel_ratio=1.0)
        assert tool.line_width == 24

        # HUD offset scales beyond half-width for wide horizontal and vertical rulers
        assert RulerTool.hud_line_offset_for_width(3, vertical=False) == 24
        assert RulerTool.hud_line_offset_for_width(40, vertical=False) == 36
        assert RulerTool.hud_line_offset_for_width(3, vertical=True) == 16
        assert RulerTool.hud_line_offset_for_width(40, vertical=True) == 32

        # Left-click blocked while resizing
        tool.begin_size_resize(QPoint(200, 200))
        tool.handle_mouse_press(QPoint(50, 50))
        assert tool.is_dragging is False
        tool.update_size_resize(QPoint(220, 200))
        tool.end_size_resize(QPoint(220, 200))

        tool.handle_mouse_press(QPoint(100, 200))
        tool.handle_mouse_release(QPoint(300, 200))
        assert len(committed) == 1
        assert committed[0].line_width == tool.line_width
        assert committed[0].line_width > 24


# ---------------------------------------------------------------------------
# 10. Settings Persistence & Reactive Manager (ADR 5)
# ---------------------------------------------------------------------------


class TestSettingsModelsAndPersistence:
    """Headless unit tests for AppSettings, SettingsStore, and SettingsManager."""

    def test_app_settings_defaults_immutability_and_validation(self) -> None:
        defaults = AppSettings()
        assert defaults.schema_version == SETTINGS_SCHEMA_VERSION == 1
        assert defaults.theme is ThemeMode.DARK
        assert defaults.toolbar_size is ToolbarSize.MEDIUM

        with pytest.raises(AttributeError):
            defaults.theme = ThemeMode.LIGHT  # type: ignore[misc]

        with pytest.raises(TypeError, match="schema_version"):
            AppSettings(schema_version=True)
        with pytest.raises(TypeError, match="schema_version"):
            AppSettings(schema_version="1")  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="schema_version"):
            AppSettings(schema_version=0)
        with pytest.raises(TypeError, match="theme"):
            AppSettings(theme="dark")  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="toolbar_size"):
            AppSettings(toolbar_size="medium")  # type: ignore[arg-type]

    def test_store_lazy_directory_creation_and_atomic_round_trip(
        self, tmp_path: Path
    ) -> None:
        config_dir = tmp_path / "nested" / "OSPR"
        config_path = config_dir / "settings.json"
        store = SettingsStore(config_path=config_path)

        # load() must never create missing directories or files
        loaded_missing = store.load()
        assert loaded_missing == AppSettings()
        assert not config_dir.exists()
        assert not config_path.exists()

        # save() lazily creates the directory, writes formatted JSON atomically,
        # and leaves zero temporary files behind
        custom = AppSettings(theme=ThemeMode.LIGHT, toolbar_size=ToolbarSize.LARGE)
        assert store.save(custom) is True
        assert config_dir.is_dir()
        assert config_path.is_file()
        leftover_temps = list(config_dir.glob("*.tmp"))
        assert leftover_temps == []

        raw_text = config_path.read_text(encoding="utf-8")
        assert json.loads(raw_text) == {
            "schema_version": 1,
            "theme": "light",
            "toolbar_size": "large",
            "custom_toolbar_scale_percent": 100,
            "keybinds": KeybindSettings().to_dict(),
            "diagnostic_logging_enabled": False,
        }
        assert store.load() == custom

    def test_store_ignores_unknown_keys_and_falls_back_per_field(
        self, tmp_path: Path
    ) -> None:
        config_path = tmp_path / "settings.json"
        config_path.write_text(
            json.dumps(
                {
                    "schema_version": 99,
                    "theme": "light",
                    "toolbar_size": "extra_large",
                    "future_unshipped_setting": {"nested": [1, 2, 3]},
                }
            ),
            encoding="utf-8",
        )
        store = SettingsStore(config_path=config_path)
        loaded = store.load()
        assert loaded == AppSettings(
            schema_version=1,
            theme=ThemeMode.LIGHT,
            toolbar_size=ToolbarSize.EXTRA_LARGE,
        )

        # Partial invalid field falls back only for the invalid field
        config_path.write_text(
            json.dumps(
                {
                    "schema_version": False,
                    "theme": "invalid-theme",
                    "toolbar_size": "small",
                }
            ),
            encoding="utf-8",
        )
        partial = store.load()
        assert partial == AppSettings(
            schema_version=1,
            theme=ThemeMode.DARK,
            toolbar_size=ToolbarSize.SMALL,
        )

    def test_store_rejects_oversized_file_beyond_256_kib(self, tmp_path: Path) -> None:
        config_path = tmp_path / "settings.json"
        oversized_payload = (
            '{"theme": "light", "pad": "'
            + ("x" * (MAX_SETTINGS_FILE_BYTES + 128))
            + '"}'
        )
        config_path.write_text(oversized_payload, encoding="utf-8")

        store = SettingsStore(config_path=config_path)
        assert store.load() == AppSettings()
        # Must not clobber or create a backup for oversized files
        assert config_path.stat().st_size > MAX_SETTINGS_FILE_BYTES
        assert not Path(f"{config_path}{SETTINGS_BACKUP_SUFFIX}").exists()

    def test_store_corrupt_json_utf8_and_non_dict_preserve_single_backup(
        self, tmp_path: Path
    ) -> None:
        config_path = tmp_path / "settings.json"
        backup_path = Path(f"{config_path}{SETTINGS_BACKUP_SUFFIX}")
        store = SettingsStore(config_path=config_path)

        # 1. Malformed JSON syntax
        bad_json = b'{"theme": "light", broken'
        config_path.write_bytes(bad_json)
        assert store.load() == AppSettings()
        assert backup_path.is_file()
        assert backup_path.read_bytes() == bad_json

        # 2. Invalid UTF-8 bytes overwrites the single .bak file
        bad_utf8 = b"\xff\xfe\xfd"
        config_path.write_bytes(bad_utf8)
        assert store.load() == AppSettings()
        assert backup_path.read_bytes() == bad_utf8
        assert list(tmp_path.glob("settings.json.bak*")) == [backup_path]

        # 3. Valid JSON that is not an object (e.g., JSON list)
        non_dict = b'["not", "a", "dict"]'
        config_path.write_bytes(non_dict)
        assert store.load() == AppSettings()
        assert backup_path.read_bytes() == non_dict

        # 4. Directory at settings.json path falls back cleanly without crashing
        dir_as_file = tmp_path / "dir_settings.json"
        dir_as_file.mkdir()
        assert SettingsStore(config_path=dir_as_file).load() == AppSettings()

    def test_empty_app_config_location_uses_safe_memory_only_mode(self) -> None:
        with patch.object(QStandardPaths, "writableLocation", return_value=""):
            assert get_user_config_dir() is None
            store = SettingsStore()
            assert store.is_memory_only is True
            assert store.config_path is None
            assert store.config_dir is None
            assert store.load() == AppSettings()
            assert store.save(AppSettings(theme=ThemeMode.LIGHT)) is False

            manager = SettingsManager(store=store)
            emitted: list[AppSettings] = []
            manager.settings_changed.connect(emitted.append)
            updated = manager.update(theme=ThemeMode.LIGHT)
            assert updated.theme is ThemeMode.LIGHT
            assert len(emitted) == 1

    def test_settings_manager_noop_suppression_reset_preserves_presets_and_history(
        self, tmp_path: Path
    ) -> None:
        config_dir = tmp_path / "OSPR"
        config_path = config_dir / "settings.json"
        presets_dir = config_dir / "presets"
        presets_dir.mkdir(parents=True)
        preset_file = presets_dir / "slot_01.ospr.json"
        preset_file.write_text('{"strokes": []}', encoding="utf-8")

        store = SettingsStore(config_path=config_path)
        manager = SettingsManager(store=store)
        history = UndoRedoHistory()
        history.add_stroke(
            StraightLineStroke(start_point=QPoint(10, 10), end_point=QPoint(90, 10))
        )

        emitted: list[AppSettings] = []
        manager.settings_changed.connect(emitted.append)

        # No-op update does not write to disk or emit signal
        assert manager.update() == AppSettings()
        assert manager.update(theme=ThemeMode.DARK) == AppSettings()
        assert not config_path.exists()
        assert emitted == []

        # Actual change persists and emits once
        updated = manager.update(
            theme=ThemeMode.LIGHT,
            toolbar_size=ToolbarSize.SMALL,
        )
        assert updated.theme is ThemeMode.LIGHT
        assert updated.toolbar_size is ToolbarSize.SMALL
        assert config_path.is_file()
        assert len(emitted) == 1

        # Repeating same values suppresses write/signal
        mtime_before = config_path.stat().st_mtime_ns
        assert manager.update(theme=ThemeMode.LIGHT) == updated
        assert len(emitted) == 1
        assert config_path.stat().st_mtime_ns == mtime_before

        # Reset restores defaults, preserves presets/slot_01.ospr.json, and leaves history untouched
        reset = manager.reset_to_defaults()
        assert reset == AppSettings()
        assert len(emitted) == 2
        assert store.load() == AppSettings()
        assert preset_file.is_file()
        assert preset_file.read_text(encoding="utf-8") == '{"strokes": []}'
        assert len(history.strokes) == 1
        assert history.can_undo is True
        assert history.can_redo is False

        # Second reset is a no-op
        assert manager.reset_to_defaults() == AppSettings()
        assert len(emitted) == 2


# ---------------------------------------------------------------------------
# 11. Bundled Legal Resources, Keybinds Reference & Security Posture (ADR 6)
# ---------------------------------------------------------------------------


class TestBundledLegalAssetsAndKeybindsInfo:
    """Headless verification of ADR 6 legal resources, About metadata, and Keybinds."""

    def test_bundled_license_matches_repository_root_byte_for_byte(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        root_license = repo_root / "LICENSE"
        bundled_license = repo_root / "ospr" / "assets" / "legal" / "LICENSE.txt"
        assert bundled_license.is_file()
        if root_license.is_file():
            assert bundled_license.read_bytes() == root_license.read_bytes()

        loaded = load_license_text()
        assert "GNU GENERAL PUBLIC LICENSE" in loaded
        assert "Version 3, 29 June 2007" in loaded

    def test_third_party_notices_and_missing_resource_fallback(self) -> None:
        notices = load_third_party_notices_text()
        assert "PySide6-Essentials" in notices
        assert "shiboken6" in notices
        assert "pynput" in notices
        assert "six" in notices
        assert "MIT License" in notices

        with patch(
            "ospr.settings.about_info.files",
            side_effect=OSError("simulated missing package"),
        ):
            assert "unavailable" in load_license_text().lower()
            assert "unavailable" in load_third_party_notices_text().lower()

    def test_about_metadata_website_link_pipa_and_privacy_safe_runtime(
        self, tmp_path: Path
    ) -> None:
        assert HOME_PAGE_URL == "https://ospr-web.vercel.app/"
        assert SOURCE_REPOSITORY_URL == "https://github.com/PrithviPathania/ospr"
        assert COPYRIGHT_NOTICE
        assert PRIVACY_CONTACT
        assert "ABSOLUTELY NO WARRANTY" in GPL_LEGAL_NOTICE
        assert HOME_PAGE_URL in GPL_LEGAL_NOTICE
        assert SOURCE_REPOSITORY_URL in GPL_LEGAL_NOTICE
        assert "Source Code" in GPL_LEGAL_NOTICE
        assert "Corresponding Source" not in GPL_LEGAL_NOTICE
        assert "UIPI" in DEPLOYMENT_AND_PLATFORM_TEXT
        assert "Accessibility" in DEPLOYMENT_AND_PLATFORM_TEXT
        assert "Wayland" in DEPLOYMENT_AND_PLATFORM_TEXT
        assert "Source Code" in DEPLOYMENT_AND_PLATFORM_TEXT
        assert "Corresponding Source" not in DEPLOYMENT_AND_PLATFORM_TEXT
        assert "⌘" not in DEPLOYMENT_AND_PLATFORM_TEXT

        pipa_text = build_privacy_and_pipa_text(tmp_path)
        assert str(tmp_path) in pipa_text
        assert "strictly offline" in pipa_text.lower()
        assert "F1–F8" in pipa_text
        assert "not constitute formal legal advice" in pipa_text.lower()
        assert PRIVACY_CONTACT in pipa_text

        pipa_memory = build_privacy_and_pipa_text(None)
        assert "memory-only" in pipa_memory.lower()

        assert format_version_label().startswith("v")
        runtime_summary = format_runtime_summary()
        assert "OSPR " in runtime_summary
        assert "GPL-3.0-only" in runtime_summary
        hostname = socket.gethostname()
        username = getpass.getuser()
        if hostname and len(hostname) > 3:
            assert hostname not in runtime_summary
        if username and len(username) > 3:
            assert username not in runtime_summary

    def test_keybind_groups_cover_all_registered_hotkeys_and_controls(self) -> None:
        groups = build_keybind_groups()
        assert [group.title for group in groups] == [
            "Global Hotkeys",
            "Canvas & Tool Controls",
            "Toolbar & Flyout Controls",
        ]

        global_shortcuts = [entry.shortcut for entry in groups[0].entries]
        assert global_shortcuts == ["F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8"]

        all_text = "\n".join(
            f"{entry.shortcut} | {entry.scope} | {entry.action}"
            for group in groups
            for entry in group.entries
        )
        for required_token in (
            "Shift + Left-Drag",
            "Scroll (no Ctrl)",
            "Alt + Right-Drag",
            "Ctrl + Scroll",
            "Right-Click",
            "Escape",
            "Pen Size",
            "Ruler Size",
            "Crosshair Opacity",
            "Section Eraser",
        ):
            assert required_token in all_text

        custom = HotkeyBindings(toggle_drawing=keyboard.Key.f9)
        custom_groups = build_keybind_groups(custom)
        assert custom_groups[0].entries[0].shortcut == "F9"

    def test_settings_package_forbids_disallowed_apis(self) -> None:
        settings_dir = Path(__file__).resolve().parent.parent / "ospr" / "settings"
        forbidden_names = {
            "QSettings",
            "QWebEngineView",
            "winreg",
            "pickle",
            "marshal",
            "yaml",
            "urllib",
            "requests",
            "httpx",
            "socket",
            "subprocess",
            "eval",
            "exec",
        }
        for py_file in settings_dir.glob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        root_mod = alias.name.split(".")[0]
                        assert root_mod not in forbidden_names, (
                            f"Forbidden import {alias.name} in {py_file.name}"
                        )
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        root_mod = node.module.split(".")[0]
                        assert root_mod not in forbidden_names, (
                            f"Forbidden import from {node.module} in {py_file.name}"
                        )
                    for alias in node.names:
                        assert alias.name not in forbidden_names, (
                            f"Forbidden symbol {alias.name} in {py_file.name}"
                        )
                elif isinstance(node, ast.Name):
                    assert node.id not in forbidden_names, (
                        f"Forbidden name {node.id} in {py_file.name}"
                    )


# ---------------------------------------------------------------------------
# 12. Theme Palette, WCAG Contrast, QSS Builders & Toolbar Metrics (ADRs 7 & 8)
# ---------------------------------------------------------------------------


def _composite_rgb(
    fg_css: str,
    bg_rgb: tuple[int, int, int],
) -> tuple[int, int, int]:
    """Composite a CSS/QSS color onto an opaque RGB backdrop."""
    red, green, blue, alpha = parse_css_color_rgba(fg_css)
    ratio = alpha / 255.0
    return (
        round(red * ratio + bg_rgb[0] * (1.0 - ratio)),
        round(green * ratio + bg_rgb[1] * (1.0 - ratio)),
        round(blue * ratio + bg_rgb[2] * (1.0 - ratio)),
    )


def _relative_luminance(rgb: tuple[int, int, int]) -> float:
    """Compute WCAG 2.1 relative luminance for an sRGB triple."""

    def _linearize(channel: int) -> float:
        srgb = channel / 255.0
        return srgb / 12.92 if srgb <= 0.04045 else ((srgb + 0.055) / 1.055) ** 2.4

    red, green, blue = rgb
    return (
        0.2126 * _linearize(red)
        + 0.7152 * _linearize(green)
        + 0.0722 * _linearize(blue)
    )


def _contrast_ratio(
    fg: tuple[int, int, int],
    bg: tuple[int, int, int],
) -> float:
    """Compute WCAG 2.1 contrast ratio between two opaque sRGB triples."""
    lum1 = _relative_luminance(fg)
    lum2 = _relative_luminance(bg)
    lighter = max(lum1, lum2)
    darker = min(lum1, lum2)
    return (lighter + 0.05) / (darker + 0.05)


class TestThemePaletteAndStylesheetsHeadless:
    """Headless tests for ADR 7 ThemePalette, contrast, parsing, and QSS builders."""

    def test_theme_mode_defaults_round_trip_and_color_parser(
        self, tmp_path: Path
    ) -> None:
        assert AppSettings().theme is ThemeMode.DARK
        assert get_theme_palette(ThemeMode.DARK) is DARK_PALETTE
        assert get_theme_palette(ThemeMode.LIGHT) is LIGHT_PALETTE

        with pytest.raises(AttributeError):
            DARK_PALETTE.button_bg = "#000000"  # type: ignore[misc]

        store = SettingsStore(config_path=tmp_path / "settings.json")
        for mode in (ThemeMode.DARK, ThemeMode.LIGHT):
            saved = AppSettings(theme=mode)
            assert store.save(saved) is True
            assert store.load().theme is mode

        assert parse_css_color_rgba("#fff") == (255, 255, 255, 255)
        assert parse_css_color_rgba("#1b365d") == (27, 54, 93, 255)
        assert parse_css_color_rgba("rgb(15, 23, 42)") == (15, 23, 42, 255)
        assert parse_css_color_rgba("rgba(248, 250, 252, 242)") == (248, 250, 252, 242)
        with pytest.raises(ValueError):
            parse_css_color_rgba("rgba(300, 0, 0, 255)")
        with pytest.raises(ValueError):
            parse_css_color_rgba("not-a-color")

    def test_dark_and_light_palettes_satisfy_wcag_aa_contrast(self) -> None:
        for palette, backdrop in (
            (DARK_PALETTE, (15, 23, 42)),
            (LIGHT_PALETTE, (255, 255, 255)),
        ):
            btn_bg = _composite_rgb(palette.button_bg, backdrop)
            btn_fg = _composite_rgb(palette.button_text, btn_bg)
            assert _contrast_ratio(btn_fg, btn_bg) >= 4.5

            checked_bg = _composite_rgb(palette.button_checked_bg, backdrop)
            checked_fg = _composite_rgb(palette.button_checked_text, checked_bg)
            assert _contrast_ratio(checked_fg, checked_bg) >= 4.5

            standby_bg = _composite_rgb(palette.standby_checked_bg, backdrop)
            standby_fg = _composite_rgb(palette.standby_checked_text, standby_bg)
            assert _contrast_ratio(standby_fg, standby_bg) >= 4.5

            hide_bg = _composite_rgb(palette.hide_all_checked_bg, backdrop)
            hide_fg = _composite_rgb(palette.hide_all_checked_text, hide_bg)
            assert _contrast_ratio(hide_fg, hide_bg) >= 4.5

            handle_bg = _composite_rgb(palette.handle_bg, backdrop)
            handle_fg = _composite_rgb(palette.handle_text, handle_bg)
            assert _contrast_ratio(handle_fg, handle_bg) >= 4.5

            dlg_bg = _composite_rgb(palette.dialog_bg, backdrop)
            dlg_card = _composite_rgb(palette.dialog_card_bg, dlg_bg)
            dlg_notice = _composite_rgb(palette.dialog_notice_bg, dlg_bg)
            assert (
                _contrast_ratio(_composite_rgb(palette.dialog_text, dlg_card), dlg_card)
                >= 4.5
            )
            assert (
                _contrast_ratio(
                    _composite_rgb(palette.dialog_text_muted, dlg_card), dlg_card
                )
                >= 4.5
            )
            assert (
                _contrast_ratio(
                    _composite_rgb(palette.dialog_link, dlg_notice), dlg_notice
                )
                >= 4.5
            )
            assert (
                _contrast_ratio(_composite_rgb(palette.logo_tint, dlg_bg), dlg_bg)
                >= 4.5
            )

            warn_bg = _composite_rgb(palette.dialog_warning_bg, dlg_card)
            warn_fg = _composite_rgb(palette.dialog_warning_text, warn_bg)
            assert _contrast_ratio(warn_fg, warn_bg) >= 4.5

            hud_bg = _composite_rgb(palette.hud_bg, backdrop)
            hud_fg = _composite_rgb(palette.hud_text, hud_bg)
            assert _contrast_ratio(hud_fg, hud_bg) >= 4.5

            popup_bg = _composite_rgb(palette.popup_bg, backdrop)
            popup_fg = _composite_rgb(palette.popup_text, popup_bg)
            popup_muted = _composite_rgb(palette.popup_muted_text, popup_bg)
            assert _contrast_ratio(popup_fg, popup_bg) >= 4.5
            assert _contrast_ratio(popup_muted, popup_bg) >= 4.5

        # Light-mode frameless toolbar border must clearly separate from pure white
        light_border_on_white = _composite_rgb(
            LIGHT_PALETTE.button_border, (255, 255, 255)
        )
        assert _contrast_ratio(light_border_on_white, (255, 255, 255)) >= 3.0

    def test_qss_builders_are_distinct_balanced_and_preserve_metrics(self) -> None:
        for size in TOOLBAR_SIZE_ORDER:
            metrics = get_toolbar_metrics(size)
            dark_btn_qss = build_toolbar_button_stylesheet(DARK_PALETTE, metrics)
            light_btn_qss = build_toolbar_button_stylesheet(LIGHT_PALETTE, metrics)
            assert dark_btn_qss != light_btn_qss
            for qss in (dark_btn_qss, light_btn_qss):
                assert qss.count("{") == qss.count("}")
                assert f"border-radius: {metrics.button_border_radius}px;" in qss
                assert f"font-size: {metrics.button_font_size}px;" in qss
                assert "QPushButton#standbyButton:checked" in qss
                assert "QPushButton#hideAllButton:checked" in qss
                assert "QPushButton:checked:hover" in qss

            dark_handle_qss = build_drag_handle_stylesheet(DARK_PALETTE, metrics)
            light_handle_qss = build_drag_handle_stylesheet(LIGHT_PALETTE, metrics)
            assert dark_handle_qss != light_handle_qss
            for qss in (dark_handle_qss, light_handle_qss):
                assert qss.count("{") == qss.count("}")
                assert f"border-radius: {metrics.handle_border_radius}px;" in qss
                assert f"font-size: {metrics.handle_font_size}px;" in qss

        assert build_separator_stylesheet(DARK_PALETTE) != build_separator_stylesheet(
            LIGHT_PALETTE
        )
        dark_dlg = build_dialog_stylesheet(DARK_PALETTE)
        light_dlg = build_dialog_stylesheet(LIGHT_PALETTE)
        assert dark_dlg != light_dlg
        for qss in (dark_dlg, light_dlg):
            assert qss.count("{") == qss.count("}")
            for selector in (
                "QDialog",
                "QTabWidget",
                "QTabBar",
                "QLabel",
                "QPushButton",
                "QPlainTextEdit",
                "QSlider",
                "QCheckBox",
                "QFrame",
                "QScrollBar",
                "QToolTip",
            ):
                assert selector in qss


class TestToolbarSizeMetricsAndClampingHeadless:
    """Headless tests for ADR 8 ToolbarMetrics, clamping, and height step-down."""

    def test_defaults_medium_legacy_parity_and_round_trip(self, tmp_path: Path) -> None:
        assert AppSettings().toolbar_size is ToolbarSize.MEDIUM
        medium = get_toolbar_metrics(ToolbarSize.MEDIUM)
        assert medium.scale == 1.00
        assert medium.button_size == 46
        assert medium.button_font_size == 18
        assert medium.button_icon_size == 28
        assert medium.button_border_radius == 8
        assert medium.handle_height == 18
        assert medium.handle_font_size == 12
        assert medium.handle_icon_size == 16
        assert medium.handle_border_radius == 6
        assert medium.margin == 8
        assert medium.spacing == 6
        assert medium.separator_height == 2

        # Exact ADR 8 table dimensions for 12 buttons + 2 separators (and 9+1 legacy)
        assert compute_toolbar_height(medium, button_count=9, separator_count=1) == 510
        assert (
            compute_toolbar_width(TOOLBAR_METRICS[ToolbarSize.SMALL]),
            compute_toolbar_height(TOOLBAR_METRICS[ToolbarSize.SMALL], 12, 2),
        ) == (46, 492)
        assert (
            compute_toolbar_width(TOOLBAR_METRICS[ToolbarSize.MEDIUM]),
            compute_toolbar_height(TOOLBAR_METRICS[ToolbarSize.MEDIUM], 12, 2),
        ) == (62, 674)
        assert (
            compute_toolbar_width(TOOLBAR_METRICS[ToolbarSize.LARGE]),
            compute_toolbar_height(TOOLBAR_METRICS[ToolbarSize.LARGE], 12, 2),
        ) == (78, 854)
        assert (
            compute_toolbar_width(TOOLBAR_METRICS[ToolbarSize.EXTRA_LARGE]),
            compute_toolbar_height(TOOLBAR_METRICS[ToolbarSize.EXTRA_LARGE], 12, 2),
        ) == (92, 996)

        assert is_toolbar_size_smaller(ToolbarSize.SMALL, ToolbarSize.MEDIUM) is True
        assert is_toolbar_size_smaller(ToolbarSize.LARGE, ToolbarSize.LARGE) is False

        store = SettingsStore(config_path=tmp_path / "settings.json")
        for size in TOOLBAR_SIZE_ORDER:
            assert store.save(AppSettings(toolbar_size=size)) is True
            assert store.load().toolbar_size is size

    def test_resolve_effective_toolbar_size_steps_down_without_dropping_below_small(
        self,
    ) -> None:
        # 12 buttons + 2 separators: SMALL=492, MEDIUM=674, LARGE=854, XL=996
        assert (
            resolve_effective_toolbar_size(
                ToolbarSize.EXTRA_LARGE, 12, 2, available_height=1080, margin=16
            )
            is ToolbarSize.EXTRA_LARGE
        )
        # 720p display (720 - 16 = 704 max): XL and LARGE step down to MEDIUM (674)
        assert (
            resolve_effective_toolbar_size(
                ToolbarSize.EXTRA_LARGE, 12, 2, available_height=720, margin=16
            )
            is ToolbarSize.MEDIUM
        )
        assert (
            resolve_effective_toolbar_size(
                ToolbarSize.LARGE, 12, 2, available_height=720, margin=16
            )
            is ToolbarSize.MEDIUM
        )
        # Never steps UP above requested preference on a tall display
        assert (
            resolve_effective_toolbar_size(
                ToolbarSize.SMALL, 12, 2, available_height=2160, margin=16
            )
            is ToolbarSize.SMALL
        )
        # Tiny screen floors at SMALL (never crashes or returns invalid size)
        assert (
            resolve_effective_toolbar_size(
                ToolbarSize.EXTRA_LARGE, 12, 2, available_height=300, margin=16
            )
            is ToolbarSize.SMALL
        )

    def test_compute_clamped_position_anchors_nearest_edge_and_negative_coords(
        self,
    ) -> None:
        screen = QRect(0, 0, 1920, 1080)

        # Right-docked toolbar expanding from 62x622 to 92x919 grows LEFTWARD
        right_rect = QRect(1920 - 12 - 62, 229, 62, 622)
        new_pos = compute_clamped_position(right_rect, QSize(92, 919), screen, margin=8)
        assert new_pos.x() + 92 == right_rect.left() + right_rect.width()
        assert new_pos.y() >= 8
        assert new_pos.y() + 919 <= 1080 - 8

        # Left-docked toolbar expanding stays anchored to its left edge
        left_rect = QRect(16, 229, 62, 622)
        left_pos = compute_clamped_position(left_rect, QSize(92, 919), screen, margin=8)
        assert left_pos.x() == 16

        # Negative multi-monitor coordinate space clamps strictly inside target monitor
        left_monitor = QRect(-1920, -1080, 1920, 1080)
        offscreen_rect = QRect(-2100, -1200, 62, 622)
        clamped_neg = compute_clamped_position(
            offscreen_rect, QSize(62, 622), left_monitor, margin=8
        )
        assert clamped_neg.x() == -1920 + 8
        assert clamped_neg.y() == -1080 + 8

        # Initial placement respects availableGeometry taskbar inset & negative coords
        init_pos = compute_initial_toolbar_position(
            QSize(62, 622), QRect(-1920, 0, 1920, 1040), margin=12
        )
        assert init_pos.x() == -12 - 62
        assert init_pos.y() == (1040 - 622) // 2

        # Degenerate bounds smaller than widget anchors at bounds top-left safely
        tiny_pos = compute_clamped_position(
            QRect(100, 100, 62, 622), QSize(92, 919), QRect(50, 60, 40, 200), margin=8
        )
        assert tiny_pos == QPoint(50, 60)

    def test_custom_scale_validation_edge_cases_and_monotonic_metrics(
        self, tmp_path: Path
    ) -> None:
        assert MIN_TOOLBAR_SCALE_PERCENT == 50
        assert DEFAULT_TOOLBAR_SCALE_PERCENT == 100
        assert MAX_TOOLBAR_SCALE_PERCENT == 250
        assert TOOLBAR_SIZE_ALL_OPTIONS == (*TOOLBAR_SIZE_ORDER, ToolbarSize.CUSTOM)

        # AppSettings validates type and bounds strictly
        with pytest.raises(TypeError, match="custom_toolbar_scale_percent"):
            AppSettings(custom_toolbar_scale_percent=True)
        with pytest.raises(TypeError, match="custom_toolbar_scale_percent"):
            AppSettings(custom_toolbar_scale_percent="120")  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="custom_toolbar_scale_percent"):
            AppSettings(custom_toolbar_scale_percent=49)
        with pytest.raises(ValueError, match="custom_toolbar_scale_percent"):
            AppSettings(custom_toolbar_scale_percent=251)

        # Legacy JSON missing custom_toolbar_scale_percent defaults cleanly to 100;
        # corrupt / out-of-range JSON values clamp or fall back safely.
        store = SettingsStore(config_path=tmp_path / "settings.json")
        assert store.config_path is not None
        store.config_path.write_text(
            json.dumps({"schema_version": 1, "theme": "dark", "toolbar_size": "large"}),
            encoding="utf-8",
        )
        assert store.load().custom_toolbar_scale_percent == 100

        store.config_path.write_text(
            json.dumps({"toolbar_size": "custom", "custom_toolbar_scale_percent": 999}),
            encoding="utf-8",
        )
        assert store.load().custom_toolbar_scale_percent == 250

        store.config_path.write_text(
            json.dumps({"toolbar_size": "custom", "custom_toolbar_scale_percent": -20}),
            encoding="utf-8",
        )
        assert store.load().custom_toolbar_scale_percent == 50

        store.config_path.write_text(
            json.dumps(
                {"toolbar_size": "custom", "custom_toolbar_scale_percent": True}
            ),
            encoding="utf-8",
        )
        assert store.load().custom_toolbar_scale_percent == 100

        custom = AppSettings(
            toolbar_size=ToolbarSize.CUSTOM,
            custom_toolbar_scale_percent=185,
        )
        assert store.save(custom) is True
        assert store.load() == custom

        assert clamp_toolbar_scale_percent(10) == 50
        assert clamp_toolbar_scale_percent(999) == 250
        with pytest.raises(ValueError):
            clamp_toolbar_scale_percent(float("nan"))
        with pytest.raises(ValueError):
            clamp_toolbar_scale_percent(float("inf"))

        # Exact preset parity at 75/100/125/150
        for preset, pct in (
            (ToolbarSize.SMALL, 75),
            (ToolbarSize.MEDIUM, 100),
            (ToolbarSize.LARGE, 125),
            (ToolbarSize.EXTRA_LARGE, 150),
        ):
            assert compute_toolbar_metrics_for_percent(pct) == TOOLBAR_METRICS[preset]
            assert toolbar_size_to_percent(preset) == pct
        assert format_toolbar_size_label(ToolbarSize.CUSTOM, 185) == "Custom (185%)"

        # Invariants hold across EVERY integer percent from 50% to 250%
        previous_button_size = 0
        for pct in range(MIN_TOOLBAR_SCALE_PERCENT, MAX_TOOLBAR_SCALE_PERCENT + 1):
            m = compute_toolbar_metrics_for_percent(pct)
            assert m.button_size >= MIN_BUTTON_SIZE
            assert m.button_size >= previous_button_size
            assert 14 <= m.button_icon_size <= m.button_size - 6
            assert m.handle_height >= MIN_HANDLE_HEIGHT
            assert 8 <= m.handle_icon_size <= m.handle_height - 2
            assert m.button_border_radius <= m.button_size // 3
            assert m.handle_border_radius <= m.handle_height // 2
            assert 1 <= m.separator_height <= 4
            previous_button_size = m.button_size

    def test_resolve_effective_custom_scale_smooth_height_and_width_clamping(
        self,
    ) -> None:
        # 1080p logical height smoothly caps 250% down to the largest fitting percent
        eff_1080 = resolve_effective_custom_scale_percent(
            250, button_count=11, separator_count=2, available_height=1080, margin=16
        )
        assert 150 < eff_1080 < 250
        assert (
            compute_toolbar_height(compute_toolbar_metrics_for_percent(eff_1080), 11, 2)
            <= 1080 - 16
        )
        assert (
            compute_toolbar_height(
                compute_toolbar_metrics_for_percent(eff_1080 + 1), 11, 2
            )
            > 1080 - 16
        )

        # Narrow display width also clamps custom scale cleanly
        eff_narrow = resolve_effective_custom_scale_percent(
            250,
            button_count=11,
            separator_count=2,
            available_height=2160,
            available_width=90,
            margin=16,
        )
        assert (
            compute_toolbar_width(compute_toolbar_metrics_for_percent(eff_narrow))
            <= 90 - 16
        )

        # Never steps up above requested, and floors at 50% on tiny screens
        assert (
            resolve_effective_custom_scale_percent(
                62, button_count=11, separator_count=2, available_height=2160
            )
            == 62
        )
        assert (
            resolve_effective_custom_scale_percent(
                250, button_count=11, separator_count=2, available_height=200
            )
            == 50
        )


# ---------------------------------------------------------------------------
# 13. Configurable Global Keybinds Codec, Fallback & Thread Safety (ADR 17)
# ---------------------------------------------------------------------------


class TestKeybindCodecAndSettingsHeadless:
    """Headless unit tests for ADR 17 codec, allowlist, fallbacks, and listener."""

    def test_function_key_and_chord_round_trip(self) -> None:
        for index in range(1, 21):
            token = f"f{index}"
            assert validate_keybind_token(token.upper()) == token
            value = token_to_hotkey_value(token)
            assert isinstance(value, keyboard.Key)
            assert hotkey_value_to_token(value) == token
            assert format_token_label(token) == f"F{index}"

        for raw_token, expected_canonical, expected_label in (
            ("CTRL+ALT+D", "ctrl+alt+d", "Ctrl+Alt+D"),
            ("shift+ctrl+f1", "ctrl+shift+f1", "Ctrl+Shift+F1"),
            ("cmd+shift+9", "meta+shift+9", "Meta+Shift+9"),
            ("option+x", "alt+x", "Alt+X"),
        ):
            canonical = validate_keybind_token(raw_token)
            assert canonical == expected_canonical
            assert format_token_label(canonical) == expected_label
            chord = token_to_hotkey_value(canonical)
            assert isinstance(chord, HotkeyChord)
            assert hotkey_value_to_token(chord) == canonical

        settings = KeybindSettings(
            toggle_drawing="ctrl+alt+d",
            toggle_ruler="f12",
            toggle_hide_pen="ctrl+shift+f6",
        )
        bindings = settings.to_hotkey_bindings()
        assert hotkey_bindings_to_tokens(bindings) == settings.as_token_dict()
        assert tokens_to_hotkey_bindings(settings.as_token_dict()) == bindings

    @pytest.mark.parametrize(
        "disallowed",
        [
            "",
            "   ",
            "a",
            "z",
            "0",
            "9",
            ";",
            "space",
            "tab",
            "enter",
            "return",
            "backspace",
            "delete",
            "escape",
            "esc",
            "shift+a",
            "shift+f1",
            "alt+f4",
            "meta+q",
            "cmd+q",
            "ctrl+alt+delete",
            "ctrl+alt+del",
            "alt+tab",
            "meta+tab",
            "ctrl+z",
            "ctrl+y",
            "meta+z",
            "meta+y",
            "ctrl+escape",
            "ctrl+space",
            "ctrl+tab",
            "ctrl++a",
            "hyper+a",
            "ctrl+ctrl+a",
            "f0",
            "f21",
        ],
    )
    def test_allowlist_rejects_disallowed_or_reserved_tokens(
        self, disallowed: str
    ) -> None:
        with pytest.raises(KeybindValidationError):
            validate_keybind_token(disallowed)

    def test_interpret_qt_key_handles_darwin_swap_and_special_keys(self) -> None:
        ctrl = int(Qt.KeyboardModifier.ControlModifier.value)
        meta = int(Qt.KeyboardModifier.MetaModifier.value)
        alt = int(Qt.KeyboardModifier.AltModifier.value)
        shift = int(Qt.KeyboardModifier.ShiftModifier.value)

        # Bare Escape cancels capture; Escape with modifier errors
        assert interpret_qt_key(int(Qt.Key.Key_Escape.value), 0).status == "cancel"
        assert interpret_qt_key(int(Qt.Key.Key_Escape.value), ctrl).status == "error"

        # Pure modifier keys stay in modifier_only mode
        assert (
            interpret_qt_key(int(Qt.Key.Key_Control.value), ctrl).status
            == "modifier_only"
        )
        assert (
            interpret_qt_key(int(Qt.Key.Key_Shift.value), shift).status
            == "modifier_only"
        )

        # Linux/Windows: Qt ControlModifier -> ctrl, MetaModifier -> meta
        res_linux = interpret_qt_key(
            int(Qt.Key.Key_D.value), ctrl | alt, is_darwin=False
        )
        assert res_linux.status == "token"
        assert res_linux.token == "ctrl+alt+d"

        # macOS: Qt ControlModifier (Cmd) -> meta, MetaModifier (physical Ctrl) -> ctrl
        res_mac = interpret_qt_key(int(Qt.Key.Key_D.value), meta | alt, is_darwin=True)
        assert res_mac.status == "token"
        assert res_mac.token == "ctrl+alt+d"
        res_mac_q = interpret_qt_key(int(Qt.Key.Key_Q.value), ctrl, is_darwin=True)
        assert res_mac_q.status == "error"  # Cmd+Q reserved

        # Disallowed bare printable / Undo / Tab
        assert interpret_qt_key(int(Qt.Key.Key_A.value), 0).status == "error"
        assert (
            interpret_qt_key(int(Qt.Key.Key_Z.value), ctrl, is_darwin=False).status
            == "error"
        )
        assert interpret_qt_key(int(Qt.Key.Key_Tab.value), 0).status == "error"
        assert interpret_qt_key(int(Qt.Key.Key_Backtab.value), shift).status == "error"

    def test_duplicate_detection_and_partial_corrupt_json_fallback(
        self, tmp_path: Path
    ) -> None:
        defaults = KeybindSettings()
        assert (
            find_conflicting_action(defaults.as_token_dict(), "toggle_drawing", "f2")
            == "toggle_ruler"
        )
        assert (
            find_conflicting_action(defaults.as_token_dict(), "toggle_drawing", "f1")
            is None
        )
        assert (
            find_conflicting_action(defaults.as_token_dict(), "toggle_drawing", "f11")
            is None
        )

        with pytest.raises(KeybindValidationError):
            KeybindSettings(toggle_drawing="f2", toggle_ruler="f2")

        # Unknown keys ignored; invalid single entry falls back to its own default
        partial = KeybindSettings.from_dict(
            {
                "toggle_drawing": "f9",
                "toggle_ruler": "a",  # disallowed -> falls back to f2
                "future_action": "f19",  # ignored
            }
        )
        assert partial.toggle_drawing == "f9"
        assert partial.toggle_ruler == "f2"
        assert partial.clear_all == "f3"

        # Colliding partial fallback reverts to the full default set F1-F8
        colliding = KeybindSettings.from_dict(
            {
                "toggle_drawing": "f2",
                "toggle_ruler": "not-valid",  # falls back to f2, colliding!
            }
        )
        assert colliding == KeybindSettings()

        # Non-mapping payload falls back safely
        assert KeybindSettings.from_dict(["bad"]) == KeybindSettings()

        # Legacy settings.json without "keybinds" loads F1-F8 cleanly
        settings_path = tmp_path / "settings.json"
        settings_path.write_text(
            json.dumps(
                {"schema_version": 1, "theme": "light", "toolbar_size": "small"}
            ),
            encoding="utf-8",
        )
        loaded = SettingsStore(config_path=settings_path).load()
        assert loaded.theme is ThemeMode.LIGHT
        assert loaded.toolbar_size is ToolbarSize.SMALL
        assert loaded.keybinds == KeybindSettings()

    def test_listener_chord_normalization_suspend_and_live_update_thread_safety(
        self,
    ) -> None:
        import threading

        # Ctrl+D ASCII control code (\x04) normalizes cleanly to 'd'
        assert (
            normalize_pynput_base_key(keyboard.KeyCode.from_char("\x04"), MOD_CTRL)
            == "d"
        )
        assert normalize_pynput_base_key(keyboard.KeyCode.from_vk(0x44), MOD_ALT) == "d"
        assert (
            normalize_pynput_base_key(keyboard.KeyCode.from_char("a"), MOD_NONE) == "a"
        )

        # HotkeyChord requires at least one non-Shift modifier
        with pytest.raises(ValueError):
            HotkeyChord(modifiers=MOD_NONE, key="f1")
        with pytest.raises(ValueError):
            HotkeyChord(modifiers=MOD_SHIFT, key="d")
        assert HotkeyChord(modifiers=MOD_CTRL | MOD_META, key="d").format_token() == (
            "ctrl+meta+d"
        )

        listener = GlobalHotkeyListener()
        fired: list[str] = []
        listener.toggle_drawing_mode_requested.connect(lambda: fired.append("draw"))
        listener.toggle_ruler_mode_requested.connect(lambda: fired.append("ruler"))

        # Suspend pauses dispatch and clears modifier tracking
        listener._handle_key_press(keyboard.Key.ctrl_l)
        listener.set_suspended(True)
        assert listener.is_suspended is True
        assert listener._active_modifier_mask == 0
        listener._handle_key_press(keyboard.Key.f1)
        assert fired == []
        listener.set_suspended(False)
        listener._handle_key_press(keyboard.Key.f1)
        assert fired == ["draw"]

        # Live swap to chord Ctrl+Alt+D while F1 no longer triggers Draw
        new_bindings = HotkeyBindings(
            toggle_drawing=HotkeyChord(modifiers=MOD_CTRL | MOD_ALT, key="d"),
            toggle_ruler=keyboard.Key.f10,
        )
        listener.update_bindings(new_bindings)
        listener._handle_key_press(keyboard.Key.f1)
        assert fired == ["draw"]

        listener._handle_key_press(keyboard.Key.ctrl_l)
        listener._handle_key_press(keyboard.Key.alt_l)
        listener._handle_key_press(keyboard.KeyCode.from_char("\x04"))
        listener._handle_key_release(keyboard.Key.ctrl_l)
        listener._handle_key_release(keyboard.Key.alt_l)
        assert fired == ["draw", "draw"]
        assert listener._active_modifier_mask == 0

        # Concurrent update_bindings / set_suspended / key press stress test
        errors: list[Exception] = []

        def swapper() -> None:
            try:
                for idx in range(50):
                    listener.update_bindings(
                        HotkeyBindings(
                            toggle_drawing=keyboard.Key.f9
                            if idx % 2 == 0
                            else keyboard.Key.f11
                        )
                    )
                    listener.set_suspended(idx % 3 == 0)
            except Exception as exc:  # pragma: no cover - failure capture
                errors.append(exc)

        def presser() -> None:
            try:
                for _ in range(100):
                    listener._handle_key_press(keyboard.Key.f9)
                    listener._handle_key_press(keyboard.Key.f10)
                    listener._handle_key_press(keyboard.Key.ctrl_l)
                    listener._handle_key_release(keyboard.Key.ctrl_l)
            except Exception as exc:  # pragma: no cover - failure capture
                errors.append(exc)

        threads = [
            threading.Thread(target=swapper),
            threading.Thread(target=presser),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5.0)
        assert errors == []


# ---------------------------------------------------------------------------
# 14. Canvas Presets, Schema Validation, Safe Storage & Undo (ADR 1)
# ---------------------------------------------------------------------------


class TestPresetsModelsAndStoreHeadless:
    """Headless unit tests for ADR 1 schema, security caps, storage, and commands."""

    @staticmethod
    def _sample_preset(name: str = "Calibration Set") -> Preset:
        carved_path = QPainterPath()
        carved_path.setFillRule(Qt.FillRule.OddEvenFill)
        carved_path.moveTo(10.0, 10.0)
        carved_path.lineTo(110.0, 10.0)
        carved_path.cubicTo(120.0, 30.0, 120.0, 70.0, 110.0, 90.0)
        carved_path.lineTo(10.0, 90.0)
        carved_path.closeSubpath()

        strokes = (
            FreehandStroke(
                points=(QPoint(10, 20), QPoint(40, 50), QPoint(80, 30)),
                line_width=5,
            ),
            StraightLineStroke(QPoint(100, 100), QPoint(200, 100), line_width=4),
            AxisAlignedRulerStroke(
                QPoint(50, 200),
                QPoint(50, 420),
                is_vertical=True,
                line_width=6,
            ),
            FullscreenCrosshairStroke(
                center_point=QPoint(320, 240),
                line_width=12,
                screen_bounds=QRect(0, 0, 1920, 1080),
            ),
            FullscreenCrosshairStroke(
                center_point=QPoint(100, 100),
                line_width=2,
                screen_bounds=None,
            ),
            CrosshairSegmentStroke(
                start_point=QPoint(0, 240),
                end_point=QPoint(180, 240),
                line_width=8,
                screen_bounds=QRect(0, 0, 1920, 1080),
            ),
            CarvedStroke(
                fill_path=carved_path,
                style_kind=StrokeStyleKind.RULER,
                line_width=24,
                screen_bounds=QRect(0, 0, 1920, 1080),
            ),
        )
        return build_preset_from_canvas(
            name=name,
            strokes=strokes,
            canvas_reference=CanvasReference(
                width=1920,
                height=1080,
                virtual_origin_x=-1920,
                virtual_origin_y=0,
                primary_device_pixel_ratio=2.0,
            ),
            tool_config=ToolConfig(
                eraser_radius=24.0,
                crosshair_opacity=65,
                section_eraser_radius=18.5,
                pen_line_width=7,
                ruler_line_width=9,
            ),
        )

    def test_round_trip_all_six_stroke_models_and_tool_config(self) -> None:
        preset = self._sample_preset("  My   Preset  ")
        assert preset.name == "My Preset"
        raw_dict = preset.to_dict()
        # FreehandStroke must never serialize Qt painter_path directly
        assert "painter_path" not in raw_dict["strokes"][0]
        # Unknown future keys in tool_config are tolerated safely
        raw_dict["tool_config"]["future_pen_rgba"] = [255, 0, 0, 255]

        parsed = Preset.from_dict(json.loads(json.dumps(raw_dict)))
        assert parsed.schema_version == PRESET_SCHEMA_VERSION == 1
        assert parsed.name == "My Preset"
        assert parsed.canvas_reference == preset.canvas_reference
        assert parsed.tool_config == preset.tool_config
        assert len(parsed.strokes) == 7

        fh = parsed.strokes[0]
        assert isinstance(fh, FreehandStroke)
        assert fh.points == (QPoint(10, 20), QPoint(40, 50), QPoint(80, 30))
        assert fh.line_width == 5
        assert not fh.painter_path.isEmpty()

        assert parsed.strokes[1] == preset.strokes[1]
        assert parsed.strokes[2] == preset.strokes[2]
        assert parsed.strokes[3] == preset.strokes[3]
        assert parsed.strokes[4] == preset.strokes[4]
        assert parsed.strokes[5] == preset.strokes[5]

        carved = parsed.strokes[6]
        assert isinstance(carved, CarvedStroke)
        assert carved.style_kind is StrokeStyleKind.RULER
        assert carved.line_width == 24
        assert carved.screen_bounds == QRect(0, 0, 1920, 1080)
        assert carved.fill_path.fillRule() == Qt.FillRule.OddEvenFill
        assert not carved.fill_path.isEmpty()

    def test_slot_bounds_fixed_filenames_and_lazy_directory_creation(
        self, tmp_path: Path
    ) -> None:
        for invalid in (0, 11, -1, True, False, "1", 1.0):
            with pytest.raises(PresetValidationError):
                validate_slot_index(invalid)  # type: ignore[arg-type]

        assert format_slot_filename(1) == "slot_01.ospr.json"
        assert format_slot_filename(10) == "slot_10.ospr.json"

        presets_dir = tmp_path / "OSPR" / "presets"
        store = PresetStore(presets_dir=presets_dir)
        manager = PresetManager(store=store)
        assert not presets_dir.exists()
        assert len(manager.list_summaries()) == 10
        assert all(not s.is_occupied for s in manager.list_summaries())
        assert not presets_dir.exists()

        preset = self._sample_preset("Loadout 1")
        saved = manager.save_slot(1, preset)
        assert presets_dir.is_dir()
        assert (presets_dir / "slot_01.ospr.json").is_file()
        assert list(presets_dir.glob("*.tmp")) == []

        # Rename preserves strokes and updates name atomically
        renamed = manager.rename_slot(1, "Renamed Loadout")
        assert renamed.name == "Renamed Loadout"
        assert renamed.created_at == saved.created_at
        assert manager.get_slot(1) == renamed

        # Export & per-slot import round-trip (does not emit preset_loaded)
        loaded_events: list[tuple[object, object]] = []
        manager.preset_loaded.connect(lambda p, s: loaded_events.append((p, s)))
        export_path = tmp_path / "exports" / "shared.ospr.json"
        manager.export_slot(1, export_path)
        assert export_path.is_file()
        imported = manager.import_file(export_path, target_slot=10)
        assert imported.name == "Renamed Loadout"
        assert (presets_dir / "slot_10.ospr.json").is_file()
        assert loaded_events == []

        # Delete slot removes file cleanly
        assert manager.clear_slot(1) is True
        assert not (presets_dir / "slot_01.ospr.json").exists()
        assert manager.get_slot(1) is None

    def test_strict_validation_rejects_malformed_oversized_and_non_finite_payloads(
        self, tmp_path: Path
    ) -> None:
        base = self._sample_preset().to_dict()
        store = PresetStore(presets_dir=tmp_path / "presets")

        # Oversized file (> 5 MiB)
        big_file = tmp_path / "huge.ospr.json"
        big_file.write_bytes(b" " * (MAX_PRESET_FILE_BYTES + 1))
        with pytest.raises(PresetValidationError, match="5 MiB"):
            store.import_preset(big_file)

        # Malformed JSON, deeply nested JSON & NaN/Infinity constants
        bad_json = tmp_path / "bad.ospr.json"
        bad_json.write_text('{"schema_version": 1, broken', encoding="utf-8")
        with pytest.raises(PresetValidationError):
            store.import_preset(bad_json)

        deep_json = tmp_path / "deep.ospr.json"
        deep_json.write_text(("[" * 5000) + ("]" * 5000), encoding="utf-8")
        with pytest.raises(PresetValidationError):
            store.import_preset(deep_json)

        # Degenerate empty / MoveTo-only CarvedStroke rejected on deserialize
        empty_carved = dict(
            base,
            strokes=[
                {
                    "type": "carved",
                    "style_kind": "ruler",
                    "elements": [["M", 10.0, 10.0]],
                }
            ],
        )
        with pytest.raises(PresetValidationError, match="empty"):
            Preset.from_dict(empty_carved)

        nan_json = tmp_path / "nan.ospr.json"
        nan_json.write_text(json.dumps(base).replace("24.0", "NaN"), encoding="utf-8")
        with pytest.raises(PresetValidationError, match="Non-finite"):
            store.import_preset(nan_json)

        # Unsupported schema_version
        bad_ver = dict(base, schema_version=2)
        with pytest.raises(PresetValidationError, match="schema_version"):
            Preset.from_dict(bad_ver)

        # Name bounds
        with pytest.raises(PresetValidationError):
            normalize_preset_name("   ")
        with pytest.raises(PresetValidationError):
            normalize_preset_name("x" * 65)

        # Wrong primitive types (bool as int, float coord)
        bad_bool = dict(base, schema_version=True)
        with pytest.raises(PresetValidationError):
            Preset.from_dict(bad_bool)

        bad_stroke = dict(
            base,
            strokes=[{"type": "straight_line", "start": [1.5, 2], "end": [3, 4]}],
        )
        with pytest.raises(PresetValidationError):
            Preset.from_dict(bad_stroke)

        # Empty screen_bounds rejected
        bad_bounds = dict(
            base,
            strokes=[
                {
                    "type": "fullscreen_crosshair",
                    "center": [10, 10],
                    "screen_bounds": [0, 0, 0, 100],
                }
            ],
        )
        with pytest.raises(PresetValidationError):
            Preset.from_dict(bad_bounds)

        # Excessive stroke count (> 10,000) and excessive point count (> 100,000)
        too_many_strokes = dict(
            base,
            strokes=[
                {"type": "fullscreen_crosshair", "center": [1, 1]}
                for _ in range(MAX_PRESET_STROKES + 1)
            ],
        )
        with pytest.raises(PresetValidationError, match="10000"):
            Preset.from_dict(too_many_strokes)

        too_many_points = dict(
            base,
            strokes=[
                {
                    "type": "freehand",
                    "points": [[i, i] for i in range(MAX_PRESET_POINTS + 1)],
                }
            ],
        )
        with pytest.raises(PresetValidationError, match="100000"):
            Preset.from_dict(too_many_points)

        # EraserTool.set_radius validation
        history = UndoRedoHistory()
        eraser = EraserTool(history=history)
        eraser.set_radius(32.5)
        assert eraser.radius == 32.5
        for bad_radius in (0.0, -5.0, math.nan, math.inf):
            with pytest.raises(ValueError):
                eraser.set_radius(bad_radius)

        # ReplaceStrokesCommand exact undo/redo snapshot restoration
        s1 = StraightLineStroke(QPoint(0, 0), QPoint(10, 10))
        s2 = StraightLineStroke(QPoint(20, 20), QPoint(30, 30))
        s3 = AxisAlignedRulerStroke(QPoint(0, 5), QPoint(100, 5), is_vertical=False)
        history.add_stroke(s1)
        cmd = history.replace_strokes(history.strokes, (s2, s3))
        assert cmd is not None
        assert history.strokes == (s2, s3)
        history.undo()
        assert history.strokes == (s1,)
        history.redo()
        assert history.strokes == (s2, s3)

    def test_presets_package_forbids_disallowed_apis(self) -> None:
        presets_dir = Path(__file__).resolve().parent.parent / "ospr" / "presets"
        forbidden_names = {
            "QSettings",
            "QWebEngineView",
            "winreg",
            "pickle",
            "marshal",
            "yaml",
            "urllib",
            "requests",
            "httpx",
            "socket",
            "subprocess",
            "eval",
            "exec",
        }
        for py_file in presets_dir.glob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        assert alias.name.split(".")[0] not in forbidden_names, (
                            f"Forbidden import {alias.name} in {py_file.name}"
                        )
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        assert node.module.split(".")[0] not in forbidden_names, (
                            f"Forbidden import from {node.module} in {py_file.name}"
                        )
                    for alias in node.names:
                        assert alias.name not in forbidden_names, (
                            f"Forbidden symbol {alias.name} in {py_file.name}"
                        )
                elif isinstance(node, ast.Name):
                    assert node.id not in forbidden_names, (
                        f"Forbidden name {node.id} in {py_file.name}"
                    )


# ---------------------------------------------------------------------------
# 16. Version & Build Information Display (ADR 9)
# ---------------------------------------------------------------------------


class TestVersionAndBuildDisplay:
    """Headless tests for ospr/version.py, scripts/generate_build_info.py, and CLI."""

    def test_get_build_info_fallback_defaults_when_module_absent(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setitem(sys.modules, "ospr._build_info", None)
        monkeypatch.delattr(sys, "frozen", raising=False)

        info = get_build_info()
        assert info.version == __version__
        assert info.git_commit == DEFAULT_GIT_COMMIT == "dev"
        assert info.build_number == DEFAULT_BUILD_NUMBER == "local"
        assert info.build_date == DEFAULT_BUILD_DATE == "source"
        assert info.build_channel == DEFAULT_BUILD_CHANNEL == "dev"
        assert info.distribution == "source/package"
        assert info.short_label() == f"v{__version__} (dev)"

        detailed = info.detailed_text()
        assert f"OSPR {__version__}" in detailed
        assert "commit: dev" in detailed
        assert "channel: dev" in detailed
        assert "mode: source/package" in detailed
        assert "Runtime: Python " in detailed
        assert "Platform: " in detailed

        # Privacy check: never expose hostname or OS username
        hostname = socket.gethostname()
        username = getpass.getuser()
        if hostname and len(hostname) > 3:
            assert hostname not in detailed
        if username and len(username) > 3:
            assert username not in detailed

    def test_get_build_info_reads_injected_stub_and_frozen_mode(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        stub = types.ModuleType("ospr._build_info")
        stub.GIT_COMMIT = "a1b2c3d"  # type: ignore[attr-defined]
        stub.BUILD_NUMBER = "42"  # type: ignore[attr-defined]
        stub.BUILD_DATE = "2026-12-28T12:00:00Z"  # type: ignore[attr-defined]
        stub.BUILD_CHANNEL = "release"  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "ospr._build_info", stub)
        monkeypatch.setattr(sys, "frozen", True, raising=False)

        info = get_build_info()
        assert info.git_commit == "a1b2c3d"
        assert info.build_number == "42"
        assert info.build_date == "2026-12-28T12:00:00Z"
        assert info.build_channel == "release"
        assert info.distribution == "frozen"
        assert info.short_label() == f"v{__version__} (build 42, a1b2c3d)"
        assert "mode: frozen" in info.detailed_text()

        # Invalid channel falls back to 'dev'
        stub.BUILD_CHANNEL = "unknown-channel"  # type: ignore[attr-defined]
        assert get_build_info().build_channel == "dev"

    def test_short_label_formatting_across_channels(self) -> None:
        base_kwargs = {
            "build_date": "2026-12-28T00:00:00Z",
            "distribution": "frozen",
            "python_version": "3.12.0",
            "pyside6_version": "6.12.0",
            "qt_version": "6.12.0",
            "pynput_version": "1.8.2",
            "platform_summary": "Linux 6.8 (x86_64)",
        }
        nightly = BuildInfo(
            version="0.2.0",
            git_commit="abc1234",
            build_number="99",
            build_channel="nightly",
            **base_kwargs,
        )
        assert nightly.short_label() == "v0.2.0 (nightly, build 99, abc1234)"

        rc = BuildInfo(
            version="0.2.0-rc.1",
            git_commit="def5678",
            build_number="100",
            build_channel="rc",
            **base_kwargs,
        )
        assert rc.short_label() == "v0.2.0-rc.1 (build 100, def5678)"

        deployment_text = build_deployment_and_platform_text(nightly)
        assert "Distribution Mode: frozen" in deployment_text
        assert "Build Channel: nightly" in deployment_text
        assert "abc1234" in deployment_text

    def test_ospr_package_contains_zero_subprocess_or_shell_exec(self) -> None:
        ospr_root = Path(__file__).resolve().parent.parent / "ospr"
        forbidden_modules = {"subprocess"}
        forbidden_os_attrs = {"system", "popen", "startfile"}

        for py_file in ospr_root.rglob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        assert alias.name.split(".")[0] not in forbidden_modules, (
                            f"Forbidden import {alias.name} in {py_file}"
                        )
                elif isinstance(node, ast.ImportFrom) and node.module:
                    assert node.module.split(".")[0] not in forbidden_modules, (
                        f"Forbidden import from {node.module} in {py_file}"
                    )
                elif isinstance(node, ast.Attribute):
                    if (
                        isinstance(node.value, ast.Name)
                        and node.value.id == "os"
                        and node.attr in forbidden_os_attrs
                    ):
                        raise AssertionError(f"Forbidden os.{node.attr} in {py_file}")

    def test_generate_build_info_script_reproducibility_and_validation(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        scripts_dir = Path(__file__).resolve().parent.parent / "scripts"
        monkeypatch.syspath_prepend(str(scripts_dir))
        gen = importlib.import_module("generate_build_info")

        monkeypatch.setenv("SOURCE_DATE_EPOCH", "1700000000")
        out_path = tmp_path / "_build_info.py"
        rc = gen.main(
            [
                "--output",
                str(out_path),
                "--git-commit",
                "1234abc",
                "--build-number",
                "77",
                "--channel",
                "release",
                "--verify-tag",
                f"v{__version__}",
            ]
        )
        assert rc == 0
        generated_src = out_path.read_text(encoding="utf-8")
        assert 'GIT_COMMIT: str = "1234abc"' in generated_src
        assert 'BUILD_NUMBER: str = "77"' in generated_src
        assert 'BUILD_DATE: str = "2023-11-14T22:13:20Z"' in generated_src
        assert 'BUILD_CHANNEL: str = "release"' in generated_src

        # Generated module must contain strictly plain constant assignments & docstring
        tree = ast.parse(generated_src)
        for stmt in tree.body:
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
                continue
            assert isinstance(stmt, ast.AnnAssign), f"Unexpected AST stmt: {stmt}"
            assert isinstance(stmt.value, ast.Constant)

        # Mismatched tag fails non-zero
        bad_rc = gen.main(
            [
                "--output",
                str(tmp_path / "_bad.py"),
                "--git-commit",
                "1234abc",
                "--build-number",
                "1",
                "--channel",
                "release",
                "--verify-tag",
                "v9.9.9",
            ]
        )
        assert bad_rc == 1

        # Invalid channel raises ValueError in render helper
        with pytest.raises(ValueError, match="Unsupported build channel"):
            gen.render_build_info_source(
                git_commit="dev",
                build_number="local",
                build_date="source",
                build_channel="beta",
            )

    def test_cli_version_flags_and_none_stdout_safety(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        parsed, remaining = parse_cli_args(["--debug-log", "-platform", "offscreen"])
        assert parsed.debug_log is True
        assert parsed.version is False
        assert remaining == ["-platform", "offscreen"]

        # --version and -V exit 0 without instantiating OsprApplication
        with patch("ospr.app.OsprApplication") as mock_app:
            for flag in ("--version", "-V"):
                with pytest.raises(SystemExit) as exc_info:
                    ospr_main([flag])
                assert exc_info.value.code == 0
                captured = capsys.readouterr()
                assert f"OSPR {__version__}" in captured.out
            mock_app.assert_not_called()

        # --version-output works cleanly even when sys.stdout is None (Windows console=False)
        out_file = tmp_path / "version.txt"
        monkeypatch.setattr(sys, "stdout", None)
        with patch("ospr.app.OsprApplication") as mock_app:
            with pytest.raises(SystemExit) as exc_info:
                ospr_main(["--version-output", str(out_file)])
            assert exc_info.value.code == 0
            mock_app.assert_not_called()
        written = out_file.read_text(encoding="utf-8")
        assert f"OSPR {__version__}" in written
        assert "Platform:" in written


# ---------------------------------------------------------------------------
# 17. Continuous Delivery, Packaging & Workflows (ADR 10)
# ---------------------------------------------------------------------------


class TestContinuousDeliveryAndPackaging:
    """Structural verification of ADR 10 packaging configs, icons, and workflows."""

    def test_pyproject_dynamic_versioning_and_hatch_artifacts(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        pyproject = tomllib.loads(
            (repo_root / "pyproject.toml").read_text(encoding="utf-8")
        )
        project = pyproject["project"]
        assert "version" not in project
        assert "version" in project["dynamic"]
        assert pyproject["tool"]["hatch"]["version"]["path"] == "ospr/__init__.py"
        assert "ospr/_build_info.py" in pyproject["tool"]["hatch"]["build"]["artifacts"]

        # Build deps stay strictly out of runtime dependencies
        runtime_deps = " ".join(project["dependencies"])
        assert "pyinstaller" not in runtime_deps.lower()
        build_deps = " ".join(project["optional-dependencies"]["build"])
        assert "pyinstaller" in build_deps.lower()

        sdist_include = pyproject["tool"]["hatch"]["build"]["targets"]["sdist"][
            "only-include"
        ]
        assert "ospr" in sdist_include
        assert "packaging" in sdist_include
        assert "scripts" in sdist_include
        assert "tests" not in sdist_include

        gitignore = (repo_root / ".gitignore").read_text(encoding="utf-8")
        assert "ospr/_build_info.py" in gitignore

    def test_packaging_spec_installers_entitlements_desktop_and_icons(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent

        # PyInstaller spec
        spec_text = (repo_root / "packaging" / "ospr.spec").read_text(encoding="utf-8")
        assert "console=False" in spec_text
        assert "uac_admin=False" in spec_text
        assert "COLLECT(" in spec_text
        assert "BUNDLE(" in spec_text
        for required_token in (
            "pynput.keyboard._win32",
            "pynput.keyboard._darwin",
            "pynput.keyboard._xorg",
            "PySide6.QtSvg",
            "ospr._build_info",
            '"ospr/assets"',
            "THIRD_PARTY_NOTICES.txt",
            "PySide6.QtNetwork",
            "PySide6.QtSql",
            "PySide6.QtQml",
            "PySide6.QtQuick",
            "PySide6.QtMultimedia",
            "PySide6.QtTest",
            "PySide6.QtWebEngine",
            "PySide6.QtPdf",
            "PySide6.QtCharts",
            "PySide6.QtDataVisualization",
            "LSUIElement",
            "NSAccessibilityUsageDescription",
        ):
            assert required_token in spec_text
        assert "NSScreenCaptureUsageDescription" not in spec_text

        # Windows Inno Setup installer
        iss_text = (repo_root / "packaging" / "windows" / "ospr.iss").read_text(
            encoding="utf-8"
        )
        assert "PrivilegesRequired=lowest" in iss_text
        assert r"{localappdata}\Programs" in iss_text
        assert r"{localappdata}\OSPR" in iss_text
        assert "MB_DEFBUTTON2" in iss_text
        assert "THIRD_PARTY_NOTICES.txt" in iss_text

        # macOS entitlements plist
        plist_bytes = (
            repo_root / "packaging" / "macos" / "entitlements.plist"
        ).read_bytes()
        plist = plistlib.loads(plist_bytes)
        assert plist["com.apple.security.cs.allow-unsigned-executable-memory"] is True
        assert plist["com.apple.security.cs.disable-library-validation"] is True
        assert "com.apple.security.app-sandbox" not in plist

        # Linux desktop entry
        desktop_text = (repo_root / "packaging" / "linux" / "ospr.desktop").read_text(
            encoding="utf-8"
        )
        assert "[Desktop Entry]" in desktop_text
        assert "Terminal=false" in desktop_text
        assert "X11" in desktop_text

        # Generated native icons
        ico_bytes = (repo_root / "packaging" / "icons" / "ospr.ico").read_bytes()
        icns_bytes = (repo_root / "packaging" / "icons" / "ospr.icns").read_bytes()
        png_bytes = (repo_root / "packaging" / "icons" / "ospr-256.png").read_bytes()
        assert ico_bytes[:4] == b"\x00\x00\x01\x00"
        assert icns_bytes[:4] == b"icns"
        assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"

    def test_release_and_ci_workflows_valid_yaml_and_structure(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        release_path = repo_root / ".github" / "workflows" / "release.yml"
        ci_path = repo_root / ".github" / "workflows" / "ci.yml"
        release_text = release_path.read_text(encoding="utf-8")
        ci_text = ci_path.read_text(encoding="utf-8")

        yaml_mod = importlib.import_module("yaml")
        release_doc = yaml_mod.safe_load(release_text)
        ci_doc = yaml_mod.safe_load(ci_text)

        assert isinstance(release_doc, dict)
        assert isinstance(ci_doc, dict)
        jobs = release_doc["jobs"]
        for expected_job in (
            "validate-release",
            "test-headless",
            "test-gui",
            "build-python-dist",
            "build-native",
            "sign-release-artifacts",
            "publish-draft-release",
            "publish-preview-checksums",
        ):
            assert expected_job in jobs

        assert jobs["sign-release-artifacts"]["environment"] == "release"
        assert jobs["publish-draft-release"]["environment"] == "release"
        assert "SHA256SUMS.txt" in release_text
        assert "attest-build-provenance" in release_text
        assert "build-logs-" in release_text
        assert "--draft" in release_text
        assert "OSPR_SIGNING_ENABLED" in release_text
        assert "generate_build_info.py" in ci_text


# ---------------------------------------------------------------------------
# 18. Runtime Diagnostic Logging & Support Bundle Exporter (ADR 11)
# ---------------------------------------------------------------------------


class TestDiagnosticLoggingAndExporter:
    """Headless tests for ADR 11 logging, redaction, rotation, retention & export."""

    def test_app_settings_diagnostic_logging_flag_validation_and_persistence(
        self, tmp_path: Path
    ) -> None:
        assert AppSettings().diagnostic_logging_enabled is False
        with pytest.raises(TypeError, match="diagnostic_logging_enabled"):
            AppSettings(diagnostic_logging_enabled="true")  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="diagnostic_logging_enabled"):
            AppSettings(diagnostic_logging_enabled=1)  # type: ignore[arg-type]

        store = SettingsStore(config_path=tmp_path / "settings.json")
        enabled_settings = AppSettings(diagnostic_logging_enabled=True)
        assert store.save(enabled_settings) is True
        assert store.load() == enabled_settings

        # Invalid type in JSON falls back cleanly to False
        (tmp_path / "settings.json").write_text(
            json.dumps({"diagnostic_logging_enabled": "yes"}),
            encoding="utf-8",
        )
        assert store.load().diagnostic_logging_enabled is False

    def test_get_user_log_dir_per_platform_without_creating_directory(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Windows
        monkeypatch.setattr(sys, "platform", "win32")
        win_base = tmp_path / "LocalAppData" / "OSPR"
        with patch.object(
            QStandardPaths, "writableLocation", return_value=str(win_base)
        ):
            win_dir = get_user_log_dir()
            assert win_dir == win_base / "logs"
            assert not win_dir.exists()

        # macOS
        monkeypatch.setattr(sys, "platform", "darwin")
        with patch.object(Path, "home", return_value=tmp_path / "mac_home"):
            mac_dir = get_user_log_dir()
            assert mac_dir == tmp_path / "mac_home" / "Library" / "Logs" / "OSPR"
            assert not mac_dir.exists()

        # Linux with absolute XDG_STATE_HOME
        monkeypatch.setattr(sys, "platform", "linux")
        xdg_dir = tmp_path / "xdg_state"
        fake_env = QProcessEnvironment()
        fake_env.insert("XDG_STATE_HOME", str(xdg_dir))
        with patch.object(
            QProcessEnvironment, "systemEnvironment", return_value=fake_env
        ):
            linux_dir = get_user_log_dir()
            assert linux_dir == xdg_dir / "OSPR" / "logs"
            assert not linux_dir.exists()

        # Linux fallback when XDG_STATE_HOME is unset or relative
        empty_env = QProcessEnvironment()
        empty_env.insert("XDG_STATE_HOME", "relative/path")
        with (
            patch.object(
                QProcessEnvironment, "systemEnvironment", return_value=empty_env
            ),
            patch.object(Path, "home", return_value=tmp_path / "linux_home"),
        ):
            fallback_dir = get_user_log_dir()
            assert (
                fallback_dir
                == tmp_path / "linux_home" / ".local" / "state" / "OSPR" / "logs"
            )
            assert not fallback_dir.exists()

    def test_delay_true_creates_zero_files_on_clean_warning_run(
        self, tmp_path: Path
    ) -> None:
        log_dir = tmp_path / "lazy_logs"
        controller = setup_diagnostic_logging(
            log_dir=log_dir,
            enable_file_logging=True,
            verbose=False,
            install_hooks=False,
        )
        try:
            logger = logging.getLogger("ospr.test.lazy")
            assert logging.getLogger("ospr").propagate is False
            assert controller.is_faulthandler_active is False

            log_event(logger, logging.INFO, "info_ignored", "Should not write")
            log_event(logger, logging.DEBUG, "debug_ignored", "Should not write")
            controller.flush()

            assert not log_dir.exists()
            assert not (log_dir / LOG_FILENAME).exists()
            assert not (log_dir / CRASH_LOG_FILENAME).exists()

            # Emitting a WARNING lazily creates the log dir & file
            log_event(
                logger,
                logging.WARNING,
                "warning_written",
                "Recovered from error\nwith newline\r\nsequence",
                fields={"reason": "disk_warn", "disallowed_secret": "drop-me"},
            )
            controller.flush()

            log_file = log_dir / LOG_FILENAME
            assert log_file.is_file()
            assert not (log_dir / CRASH_LOG_FILENAME).exists()

            if sys.platform != "win32":
                assert stat.S_IMODE(log_dir.stat().st_mode) == 0o700
                assert stat.S_IMODE(log_file.stat().st_mode) == 0o600

            lines = log_file.read_text(encoding="utf-8").splitlines()
            assert len(lines) == 1
            parsed = json.loads(lines[0])
            assert parsed["session"] == controller.session_id
            assert len(parsed["session"]) == 8
            assert parsed["level"] == "WARNING"
            assert parsed["logger"] == "ospr.test.lazy"
            assert parsed["event"] == "warning_written"
            assert "\n" in parsed["msg"]  # safely JSON-escaped inside single line
            assert parsed["fields"] == {"reason": "disk_warn"}
            assert "disallowed_secret" not in lines[0]
        finally:
            controller.shutdown()

    def test_redacting_filter_masks_paths_pii_tokens_and_truncates(self) -> None:
        raw = (
            "home=/home/alice/docs/secret.txt "
            r"win=C:\Users\BobSmith\Desktop\file.png "
            "mac=/Users/CarolJones/Library/file "
            "userseg=/var/tmp/alice/cache "
            "mail=alice.dev@example.org "
            "uri=https://admin:s3cr3tPass@internal.local/path "
            "auth=Bearer eyJhbGciOiJIUzI1NiJ9.abcdef123456 "
            "gh=ghp_1234567890abcdef1234567890abcdef1234"
        )
        redacted = redact_text(raw, home_dir="/home/alice", username="alice")
        assert "/home/alice" not in redacted
        assert "<HOME>" in redacted
        assert "BobSmith" not in redacted
        assert "CarolJones" not in redacted
        assert "<USER_PATH>" in redacted
        assert "/var/tmp/<USER>/cache" in redacted
        assert "alice.dev@example.org" not in redacted
        assert "<REDACTED_EMAIL>" in redacted
        assert "s3cr3tPass" not in redacted
        assert "https://<REDACTED>@internal.local/path" in redacted
        assert "eyJhbGciOiJIUzI1NiJ9" not in redacted
        assert "ghp_1234567890" not in redacted
        assert "<REDACTED_TOKEN>" in redacted

        # Truncation strictly caps length at MAX_LOG_FIELD_CHARS (4096)
        huge = "A" * (MAX_LOG_FIELD_CHARS + 500)
        truncated = redact_text(huge, home_dir="/home/alice", username="alice")
        assert len(truncated) == MAX_LOG_FIELD_CHARS
        assert truncated.endswith("...[truncated]")

        # Filter strips unallowlisted extra keys and redacts tracebacks cleanly
        flt = RedactingFilter(home_dir="/home/alice", username="alice")
        formatter = JsonLinesFormatter(session_id="deadbeef")
        try:
            raise RuntimeError(
                "Failed reading /home/alice/token=Bearer secret_token_12345"
            )
        except RuntimeError:
            record = logging.LogRecord(
                name="ospr.test",
                level=logging.ERROR,
                pathname="/home/alice/ospr/test.py",
                lineno=10,
                msg="Error for alice@example.com",
                args=(),
                exc_info=sys.exc_info(),
            )
            record.event = "test_error"
            record.ospr_fields = {
                "slot": 3,
                "preset_name": "Secret Preset Name",
                "cursor_x": 512,
            }
            record.rogue_extra = "must-be-stripped"

        assert flt.filter(record) is True
        line = formatter.format(record)
        assert "\n" not in line
        assert "\r" not in line
        parsed = json.loads(line)
        assert parsed["fields"] == {"slot": 3}
        assert "Secret Preset Name" not in line
        assert "must-be-stripped" not in line
        assert "alice@example.com" not in line
        assert "/home/alice" not in line
        assert "secret_token_12345" not in line
        assert "exc" in parsed

    def test_rotation_retention_crash_log_cap_log_once_and_oserror_fallback(
        self, tmp_path: Path
    ) -> None:
        log_dir = tmp_path / "rot_logs"
        controller = setup_diagnostic_logging(
            log_dir=log_dir,
            enable_file_logging=True,
            verbose=True,
            install_hooks=False,
            max_bytes=450,
            backup_count=3,
        )
        try:
            # Verbose mode activates faulthandler and creates crash.log
            assert controller.is_faulthandler_active is True
            assert (log_dir / CRASH_LOG_FILENAME).is_file()

            logger = logging.getLogger("ospr.test.rotation")
            for idx in range(25):
                log_event(
                    logger,
                    logging.DEBUG,
                    "rot_event",
                    f"Diagnostic rotation payload entry #{idx:03d} " + ("x" * 60),
                )
            controller.flush()

            log_files = sorted(p.name for p in log_dir.glob(f"{LOG_FILENAME}*"))
            assert len(log_files) <= 4
            assert LOG_FILENAME in log_files
            assert f"{LOG_FILENAME}.1" in log_files

            # log_once deduplicates per session
            reset_log_once_cache()
            assert log_once(logger, logging.WARNING, "dup-key", "First", event="once")
            assert not log_once(
                logger, logging.WARNING, "dup-key", "Second", event="once"
            )

            # Clear Logs removes all files and resets lazy handler without recreating files
            removed = controller.clear_logs()
            assert removed >= 2
            assert list(log_dir.iterdir()) == []
            assert controller.is_faulthandler_active is False
        finally:
            controller.shutdown()

        # Retention cleanup deletes files older than 14 days and caps crash.log at 256 KiB
        ret_dir = tmp_path / "retention_logs"
        ret_dir.mkdir()
        old_backup = ret_dir / f"{LOG_FILENAME}.2"
        fresh_backup = ret_dir / f"{LOG_FILENAME}.1"
        active_log = ret_dir / LOG_FILENAME
        big_crash = ret_dir / CRASH_LOG_FILENAME

        old_backup.write_text("old", encoding="utf-8")
        fresh_backup.write_text("fresh", encoding="utf-8")
        active_log.write_text("active", encoding="utf-8")
        big_crash.write_bytes(b"Z" * (MAX_CRASH_LOG_BYTES + 10_000))

        now_ts = 2_000_000_000.0
        old_ts = now_ts - (15 * 86_400)
        fresh_ts = now_ts - (2 * 86_400)
        os.utime(old_backup, (old_ts, old_ts))
        os.utime(fresh_backup, (fresh_ts, fresh_ts))
        os.utime(active_log, (old_ts, old_ts))
        os.utime(big_crash, (fresh_ts, fresh_ts))

        deleted_count = cleanup_old_logs(ret_dir, now_timestamp=now_ts)
        assert deleted_count == 1
        assert not old_backup.exists()
        assert fresh_backup.is_file()
        assert active_log.is_file()
        assert big_crash.stat().st_size == MAX_CRASH_LOG_BYTES

        # cap_crash_log leaves compliant file unchanged
        assert cap_crash_log(ret_dir) is False

        # OSError resilience: blocked path (regular file used as log_dir) never crashes
        blocked_file = tmp_path / "not_a_dir"
        blocked_file.write_text("file", encoding="utf-8")
        resilient = setup_diagnostic_logging(
            log_dir=blocked_file,
            enable_file_logging=True,
            verbose=False,
            install_hooks=False,
        )
        try:
            log_event(
                logging.getLogger("ospr.test.oserror"),
                logging.WARNING,
                "oserror_safe",
                "Should not raise on unwritable log_dir",
            )
            resilient.flush()
        finally:
            resilient.shutdown()

    def test_export_support_bundle_atomic_redacted_and_no_presets(
        self, tmp_path: Path
    ) -> None:
        # Works cleanly even when log_dir does not exist yet (exports system-info + README)
        missing_logs = tmp_path / "missing_logs"
        bundle_empty = export_support_bundle(
            tmp_path / "empty-bundle",
            log_dir=missing_logs,
            settings=AppSettings(theme=ThemeMode.LIGHT, toolbar_size=ToolbarSize.LARGE),
            screens_info=((1920, 1080, 1.0),),
        )
        assert bundle_empty.suffix == ".zip"
        assert list(tmp_path.glob("*.tmp")) == []
        with zipfile.ZipFile(bundle_empty, "r") as zf:
            names = set(zf.namelist())
            assert names == {"system-info.txt", "README.txt"}
            assert zf.getinfo("system-info.txt").compress_type == zipfile.ZIP_DEFLATED
            sys_info = zf.read("system-info.txt").decode("utf-8")
            assert f"OSPR {__version__}" in sys_info
            assert "1920x1080" in sys_info
            assert "theme: light" in sys_info
            assert "diagnostic_logging_enabled: False" in sys_info

        # Re-redacts raw log files during export
        log_dir = tmp_path / "populated_logs"
        log_dir.mkdir()
        (log_dir / LOG_FILENAME).write_text(
            "raw line with /Users/JaneDoe/file.txt and jane@example.com\n",
            encoding="utf-8",
        )
        flushed: list[bool] = []
        bundle_full = export_support_bundle(
            tmp_path / "full-bundle.zip",
            log_dir=log_dir,
            settings=AppSettings(diagnostic_logging_enabled=True),
            screens_info=((2560, 1440, 2.0),),
            flush_callback=lambda: flushed.append(True),
        )
        assert flushed == [True]
        with zipfile.ZipFile(bundle_full, "r") as zf:
            assert LOG_FILENAME in zf.namelist()
            exported_log = zf.read(LOG_FILENAME).decode("utf-8")
            assert "JaneDoe" not in exported_log
            assert "jane@example.com" not in exported_log
            assert "<USER_PATH>" in exported_log
            assert "<REDACTED_EMAIL>" in exported_log

        # build_system_info_text contains zero preset/stroke data
        info_text = build_system_info_text(AppSettings(), screens_info=())
        assert "presets" not in info_text.lower()

        # Long valid JSON Lines record (>4096 chars combining msg + exc) stays valid JSON
        long_record = json.dumps(
            {
                "ts": "2026-12-28T12:00:00.000Z",
                "session": "abcd1234",
                "level": "ERROR",
                "logger": "ospr.test",
                "event": "long_err",
                "msg": "M" * 3500,
                "exc": "E" * 3500,
            }
        )
        assert len(long_record) > MAX_LOG_FIELD_CHARS
        (log_dir / LOG_FILENAME).write_text(long_record + "\n", encoding="utf-8")
        long_bundle = export_support_bundle(
            tmp_path / "long-bundle.zip",
            log_dir=log_dir,
            settings=AppSettings(),
            screens_info=(),
        )
        with zipfile.ZipFile(long_bundle, "r") as zf:
            exported_lines = zf.read(LOG_FILENAME).decode("utf-8").splitlines()
            assert len(exported_lines) == 1
            parsed_exported = json.loads(exported_lines[0])
            assert parsed_exported["event"] == "long_err"

        # Symlinked log file is ignored by export_support_bundle and clear_logs
        if sys.platform != "win32":
            sym_dir = tmp_path / "sym_logs"
            sym_dir.mkdir()
            secret_target = tmp_path / "outside_secret.txt"
            secret_target.write_text("TOP_SECRET_DATA", encoding="utf-8")
            (sym_dir / LOG_FILENAME).symlink_to(secret_target)
            unrelated_file = sym_dir / "notes.txt"
            unrelated_file.write_text("keep-me", encoding="utf-8")

            sym_bundle = export_support_bundle(
                tmp_path / "sym-bundle.zip",
                log_dir=sym_dir,
                settings=AppSettings(),
                screens_info=(),
            )
            with zipfile.ZipFile(sym_bundle, "r") as zf:
                assert LOG_FILENAME not in zf.namelist()

            sym_ctrl = setup_diagnostic_logging(
                log_dir=sym_dir,
                enable_file_logging=True,
                verbose=False,
                install_hooks=False,
            )
            try:
                sym_ctrl.clear_logs()
            finally:
                sym_ctrl.shutdown()
            assert secret_target.is_file()
            assert unrelated_file.is_file()

        # faulthandler.enable failure closes opened crash.log handle cleanly
        fh_dir = tmp_path / "fh_fail_logs"
        with patch(
            "ospr.diagnostics.logging_setup.faulthandler.enable",
            side_effect=RuntimeError("simulated faulthandler failure"),
        ):
            fh_ctrl = setup_diagnostic_logging(
                log_dir=fh_dir,
                enable_file_logging=True,
                verbose=True,
                install_hooks=False,
            )
            try:
                assert fh_ctrl.is_faulthandler_active is False
                assert fh_ctrl._crash_log_file is None
            finally:
                fh_ctrl.shutdown()

    def test_global_hotkey_key_handlers_invoke_zero_logging_calls(self) -> None:
        listener_file = (
            Path(__file__).resolve().parent.parent
            / "ospr"
            / "hotkeys"
            / "global_hotkey_listener.py"
        )
        tree = ast.parse(listener_file.read_text(encoding="utf-8"))
        checked_methods: set[str] = set()
        forbidden_names = {
            "logging",
            "_LOGGER",
            "logger",
            "log_event",
            "log_once",
            "print",
        }
        forbidden_attrs = {
            "debug",
            "info",
            "warning",
            "error",
            "critical",
            "exception",
            "log",
        }

        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name in (
                "_handle_key_press",
                "_handle_key_release",
            ):
                checked_methods.add(node.name)
                for inner in ast.walk(node):
                    if isinstance(inner, ast.Name):
                        assert inner.id not in forbidden_names, (
                            f"Logging reference {inner.id!r} forbidden in {node.name}"
                        )
                    elif isinstance(inner, ast.Call) and isinstance(
                        inner.func, ast.Attribute
                    ):
                        assert inner.func.attr not in forbidden_attrs, (
                            f"Logging call .{inner.func.attr}() forbidden in {node.name}"
                        )

        assert checked_methods == {"_handle_key_press", "_handle_key_release"}
