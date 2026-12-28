"""Automated verification suite for OSPR tools, command-pattern history, and global hotkeys."""

from __future__ import annotations

import dataclasses
import sys
import tempfile
import threading
import unittest
import zipfile
from importlib.resources import as_file, files
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from pynput import keyboard
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt, QUrl
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QIcon,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QWheelEvent,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QFrame, QWidget

from ospr import __version__
from ospr.app import OsprApplication
from ospr.diagnostics import CRASH_LOG_FILENAME, LOG_FILENAME
from ospr.history import (
    AddStrokeCommand,
    ClearAllStrokesCommand,
    EraseStrokesCommand,
    UndoRedoHistory,
)
from ospr.hotkeys import (
    MOD_ALT,
    MOD_CTRL,
    GlobalHotkeyListener,
    HotkeyBindings,
    HotkeyChord,
)
from ospr.models import (
    AxisAlignedRulerStroke,
    CrosshairSegmentStroke,
    FreehandStroke,
    FullscreenCrosshairStroke,
    StraightLineStroke,
)
from ospr.overlay import (
    DisplayContext,
    MarkingVisibilityState,
    OverlayMode,
    ScreenDrawingOverlayWindow,
)
from ospr.presets import (
    CanvasReference,
    Preset,
    PresetManager,
    PresetsPanelWindow,
    PresetStore,
    ToolConfig,
    build_preset_from_canvas,
)
from ospr.settings import (
    DARK_PALETTE,
    HOME_PAGE_URL,
    LIGHT_PALETTE,
    SOURCE_REPOSITORY_URL,
    TOOLBAR_SIZE_ORDER,
    AboutTab,
    AppSettings,
    KeybindSettings,
    SettingsDialog,
    SettingsManager,
    SettingsStore,
    ThemeMode,
    ToolbarSize,
    get_theme_palette,
    get_toolbar_metrics,
    parse_css_color_rgba,
    render_tinted_logo_pixmap,
)
from ospr.toolbar import FloatingToolbarWindow, SectionEraserPopup, ToolContextPopup
from ospr.tools import (
    DEFAULT_SECTION_ERASER_RADIUS,
    EraserTool,
    FullscreenCrosshairTool,
    RulerMeasurement,
    RulerTool,
    SectionEraserTool,
    ToolType,
)

pytestmark = pytest.mark.gui


class _FakeDaemonListener(threading.Thread):
    """Test double mimicking pynput.keyboard.Listener as a threading.Thread."""

    def __init__(
        self, on_press: Any = None, on_release: Any = None, **_kwargs: Any
    ) -> None:
        super().__init__(daemon=False)
        self.on_press = on_press
        self.on_release = on_release
        self._stop_event = threading.Event()
        self.stopped = False

    def run(self) -> None:
        self._stop_event.wait(timeout=2.0)

    def stop(self) -> None:
        self.stopped = True
        self._stop_event.set()

    def simulate_key_from_thread(self, key: Any) -> None:
        """Invoke the on_press callback from a separate background daemon thread."""
        worker = threading.Thread(target=self.on_press, args=(key,), daemon=True)
        worker.start()
        worker.join(timeout=1.0)

    def simulate_key_release_from_thread(self, key: Any) -> None:
        """Invoke the on_release callback from a separate background daemon thread."""
        if self.on_release is None:
            return
        worker = threading.Thread(target=self.on_release, args=(key,), daemon=True)
        worker.start()
        worker.join(timeout=1.0)


class OsprTestCase(unittest.TestCase):
    """Base test case ensuring a shared QApplication instance exists."""

    qt_app: QApplication

    @classmethod
    def setUpClass(cls) -> None:
        existing = QApplication.instance()
        cls.qt_app = (
            existing if isinstance(existing, QApplication) else QApplication([])
        )

    def _create_isolated_settings_manager(self) -> tuple[SettingsManager, Path]:
        """Create a temp-directory-backed SettingsManager so tests never touch user config."""
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        config_dir = Path(temp_dir.name) / "OSPR"
        store = SettingsStore(config_path=config_dir / "settings.json")
        return SettingsManager(store=store), config_dir


class TestRulerTool(OsprTestCase):
    """Tests for RulerTool horizontal/vertical drawing and HiDPI physical-pixel HUD."""

    def test_horizontal_default_and_vertical_modifier_switching(self) -> None:
        committed: list[AxisAlignedRulerStroke] = []
        tool = RulerTool(on_stroke_committed=committed.append)
        tool.set_display_context(QRect(0, 0, 1920, 1080), device_pixel_ratio=1.0)

        # Default click-drag draws a perfectly horizontal line
        tool.handle_mouse_press(QPoint(100, 250))
        tool.handle_mouse_move(QPoint(420, 610))
        self.assertFalse(tool.is_vertical)
        self.assertEqual(tool.end_position, QPoint(420, 250))

        # Holding Shift mid-drag immediately switches to perfectly vertical line
        tool.set_modifiers(Qt.KeyboardModifier.ShiftModifier)
        self.assertTrue(tool.is_vertical)
        self.assertEqual(tool.end_position, QPoint(100, 610))

        # Releasing Shift mid-drag switches back to horizontal
        tool.set_modifiers(Qt.KeyboardModifier.NoModifier)
        self.assertFalse(tool.is_vertical)
        self.assertEqual(tool.end_position, QPoint(420, 250))

        # Switch vertical and release to commit
        tool.set_vertical_mode(True)
        tool.handle_mouse_release(QPoint(420, 610))
        self.assertFalse(tool.is_dragging)
        self.assertEqual(len(committed), 1)
        self.assertTrue(committed[0].is_vertical)
        self.assertEqual(committed[0].start_point, QPoint(100, 250))
        self.assertEqual(committed[0].end_point, QPoint(100, 610))
        self.assertEqual(committed[0].pixel_distance, 360)

    def test_hidpi_physical_pixel_measurements_horizontal_and_vertical(self) -> None:
        tool = RulerTool()
        # 3840x2160 physical screen at 200% scaling -> 1920x1080 logical with dpr=2.0
        tool.set_display_context(QRect(0, 0, 1920, 1080), device_pixel_ratio=2.0)

        # Horizontal drag right-to-left (600 -> 100)
        tool.handle_mouse_press(QPoint(600, 300))
        tool.handle_mouse_move(QPoint(100, 450))
        h_meas: RulerMeasurement = tool.compute_measurement()
        self.assertFalse(h_meas.is_vertical)
        self.assertEqual(h_meas.length_px, 1000)
        self.assertEqual(h_meas.start_edge_px, 200)  # Left edge
        self.assertEqual(h_meas.end_edge_px, 2640)  # Right edge
        self.assertEqual(
            h_meas.start_edge_px + h_meas.length_px + h_meas.end_edge_px, 3840
        )

        h_label: str = tool.format_measurement_label(h_meas)
        self.assertIn("Length: 1000px", h_label)
        self.assertIn("Left: 200px", h_label)
        self.assertIn("Right: 2640px", h_label)

        # Vertical drag at 150% scaling (dpr=1.5)
        tool.set_display_context(QRect(0, 0, 1920, 1080), device_pixel_ratio=1.5)
        tool.set_vertical_mode(True)
        tool.handle_mouse_press(QPoint(500, 500))
        tool.handle_mouse_move(QPoint(700, 100))
        v_meas: RulerMeasurement = tool.compute_measurement()
        self.assertTrue(v_meas.is_vertical)
        self.assertEqual(v_meas.length_px, 600)
        self.assertEqual(v_meas.start_edge_px, 150)  # Top edge
        self.assertEqual(v_meas.end_edge_px, 870)  # Bottom edge
        self.assertEqual(
            v_meas.start_edge_px + v_meas.length_px + v_meas.end_edge_px, 1620
        )

        v_label: str = tool.format_measurement_label(v_meas)
        self.assertIn("Length: 600px", v_label)
        self.assertIn("Top: 150px", v_label)
        self.assertIn("Bottom: 870px", v_label)

    def test_multi_monitor_offset_bounds_and_preview_rendering(self) -> None:
        tool = RulerTool()
        # Secondary display offset at x=1920, width=1280, dpr=1.25 -> 1600 physical px wide
        tool.set_display_context(QRect(1920, 0, 1280, 720), device_pixel_ratio=1.25)
        tool.handle_mouse_press(QPoint(2020, 20))
        tool.handle_mouse_move(QPoint(2420, 20))

        meas: RulerMeasurement = tool.compute_measurement()
        self.assertEqual(meas.length_px, 500)
        self.assertEqual(meas.start_edge_px, 125)
        self.assertEqual(meas.end_edge_px, 975)

        # Render both horizontal (near top edge) and vertical (near right edge) to QImage
        image = QImage(800, 600, QImage.Format.Format_ARGB32)
        painter = QPainter(image)
        tool.set_display_context(QRect(0, 0, 800, 600), device_pixel_ratio=2.0)
        tool.handle_mouse_press(QPoint(100, 10))
        tool.handle_mouse_move(QPoint(300, 10))
        tool.render_active_preview(painter)
        self.assertFalse(tool.preview_dirty_rect().isEmpty())

        tool.set_vertical_mode(True)
        tool.handle_mouse_press(QPoint(790, 100))
        tool.handle_mouse_move(QPoint(790, 400))
        tool.render_active_preview(painter)
        self.assertFalse(tool.preview_dirty_rect().isEmpty())
        painter.end()

    def test_zero_length_click_does_not_commit(self) -> None:
        committed: list[AxisAlignedRulerStroke] = []
        tool = RulerTool(on_stroke_committed=committed.append)
        tool.handle_mouse_press(QPoint(50, 50))
        tool.handle_mouse_release(QPoint(50, 50))
        self.assertEqual(len(committed), 0)


class TestFullscreenCrosshairTool(OsprTestCase):
    """Tests for FullscreenCrosshairTool passive guide and click-to-commit."""

    def test_passive_guide_and_click_commit(self) -> None:
        committed: list[FullscreenCrosshairStroke] = []
        tool = FullscreenCrosshairTool(on_stroke_committed=committed.append)

        # Moving cursor updates passive dotted guide without committing
        tool.handle_mouse_move(QPoint(320, 240))
        self.assertEqual(tool.cursor_position, QPoint(320, 240))
        self.assertEqual(len(committed), 0)

        # Render passive guide onto QImage
        image = QImage(640, 480, QImage.Format.Format_ARGB32)
        painter = QPainter(image)
        tool.render_active_preview(painter)
        painter.end()

        # Clicking commits a FullscreenCrosshairStroke at the clicked point
        tool.handle_mouse_press(QPoint(320, 240))
        self.assertEqual(len(committed), 1)
        self.assertEqual(committed[0].center_point, QPoint(320, 240))

        # Releasing after click does not create a duplicate stroke
        tool.handle_mouse_release(QPoint(320, 240))
        self.assertEqual(len(committed), 1)


def _make_wheel_event(
    position: QPointF,
    delta_y: int,
    modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.ControlModifier,
) -> QWheelEvent:
    """Construct a QWheelEvent for unit testing overlay Ctrl+Scroll behavior."""
    return QWheelEvent(
        position,
        position,
        QPoint(0, 0),
        QPoint(0, delta_y),
        Qt.MouseButton.NoButton,
        modifiers,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )


class TestCrosshairCtrlScrollZoom(OsprTestCase):
    """Widget and integration tests for ADR 2 Crosshair Ctrl+Scroll line scaling."""

    def test_wheel_event_scoped_exclusively_to_interactive_crosshair_with_ctrl(
        self,
    ) -> None:
        overlay = ScreenDrawingOverlayWindow()
        overlay.resize(800, 600)

        # 1. STANDBY mode -> ignored
        ev_standby = _make_wheel_event(QPointF(200, 150), 120)
        ev_standby.ignore()
        overlay.wheelEvent(ev_standby)
        self.assertFalse(ev_standby.isAccepted())
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 1.0)
        self.assertEqual(overlay.crosshair_tool.line_width, 2)

        # 2. Other active tools (DRAW, RULER, ERASER, SECTION_ERASER) -> ignored
        for other_tool in (
            ToolType.DRAW,
            ToolType.RULER,
            ToolType.ERASER,
            ToolType.SECTION_ERASER,
        ):
            overlay.set_active_tool(other_tool)
            ev_other = _make_wheel_event(QPointF(200, 150), 120)
            ev_other.ignore()
            overlay.wheelEvent(ev_other)
            self.assertFalse(ev_other.isAccepted())
            self.assertEqual(overlay.crosshair_tool.zoom_factor, 1.0)
            self.assertEqual(
                overlay.section_eraser_radius, DEFAULT_SECTION_ERASER_RADIUS
            )
            self.assertEqual(overlay.pen_line_width, 3)
            self.assertEqual(overlay.ruler_line_width, 3)

        # 3. CROSSHAIR without Ctrl modifier -> ignored
        overlay.set_active_tool(ToolType.CROSSHAIR)
        ev_no_ctrl = _make_wheel_event(
            QPointF(200, 150),
            120,
            modifiers=Qt.KeyboardModifier.NoModifier,
        )
        ev_no_ctrl.ignore()
        overlay.wheelEvent(ev_no_ctrl)
        self.assertFalse(ev_no_ctrl.isAccepted())
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 1.0)

        # 4. CROSSHAIR with Ctrl+Scroll up -> accepted, scales line width up
        ev_zoom_in = _make_wheel_event(QPointF(200, 150), 120 * 2)  # 1.0 -> 1.5 -> 2.0
        ev_zoom_in.ignore()
        overlay.wheelEvent(ev_zoom_in)
        self.assertTrue(ev_zoom_in.isAccepted())
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 2.0)
        self.assertEqual(overlay.crosshair_tool.line_width, 4)

        # 5. Ctrl+Scroll down back to 1.0x -> returns to 2px and hides HUD
        ev_zoom_out = _make_wheel_event(QPointF(200, 150), -120 * 2)
        overlay.wheelEvent(ev_zoom_out)
        self.assertTrue(ev_zoom_out.isAccepted())
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 1.0)
        self.assertEqual(overlay.crosshair_tool.line_width, 2)
        self.assertTrue(overlay.crosshair_tool.hud_rect().isEmpty())

    def test_click_commits_scaled_crosshair_lines_and_preserves_zoom_factor(
        self,
    ) -> None:
        overlay = ScreenDrawingOverlayWindow()
        overlay.resize(800, 600)
        overlay.set_active_tool(ToolType.CROSSHAIR)

        # Click at default 1.0x -> stamps 2px stroke
        overlay.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(150, 120),
                QPointF(150, 120),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )

        # Zoom up 5 steps to 6.0x (12px) and click twice consecutively
        overlay.wheelEvent(_make_wheel_event(QPointF(300, 220), 120 * 5))
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 6.0)
        self.assertEqual(overlay.crosshair_tool.line_width, 12)

        for target in (QPoint(300, 220), QPoint(450, 340)):
            overlay.mousePressEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonPress,
                    QPointF(target),
                    QPointF(target),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )

        self.assertEqual(overlay.crosshair_tool.zoom_factor, 6.0)
        self.assertEqual(len(overlay.history.strokes), 3)
        s0, s1, s2 = overlay.history.strokes
        self.assertIsInstance(s0, FullscreenCrosshairStroke)
        self.assertIsInstance(s1, FullscreenCrosshairStroke)
        self.assertIsInstance(s2, FullscreenCrosshairStroke)
        assert isinstance(s0, FullscreenCrosshairStroke)
        assert isinstance(s1, FullscreenCrosshairStroke)
        assert isinstance(s2, FullscreenCrosshairStroke)
        self.assertEqual(s0.center_point, QPoint(150, 120))
        self.assertEqual(s0.line_width, 2)
        self.assertEqual(s1.center_point, QPoint(300, 220))
        self.assertEqual(s1.line_width, 12)
        self.assertEqual(s2.center_point, QPoint(450, 340))
        self.assertEqual(s2.line_width, 12)

        # Undo and Redo preserve exact line widths
        overlay.undo()
        self.assertEqual(len(overlay.history.strokes), 2)
        overlay.redo()
        self.assertEqual(len(overlay.history.strokes), 3)
        restored = overlay.history.strokes[2]
        self.assertIsInstance(restored, FullscreenCrosshairStroke)
        assert isinstance(restored, FullscreenCrosshairStroke)
        self.assertEqual(restored.line_width, 12)

    def test_leave_preserves_zoom_while_deactivation_and_standby_reset(self) -> None:
        overlay = ScreenDrawingOverlayWindow()
        overlay.resize(800, 600)
        overlay.set_active_tool(ToolType.CROSSHAIR)
        overlay.wheelEvent(_make_wheel_event(QPointF(200, 150), 120 * 4))  # 4.0x (8px)
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 4.0)
        self.assertEqual(overlay.crosshair_tool.line_width, 8)

        # leaveEvent clears passive preview while preserving zoom_factor
        overlay.leaveEvent(QEvent(QEvent.Type.Leave))
        self.assertIsNone(overlay.crosshair_tool.cursor_position)
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 4.0)

        # Switching to another tool resets zoom to 1.0x (2px)
        overlay.set_active_tool(ToolType.DRAW)
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 1.0)
        self.assertEqual(overlay.crosshair_tool.line_width, 2)

        # Reactivating Crosshair starts at 1.0x; switching to STANDBY resets zoom
        overlay.set_active_tool(ToolType.CROSSHAIR)
        overlay.wheelEvent(_make_wheel_event(QPointF(200, 150), 120 * 3))  # 3.0x (6px)
        self.assertEqual(overlay.crosshair_tool.line_width, 6)
        overlay.set_mode(OverlayMode.STANDBY)
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 1.0)
        self.assertEqual(overlay.crosshair_tool.line_width, 2)

    def test_rendered_committed_crosshair_lines_grow_visibly_wider_when_zoomed(
        self,
    ) -> None:
        # Render baseline 2px committed crosshair vs. zoomed 16px committed crosshair
        overlay_base = ScreenDrawingOverlayWindow()
        overlay_base.setWindowFlags(Qt.WindowType.Widget)
        overlay_base.resize(400, 300)
        overlay_base.set_active_tool(ToolType.CROSSHAIR)
        overlay_base.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(200, 150),
                QPointF(200, 150),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        overlay_base.crosshair_tool.clear_preview()
        img_base: QImage = overlay_base.grab().toImage()

        overlay_zoomed = ScreenDrawingOverlayWindow()
        overlay_zoomed.setWindowFlags(Qt.WindowType.Widget)
        overlay_zoomed.resize(400, 300)
        overlay_zoomed.set_active_tool(ToolType.CROSSHAIR)
        overlay_zoomed.wheelEvent(
            _make_wheel_event(QPointF(200, 150), 120 * 6)
        )  # 8x (16px)
        self.assertEqual(overlay_zoomed.crosshair_tool.line_width, 16)
        overlay_zoomed.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(200, 150),
                QPointF(200, 150),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        overlay_zoomed.crosshair_tool.clear_preview()
        img_zoomed: QImage = overlay_zoomed.grab().toImage()

        # Count painted purple pixels along vertical slices strictly away from x=200
        def painted_thickness_at(image: QImage) -> int:
            best = 0
            for sample_x in range(20, 160, 5):
                count = sum(
                    1
                    for y in range(130, 171)
                    if image.pixelColor(sample_x, y).red() > 100
                    and image.pixelColor(sample_x, y).blue() > 150
                )
                best = max(best, count)
            return best

        base_thickness = painted_thickness_at(img_base)
        zoomed_thickness = painted_thickness_at(img_zoomed)
        self.assertGreaterEqual(base_thickness, 2)
        self.assertLessEqual(base_thickness, 4)
        self.assertGreaterEqual(zoomed_thickness, 14)
        self.assertGreater(zoomed_thickness, base_thickness * 3)

        # Scrolling to maximum zoom covers the entire overlay canvas cleanly
        overlay_full = ScreenDrawingOverlayWindow()
        overlay_full.setWindowFlags(Qt.WindowType.Widget)
        overlay_full.resize(400, 300)
        overlay_full.set_active_tool(ToolType.CROSSHAIR)
        overlay_full.wheelEvent(_make_wheel_event(QPointF(200, 150), 120 * 25))
        self.assertEqual(overlay_full.crosshair_tool.line_width, 3600)
        overlay_full.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(200, 150),
                QPointF(200, 150),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        overlay_full.crosshair_tool.clear_preview()
        img_full: QImage = overlay_full.grab().toImage()
        for corner in (QPoint(5, 5), QPoint(394, 5), QPoint(5, 294), QPoint(394, 294)):
            pixel = img_full.pixelColor(corner)
            self.assertGreater(pixel.red(), 100)
            self.assertGreater(pixel.blue(), 150)


class TestEraserToolAndUndoRedoHistory(OsprTestCase):
    """Tests for EraserTool and Command-pattern UndoRedoHistory."""

    def test_command_pattern_add_erase_clear_and_redo_clearing(self) -> None:
        history = UndoRedoHistory()
        line = StraightLineStroke(QPoint(10, 10), QPoint(100, 10))
        ruler = AxisAlignedRulerStroke(QPoint(10, 50), QPoint(200, 50))
        cross = FullscreenCrosshairStroke(QPoint(300, 300))

        # AddStrokeCommand
        history.execute(AddStrokeCommand(history.stroke_list, line))
        history.execute(AddStrokeCommand(history.stroke_list, ruler))
        history.execute(AddStrokeCommand(history.stroke_list, cross))
        self.assertEqual(history.strokes, (line, ruler, cross))
        self.assertTrue(history.can_undo)
        self.assertFalse(history.can_redo)

        # EraseStrokesCommand stores removed strokes and restores them on undo
        erase_cmd = EraseStrokesCommand(history.stroke_list, [line, cross])
        history.execute(erase_cmd)
        self.assertEqual(history.strokes, (ruler,))
        self.assertEqual(erase_cmd.erased_strokes, (line, cross))

        history.undo()
        self.assertEqual(history.strokes, (line, ruler, cross))
        self.assertTrue(history.can_redo)

        history.redo()
        self.assertEqual(history.strokes, (ruler,))

        # ClearAllStrokesCommand
        clear_cmd = ClearAllStrokesCommand(history.stroke_list)
        history.execute(clear_cmd)
        self.assertEqual(history.strokes, ())
        self.assertEqual(clear_cmd.cleared_strokes, (ruler,))

        history.undo()
        self.assertEqual(history.strokes, (ruler,))
        self.assertTrue(history.can_redo)

        # Starting/executing a new action clears the redo stack
        extra = StraightLineStroke(QPoint(0, 0), QPoint(50, 50))
        history.execute(AddStrokeCommand(history.stroke_list, extra))
        self.assertFalse(history.can_redo)
        self.assertEqual(history.strokes, (ruler, extra))

    def test_eraser_click_and_drag_removes_all_stroke_types_including_crosshair(
        self,
    ) -> None:
        history = UndoRedoHistory()
        freehand = FreehandStroke(points=(QPoint(50, 50), QPoint(80, 50)))
        line = StraightLineStroke(QPoint(150, 50), QPoint(190, 50))
        ruler = AxisAlignedRulerStroke(QPoint(250, 50), QPoint(290, 50))
        crosshair = FullscreenCrosshairStroke(QPoint(400, 400))
        untouched = StraightLineStroke(QPoint(10, 500), QPoint(40, 500))

        for s in (freehand, line, ruler, crosshair, untouched):
            history.add_stroke(s)

        eraser = EraserTool(history=history, radius=15.0)

        # Click near crosshair vertical axis (x=400, y=20) removes crosshair
        eraser.handle_mouse_press(QPoint(405, 20))
        eraser.handle_mouse_release(QPoint(405, 20))
        self.assertNotIn(crosshair, history.strokes)
        self.assertIn(untouched, history.strokes)

        # Undo restores the crosshair in its exact original index
        history.undo()
        self.assertEqual(history.strokes, (freehand, line, ruler, crosshair, untouched))

        # Drag across freehand, line, ruler, and crosshair vertical line in one gesture
        eraser.handle_mouse_press(QPoint(60, 50))
        eraser.handle_mouse_move(QPoint(405, 50))
        eraser.handle_mouse_release(QPoint(405, 50))
        self.assertEqual(history.strokes, (untouched,))
        # Redo stack from previous undo was cleared by new erase action
        self.assertFalse(history.can_redo)

        # Single undo restores all 4 strokes erased in the drag in exact original order
        history.undo()
        self.assertEqual(history.strokes, (freehand, line, ruler, crosshair, untouched))

        # Single redo erases all 4 again
        history.redo()
        self.assertEqual(history.strokes, (untouched,))


class TestGlobalHotkeyListener(OsprTestCase):
    """Tests for pynput GlobalHotkeyListener daemon thread, bindings, and input safety."""

    def test_bindings_dataclass_defaults_and_validation(self) -> None:
        self.assertTrue(dataclasses.is_dataclass(HotkeyBindings))
        defaults = HotkeyBindings()
        self.assertEqual(defaults.toggle_drawing, keyboard.Key.f1)
        self.assertEqual(defaults.toggle_ruler, keyboard.Key.f2)
        self.assertEqual(defaults.clear_all, keyboard.Key.f3)
        self.assertEqual(defaults.toggle_crosshair, keyboard.Key.f4)
        self.assertEqual(defaults.toggle_hide_all, keyboard.Key.f5)
        self.assertEqual(defaults.toggle_hide_pen, keyboard.Key.f6)
        self.assertEqual(defaults.toggle_hide_ruler, keyboard.Key.f7)
        self.assertEqual(defaults.toggle_hide_crosshair, keyboard.Key.f8)
        self.assertEqual(
            {f.name for f in dataclasses.fields(HotkeyBindings)},
            {
                "toggle_drawing",
                "toggle_ruler",
                "clear_all",
                "toggle_crosshair",
                "toggle_hide_all",
                "toggle_hide_pen",
                "toggle_hide_ruler",
                "toggle_hide_crosshair",
            },
        )

        # Duplicate keys rejected across all 8 bindings
        with self.assertRaises(ValueError):
            HotkeyBindings(toggle_drawing=keyboard.Key.f1, toggle_ruler=keyboard.Key.f1)
        with self.assertRaises(ValueError):
            HotkeyBindings(toggle_hide_all=keyboard.Key.f4)

    def test_daemon_thread_signals_only_and_never_stores_other_keys(self) -> None:
        created_listeners: list[_FakeDaemonListener] = []

        def factory(**kwargs: Any) -> _FakeDaemonListener:
            inst = _FakeDaemonListener(**kwargs)
            created_listeners.append(inst)
            return inst

        listener = GlobalHotkeyListener(listener_factory=factory)
        events: list[str] = []
        listener.toggle_drawing_mode_requested.connect(lambda: events.append("draw"))
        listener.toggle_ruler_mode_requested.connect(lambda: events.append("ruler"))
        listener.clear_canvas_requested.connect(lambda: events.append("clear"))
        listener.toggle_crosshair_mode_requested.connect(
            lambda: events.append("crosshair")
        )
        listener.toggle_hide_all_requested.connect(lambda: events.append("hide_all"))
        listener.toggle_hide_pen_requested.connect(lambda: events.append("hide_pen"))
        listener.toggle_hide_ruler_requested.connect(
            lambda: events.append("hide_ruler")
        )
        listener.toggle_hide_crosshair_requested.connect(
            lambda: events.append("hide_crosshair")
        )

        listener.start()
        try:
            self.assertTrue(listener.is_listening)
            self.assertEqual(len(created_listeners), 1)
            thread = created_listeners[0]
            self.assertTrue(thread.daemon)

            # Bound keys (F1-F8) from background thread emit Qt signals
            for key in (
                keyboard.Key.f1,
                keyboard.Key.f2,
                keyboard.Key.f3,
                keyboard.Key.f4,
                keyboard.Key.f5,
                keyboard.Key.f6,
                keyboard.Key.f7,
                keyboard.Key.f8,
            ):
                thread.simulate_key_from_thread(key)
            self.qt_app.processEvents()
            self.assertEqual(
                events,
                [
                    "draw",
                    "ruler",
                    "clear",
                    "crosshair",
                    "hide_all",
                    "hide_pen",
                    "hide_ruler",
                    "hide_crosshair",
                ],
            )

            # Unbound / sensitive keys (letters, Ctrl+Z, F9, space) are ignored & NEVER stored
            secret_keys: list[Any] = [
                keyboard.KeyCode.from_char("p"),
                keyboard.KeyCode.from_char("a"),
                keyboard.KeyCode.from_char("s"),
                keyboard.KeyCode.from_char("z"),
                keyboard.Key.ctrl_l,
                keyboard.Key.f9,
                keyboard.Key.space,
                None,
            ]
            for key in secret_keys:
                thread.simulate_key_from_thread(key)
            self.qt_app.processEvents()

            self.assertEqual(
                events,
                [
                    "draw",
                    "ruler",
                    "clear",
                    "crosshair",
                    "hide_all",
                    "hide_pen",
                    "hide_ruler",
                    "hide_crosshair",
                ],
            )
            # Verify no attribute on listener stores any pressed key
            for attr_value in listener.__dict__.values():
                if isinstance(attr_value, (list, set, tuple, dict)):
                    self.assertEqual(len(attr_value), 0)
        finally:
            listener.stop()
            self.assertFalse(listener.is_listening)
            self.assertTrue(created_listeners[0].stopped)

    @pytest.mark.os_hook
    def test_real_pynput_listener_runs_on_daemon_thread(self) -> None:
        listener = GlobalHotkeyListener()
        listener.start()
        try:
            self.assertTrue(listener.is_listening)
            thread = listener.listener_thread
            self.assertIsNotNone(thread)
            assert thread is not None
            self.assertTrue(thread.daemon)
            self.assertTrue(thread.is_alive())
        finally:
            listener.stop()
            self.assertFalse(listener.is_listening)


class TestAppIntegrationAndStrictConstraints(OsprTestCase):
    """End-to-end tests of OsprApplication, overlay, toolbar, and strict constraints."""

    def test_undo_redo_strictly_toolbar_buttons_only(self) -> None:
        fake_listeners: list[_FakeDaemonListener] = []

        def make_listener(**kw: Any) -> _FakeDaemonListener:
            inst = _FakeDaemonListener(**kw)
            fake_listeners.append(inst)
            return inst

        hotkey_listener = GlobalHotkeyListener(listener_factory=make_listener)
        settings_manager, _ = self._create_isolated_settings_manager()
        app = OsprApplication(
            hotkey_listener=hotkey_listener,
            settings_manager=settings_manager,
            enable_file_logging=False,
            install_diagnostic_hooks=False,
        )
        overlay: ScreenDrawingOverlayWindow = app.screen_drawing_overlay_window
        toolbar: FloatingToolbarWindow = app.floating_toolbar_window

        # Verify Undo and Redo buttons have NO shortcuts configured
        self.assertTrue(toolbar.undo_button.shortcut().isEmpty())
        self.assertTrue(toolbar.redo_button.shortcut().isEmpty())

        # Add a stroke via crosshair click
        toolbar.toggle_tool(ToolType.CROSSHAIR)
        self.assertEqual(overlay.mode, OverlayMode.INTERACTIVE)
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(200, 150),
            QPointF(200, 150),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        overlay.mousePressEvent(press)
        self.assertEqual(len(app.history.strokes), 1)
        self.assertTrue(toolbar.undo_button.isEnabled())
        self.assertFalse(toolbar.redo_button.isEnabled())

        # Ctrl+Z / Ctrl+Y on overlay or toolbar must NOT trigger undo/redo
        for key in (Qt.Key.Key_Z, Qt.Key.Key_Y):
            ctrl_event = QKeyEvent(
                QEvent.Type.KeyPress,
                key,
                Qt.KeyboardModifier.ControlModifier,
            )
            overlay.keyPressEvent(ctrl_event)
            toolbar.keyPressEvent(ctrl_event)
        self.assertEqual(len(app.history.strokes), 1)

        # Clicking Undo button works
        toolbar.undo_button.click()
        self.assertEqual(len(app.history.strokes), 0)
        self.assertFalse(toolbar.undo_button.isEnabled())
        self.assertTrue(toolbar.redo_button.isEnabled())

        # Starting a new Ruler drag clears the redo stack immediately
        toolbar.toggle_tool(ToolType.RULER)
        ruler_press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(50, 80),
            QPointF(50, 80),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        overlay.mousePressEvent(ruler_press)
        self.assertFalse(app.history.can_redo)
        self.assertFalse(toolbar.redo_button.isEnabled())

        ruler_move = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(250, 140),
            QPointF(250, 140),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.ShiftModifier,
        )
        overlay.mouseMoveEvent(ruler_move)
        self.assertTrue(overlay.ruler_tool.is_vertical)

        ruler_release = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(250, 140),
            QPointF(250, 140),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.ShiftModifier,
        )
        overlay.mouseReleaseEvent(ruler_release)
        self.assertEqual(len(app.history.strokes), 1)
        committed_stroke = app.history.strokes[0]
        self.assertIsInstance(committed_stroke, AxisAlignedRulerStroke)
        assert isinstance(committed_stroke, AxisAlignedRulerStroke)
        self.assertTrue(committed_stroke.is_vertical)

        # Undo and Redo via toolbar buttons
        toolbar.undo_button.click()
        self.assertEqual(len(app.history.strokes), 0)
        toolbar.redo_button.click()
        self.assertEqual(len(app.history.strokes), 1)

    def test_hotkeys_wire_f1_f2_f3_f4_to_toolbar_and_overlay(self) -> None:
        fake_listeners: list[_FakeDaemonListener] = []

        def make_listener(**kw: Any) -> _FakeDaemonListener:
            inst = _FakeDaemonListener(**kw)
            fake_listeners.append(inst)
            return inst

        hotkey_listener = GlobalHotkeyListener(listener_factory=make_listener)
        settings_manager, _ = self._create_isolated_settings_manager()
        app = OsprApplication(
            hotkey_listener=hotkey_listener,
            settings_manager=settings_manager,
            enable_file_logging=False,
            install_diagnostic_hooks=False,
        )
        overlay = app.screen_drawing_overlay_window
        toolbar = app.floating_toolbar_window

        hotkey_listener.start()
        try:
            thread = fake_listeners[0]
            self.assertEqual(overlay.mode, OverlayMode.STANDBY)

            # F1 toggles Drawing ON, then OFF
            thread.simulate_key_from_thread(keyboard.Key.f1)
            self.qt_app.processEvents()
            self.assertEqual(toolbar.active_tool, ToolType.DRAW)
            self.assertEqual(overlay.active_tool, ToolType.DRAW)
            self.assertEqual(overlay.mode, OverlayMode.INTERACTIVE)

            thread.simulate_key_from_thread(keyboard.Key.f1)
            self.qt_app.processEvents()
            self.assertIsNone(toolbar.active_tool)
            self.assertEqual(overlay.mode, OverlayMode.STANDBY)

            # F2 toggles Ruler
            thread.simulate_key_from_thread(keyboard.Key.f2)
            self.qt_app.processEvents()
            self.assertEqual(toolbar.active_tool, ToolType.RULER)
            self.assertEqual(overlay.active_tool, ToolType.RULER)

            # F4 switches to Crosshair
            thread.simulate_key_from_thread(keyboard.Key.f4)
            self.qt_app.processEvents()
            self.assertEqual(toolbar.active_tool, ToolType.CROSSHAIR)
            self.assertEqual(overlay.active_tool, ToolType.CROSSHAIR)

            # Add stroke then F3 clears all (and is undoable via toolbar button)
            app.history.add_stroke(FullscreenCrosshairStroke(QPoint(100, 100)))
            self.assertEqual(len(app.history.strokes), 1)

            thread.simulate_key_from_thread(keyboard.Key.f3)
            self.qt_app.processEvents()
            self.assertEqual(len(app.history.strokes), 0)
            self.assertTrue(toolbar.undo_button.isEnabled())

            toolbar.undo_button.click()
            self.assertEqual(len(app.history.strokes), 1)
        finally:
            hotkey_listener.stop()


class TestFloatingToolbarSvgIcons(OsprTestCase):
    """Tests for SVG toolbar icons, transparency, sizing, accessibility, and dragging."""

    def test_all_fourteen_svg_assets_resolve_and_render_transparently(self) -> None:
        expected_svgs: tuple[str, ...] = (
            "dotsDragHandle.svg",
            "pointer.svg",
            "draw.svg",
            "ruler.svg",
            "crosshair.svg",
            "eraserFull.svg",
            "eraser.svg",
            "eye.svg",
            "eyeClosed.svg",
            "undo.svg",
            "redo.svg",
            "clear.svg",
            "presets.svg",
            "settings.svg",
        )
        assets_dir = files("ospr").joinpath("assets")
        rendered_by_name: dict[str, QImage] = {}
        for filename in expected_svgs:
            resource = assets_dir.joinpath(filename)
            self.assertTrue(resource.is_file(), f"Missing asset: {filename}")
            with as_file(resource) as svg_path:
                renderer = QSvgRenderer(str(svg_path))
                self.assertTrue(renderer.isValid(), f"Invalid SVG: {filename}")
                self.assertEqual(renderer.defaultSize(), QSize(32, 32))

                icon = QIcon(str(svg_path))
                self.assertFalse(icon.isNull(), f"Null QIcon: {filename}")

                rendered: QImage = icon.pixmap(QSize(28, 28)).toImage()
                self.assertEqual(rendered.pixelColor(0, 0).alpha(), 0)
                self.assertEqual(rendered.pixelColor(27, 27).alpha(), 0)
                non_transparent = sum(
                    1
                    for y in range(28)
                    for x in range(28)
                    if rendered.pixelColor(x, y).alpha() > 0
                )
                self.assertGreater(non_transparent, 0, f"Blank SVG render: {filename}")
                rendered_by_name[filename] = rendered

        # Full-stroke eraser icon (with 3 stars) must render distinctly from section eraser icon
        self.assertNotEqual(
            rendered_by_name["eraserFull.svg"],
            rendered_by_name["eraser.svg"],
        )

    def test_toolbar_buttons_and_drag_handle_preserve_layout_labels_and_dragging(
        self,
    ) -> None:
        toolbar = FloatingToolbarWindow()
        self.assertTrue(
            toolbar.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        )

        # Drag handle uses transparent SVG pixmap inside preserved 46x18 bounds
        handle = toolbar.drag_handle
        self.assertEqual(handle.size(), QSize(46, 18))
        self.assertEqual(handle.text(), "")
        self.assertEqual(handle.accessibleName(), "Drag Handle")
        self.assertEqual(handle.toolTip(), "Drag to move toolbar")
        self.assertTrue(
            handle.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        )
        handle_pixmap = handle.pixmap()
        self.assertFalse(handle_pixmap.isNull())
        handle_image = handle_pixmap.toImage()
        self.assertEqual(handle_image.pixelColor(0, 0).alpha(), 0)

        # All 12 toolbar buttons have SVG icons, empty text, 46x46 size, and labels
        expected_buttons = (
            (toolbar.standby_button, "Pointer / Standby", "Standby"),
            (toolbar.draw_button, "Draw", "F1"),
            (toolbar.ruler_button, "Ruler", "F2"),
            (toolbar.crosshair_button, "Crosshair", "F4"),
            (toolbar.eraser_button, "Eraser", "Whole Stroke"),
            (toolbar.section_eraser_button, "Section Eraser", "Section Eraser"),
            (toolbar.hide_all_button, "Hide All Markings", "F5"),
            (toolbar.undo_button, "Undo", "Undo"),
            (toolbar.redo_button, "Redo", "Redo"),
            (toolbar.clear_all_button, "Clear All", "F3"),
            (toolbar.presets_button, "Presets", "Presets"),
            (toolbar.settings_button, "Settings", "Settings"),
        )
        for button, accessible_name, tooltip_fragment in expected_buttons:
            self.assertEqual(button.text(), "")
            self.assertEqual(button.size(), QSize(46, 46))
            self.assertEqual(button.iconSize(), QSize(28, 28))
            self.assertFalse(button.icon().isNull())
            self.assertEqual(button.accessibleName(), accessible_name)
            self.assertIn(tooltip_fragment, button.toolTip())

        # Whole-stroke and section eraser buttons display distinct icons
        self.assertNotEqual(
            toolbar.eraser_button.icon().pixmap(QSize(28, 28)).toImage(),
            toolbar.section_eraser_button.icon().pixmap(QSize(28, 28)).toImage(),
        )

        # Verify standby_button sits directly below drag_handle and section_eraser below eraser
        layout = toolbar.layout()
        self.assertIsNotNone(layout)
        assert layout is not None
        item0 = layout.itemAt(0)
        item1 = layout.itemAt(1)
        item2 = layout.itemAt(2)
        item5 = layout.itemAt(5)
        item6 = layout.itemAt(6)
        assert item0 is not None
        assert item1 is not None
        assert item2 is not None
        assert item5 is not None
        assert item6 is not None
        self.assertIs(item0.widget(), toolbar.drag_handle)
        self.assertIs(item1.widget(), toolbar.standby_button)
        self.assertIs(item2.widget(), toolbar.draw_button)
        self.assertIs(item5.widget(), toolbar.eraser_button)
        self.assertIs(item6.widget(), toolbar.section_eraser_button)

        # Preserves toolbar dragging behavior on a standard 1080p screen so
        # mouseReleaseEvent clamping leaves interior drags undisturbed across CI displays
        with patch.object(
            toolbar,
            "_available_bounds_for_screen",
            return_value=QRect(0, 0, 1920, 1080),
        ):
            toolbar.move(QPoint(200, 120))
            initial_pos = toolbar.pos()
            press_global = QPointF(initial_pos.x() + 20, initial_pos.y() + 10)
            move_global = QPointF(initial_pos.x() + 70, initial_pos.y() + 45)
            toolbar.mousePressEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonPress,
                    QPointF(20, 10),
                    press_global,
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            toolbar.mouseMoveEvent(
                QMouseEvent(
                    QEvent.Type.MouseMove,
                    QPointF(70, 45),
                    move_global,
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            toolbar.mouseReleaseEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonRelease,
                    QPointF(70, 45),
                    move_global,
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            self.assertEqual(toolbar.pos(), initial_pos + QPoint(50, 35))


class TestToolbarDeselectionAndZOrder(OsprTestCase):
    """Regression tests for ADR 3: toolbar deselection, Standby button, and z-order."""

    def _create_app(
        self,
    ) -> tuple[OsprApplication, list[_FakeDaemonListener]]:
        fake_listeners: list[_FakeDaemonListener] = []

        def factory(**kw: Any) -> _FakeDaemonListener:
            listener = _FakeDaemonListener(**kw)
            fake_listeners.append(listener)
            return listener

        hotkey_listener = GlobalHotkeyListener(listener_factory=factory)
        settings_manager, _ = self._create_isolated_settings_manager()
        app = OsprApplication(
            hotkey_listener=hotkey_listener,
            settings_manager=settings_manager,
            enable_file_logging=False,
            install_diagnostic_hooks=False,
        )
        return app, fake_listeners

    def test_clicking_each_tool_button_toggles_interactive_and_back_to_standby(
        self,
    ) -> None:
        app, _ = self._create_app()
        overlay = app.screen_drawing_overlay_window
        toolbar = app.floating_toolbar_window

        # Initial Standby state
        self.assertIsNone(toolbar.active_tool)
        self.assertTrue(toolbar.standby_button.isChecked())
        self.assertEqual(overlay.mode, OverlayMode.STANDBY)
        self.assertTrue(
            overlay.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        )

        tool_button_pairs = (
            (ToolType.DRAW, toolbar.draw_button),
            (ToolType.RULER, toolbar.ruler_button),
            (ToolType.CROSSHAIR, toolbar.crosshair_button),
            (ToolType.ERASER, toolbar.eraser_button),
            (ToolType.SECTION_ERASER, toolbar.section_eraser_button),
        )
        for tool_type, button in tool_button_pairs:
            # First click activates tool, enters INTERACTIVE, unchecks standby_button
            button.click()
            self.assertEqual(toolbar.active_tool, tool_type)
            self.assertEqual(overlay.active_tool, tool_type)
            self.assertEqual(overlay.mode, OverlayMode.INTERACTIVE)
            self.assertTrue(button.isChecked())
            self.assertFalse(toolbar.standby_button.isChecked())
            self.assertFalse(
                overlay.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            )
            self.assertIn("click again to deselect", button.toolTip().lower())

            # Second click deselects tool, re-checks standby_button, restores STANDBY
            button.click()
            self.assertIsNone(toolbar.active_tool)
            self.assertIsNone(overlay.active_tool)
            self.assertEqual(overlay.mode, OverlayMode.STANDBY)
            self.assertFalse(button.isChecked())
            self.assertTrue(toolbar.standby_button.isChecked())
            self.assertTrue(
                overlay.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            )

    def test_standby_button_deselects_every_tool_cancels_gestures_and_commits_eraser_batch(
        self,
    ) -> None:
        app, _ = self._create_app()
        overlay = app.screen_drawing_overlay_window
        toolbar = app.floating_toolbar_window

        # 1. Mid-drag Draw cancelled cleanly without committing a partial stroke
        toolbar.draw_button.click()
        overlay.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(100, 100),
                QPointF(100, 100),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        overlay.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(180, 140),
                QPointF(180, 140),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        toolbar.standby_button.click()
        self.assertIsNone(toolbar.active_tool)
        self.assertTrue(toolbar.standby_button.isChecked())
        self.assertEqual(overlay.mode, OverlayMode.STANDBY)
        self.assertTrue(
            overlay.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        )
        self.assertEqual(len(app.history.strokes), 0)

        # 2. Mid-drag Ruler cancelled cleanly without committing
        toolbar.ruler_button.click()
        overlay.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(60, 120),
                QPointF(60, 120),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        overlay.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(260, 120),
                QPointF(260, 120),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        self.assertTrue(overlay.ruler_tool.is_dragging)
        toolbar.standby_button.click()
        self.assertFalse(overlay.ruler_tool.is_dragging)
        self.assertEqual(overlay.mode, OverlayMode.STANDBY)
        self.assertEqual(len(app.history.strokes), 0)

        # 3. Crosshair passive preview cleared on Standby return
        toolbar.crosshair_button.click()
        overlay.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(220, 180),
                QPointF(220, 180),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        self.assertEqual(overlay.crosshair_tool.cursor_position, QPoint(220, 180))
        toolbar.standby_button.click()
        self.assertIsNone(overlay.crosshair_tool.cursor_position)
        self.assertEqual(overlay.mode, OverlayMode.STANDBY)

        # 4. Mid-drag Eraser commits already-erased batch for undo and clears preview
        target_stroke = StraightLineStroke(QPoint(100, 200), QPoint(200, 200))
        app.history.add_stroke(target_stroke)
        toolbar.eraser_button.click()
        overlay.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(150, 200),
                QPointF(150, 200),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        self.assertTrue(overlay.eraser_tool.is_erasing)
        self.assertEqual(app.history.strokes, ())

        toolbar.standby_button.click()
        self.assertFalse(overlay.eraser_tool.is_erasing)
        self.assertIsNone(overlay.eraser_tool.cursor_position)
        self.assertFalse(toolbar.eraser_button.isChecked())
        self.assertTrue(toolbar.standby_button.isChecked())
        self.assertEqual(overlay.mode, OverlayMode.STANDBY)
        self.assertTrue(toolbar.undo_button.isEnabled())

        # Undo restores the stroke erased before returning to Standby
        toolbar.undo_button.click()
        self.assertEqual(app.history.strokes, (target_stroke,))

    def test_standby_button_click_in_standby_stays_checked_without_duplicate_signals(
        self,
    ) -> None:
        toolbar = FloatingToolbarWindow()
        emitted: list[ToolType | None] = []
        toolbar.tool_changed.connect(emitted.append)

        # Clicking standby_button while already in Standby keeps it checked, no signal
        self.assertTrue(toolbar.standby_button.isChecked())
        toolbar.standby_button.click()
        self.assertTrue(toolbar.standby_button.isChecked())
        self.assertIsNone(toolbar.active_tool)
        self.assertEqual(emitted, [])

        # Repeated programmatic select_tool(None) emits no duplicate signal
        toolbar.select_tool(None)
        self.assertTrue(toolbar.standby_button.isChecked())
        self.assertEqual(emitted, [])

        # Activating Draw emits once; re-selecting Draw emits no duplicate signal
        toolbar.select_tool(ToolType.DRAW)
        toolbar.select_tool(ToolType.DRAW)
        self.assertFalse(toolbar.standby_button.isChecked())
        self.assertEqual(emitted, [ToolType.DRAW])

        # Returning to Standby emits None once; clicking standby again emits nothing
        toolbar.standby_button.click()
        toolbar.standby_button.click()
        self.assertTrue(toolbar.standby_button.isChecked())
        self.assertEqual(emitted, [ToolType.DRAW, None])

    def test_stylesheet_defines_checked_hover_and_distinct_standby_checked_style(
        self,
    ) -> None:
        toolbar = FloatingToolbarWindow()
        stylesheet = toolbar.draw_button.styleSheet()
        self.assertIn("QPushButton:checked:hover", stylesheet)
        self.assertIn("QPushButton#standbyButton:checked", stylesheet)
        self.assertEqual(toolbar.standby_button.objectName(), "standbyButton")

    def test_overlay_activation_clicks_and_screens_raise_toolbar_without_stealing_focus(
        self,
    ) -> None:
        app, fake_listeners = self._create_app()
        overlay = app.screen_drawing_overlay_window
        toolbar = app.floating_toolbar_window
        self.addCleanup(toolbar.close)
        self.addCleanup(overlay.close)

        # Declarative QWindow transientParent without QWidget parenting or click-through leak
        self.assertIsNone(toolbar.parentWidget())
        self.assertIsNotNone(overlay.windowHandle())
        self.assertIsNotNone(toolbar.windowHandle())
        self.assertIs(toolbar.windowHandle().transientParent(), overlay.windowHandle())
        self.assertFalse(
            toolbar.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        )

        overlay.show()
        toolbar.show()
        self.qt_app.processEvents()

        with (
            patch.object(toolbar, "raise_", wraps=toolbar.raise_) as raise_mock,
            patch.object(toolbar, "activateWindow") as activate_mock,
        ):
            # Entering INTERACTIVE mode raises toolbar
            toolbar.draw_button.click()
            self.assertGreaterEqual(raise_mock.call_count, 1)
            activate_mock.assert_not_called()

            # Clicking interactive canvas invokes raise_() without activating toolbar
            raise_mock.reset_mock()
            overlay.mousePressEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonPress,
                    QPointF(120, 120),
                    QPointF(120, 120),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            self.assertEqual(raise_mock.call_count, 1)
            activate_mock.assert_not_called()

            # Right-clicking interactive canvas also invokes raise_()
            raise_mock.reset_mock()
            overlay.mousePressEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonPress,
                    QPointF(140, 140),
                    QPointF(140, 140),
                    Qt.MouseButton.RightButton,
                    Qt.MouseButton.RightButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            self.assertEqual(raise_mock.call_count, 1)
            activate_mock.assert_not_called()

            # Overlay ActivationChange when active invokes raise_() without activating toolbar
            raise_mock.reset_mock()
            with patch.object(overlay, "isActiveWindow", return_value=True):
                overlay.changeEvent(QEvent(QEvent.Type.ActivationChange))
            self.assertEqual(raise_mock.call_count, 1)
            activate_mock.assert_not_called()

            # Screen topology change re-raises toolbar
            raise_mock.reset_mock()
            primary_screen = QApplication.primaryScreen()
            if primary_screen is not None:
                overlay._on_screens_changed(primary_screen)
                self.assertEqual(raise_mock.call_count, 1)
                activate_mock.assert_not_called()

        # Verify F1/F2/F4 global hotkeys stay synchronized with standby_button
        app.global_hotkey_listener.start()
        try:
            thread = fake_listeners[0]
            toolbar.standby_button.click()
            self.assertTrue(toolbar.standby_button.isChecked())

            for hotkey, expected_tool in (
                (keyboard.Key.f1, ToolType.DRAW),
                (keyboard.Key.f2, ToolType.RULER),
                (keyboard.Key.f4, ToolType.CROSSHAIR),
            ):
                thread.simulate_key_from_thread(hotkey)
                self.qt_app.processEvents()
                self.assertEqual(toolbar.active_tool, expected_tool)
                self.assertFalse(toolbar.standby_button.isChecked())

                thread.simulate_key_from_thread(hotkey)
                self.qt_app.processEvents()
                self.assertIsNone(toolbar.active_tool)
                self.assertTrue(toolbar.standby_button.isChecked())
                self.assertEqual(overlay.mode, OverlayMode.STANDBY)
        finally:
            app.global_hotkey_listener.stop()


class TestCrosshairOpacityPopupAndLiveOpacity(OsprTestCase):
    """Widget and integration tests for ADR 12 right-click opacity flyout and live opacity."""

    def _create_app(self) -> OsprApplication:
        hotkey_listener = GlobalHotkeyListener(
            listener_factory=lambda **kw: _FakeDaemonListener(**kw)
        )
        settings_manager, _ = self._create_isolated_settings_manager()
        return OsprApplication(
            hotkey_listener=hotkey_listener,
            settings_manager=settings_manager,
            enable_file_logging=False,
            install_diagnostic_hooks=False,
        )

    def test_right_click_opens_left_anchored_popup_without_toggling_tool(self) -> None:
        app = self._create_app()
        overlay = app.screen_drawing_overlay_window
        toolbar = app.floating_toolbar_window
        self.addCleanup(toolbar.close)
        self.addCleanup(overlay.close)

        toolbar.move(400, 120)
        toolbar.show()
        self.qt_app.processEvents()

        # In STANDBY mode, right-clicking crosshair_button opens popup without activating tool
        self.assertIsNone(toolbar.active_tool)
        self.assertEqual(overlay.mode, OverlayMode.STANDBY)
        toolbar.crosshair_button.customContextMenuRequested.emit(QPoint(10, 10))
        self.qt_app.processEvents()

        popup: ToolContextPopup = toolbar.crosshair_context_popup
        self.assertTrue(popup.isVisible())
        self.assertIsNone(toolbar.active_tool)
        self.assertFalse(toolbar.crosshair_button.isChecked())
        self.assertEqual(overlay.mode, OverlayMode.STANDBY)
        self.assertIsNotNone(popup.opacity_slider)
        self.assertIsNotNone(popup.opacity_value_label)
        assert popup.opacity_slider is not None
        assert popup.opacity_value_label is not None
        self.assertEqual(popup.opacity_slider.value(), 86)
        self.assertEqual(popup.opacity_value_label.text(), "86%")
        self.assertEqual(popup.opacity_slider.accessibleName(), "Crosshair Opacity")
        self.assertTrue(popup.opacity_slider.hasTracking())
        # Anchored to the left of the toolbar
        self.assertLessEqual(
            popup.frameGeometry().right(), toolbar.frameGeometry().left()
        )

        # Pressing Escape dismisses popup cleanly
        popup.keyPressEvent(
            QKeyEvent(
                QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier
            )
        )
        self.assertFalse(popup.isVisible())

        # Works while another tool is active without altering active_tool
        toolbar.draw_button.click()
        self.assertEqual(toolbar.active_tool, ToolType.DRAW)
        toolbar.crosshair_button.customContextMenuRequested.emit(QPoint(10, 10))
        self.assertTrue(popup.isVisible())
        self.assertEqual(toolbar.active_tool, ToolType.DRAW)
        popup.hide()

    def test_live_slider_updates_already_placed_crosshairs_without_mutating_history(
        self,
    ) -> None:
        app = self._create_app()
        overlay = app.screen_drawing_overlay_window
        toolbar = app.floating_toolbar_window
        overlay.setWindowFlags(Qt.WindowType.Widget)
        overlay.resize(400, 300)

        # Place two crosshairs (one undone to also populate redo stack)
        s1 = FullscreenCrosshairStroke(
            center_point=QPoint(200, 150),
            line_width=12,
            screen_bounds=QRect(0, 0, 400, 300),
        )
        s2 = FullscreenCrosshairStroke(
            center_point=QPoint(100, 100),
            line_width=2,
            screen_bounds=QRect(0, 0, 400, 300),
        )
        app.history.add_stroke(s1)
        app.history.add_stroke(s2)
        overlay.undo()
        self.assertTrue(app.history.can_undo)
        self.assertTrue(app.history.can_redo)
        self.assertEqual(app.history.strokes, (s1,))

        def max_crosshair_alpha() -> int:
            # Sample strictly along the horizontal arm away from the vertical axis at x=200
            img: QImage = overlay.grab().toImage()
            return max(img.pixelColor(x, 150).alpha() for x in range(20, 160, 4))

        alpha_default: int = max_crosshair_alpha()
        self.assertGreater(alpha_default, 180)
        self.assertLess(alpha_default, 240)

        slider = toolbar.crosshair_context_popup.opacity_slider
        label = toolbar.crosshair_context_popup.opacity_value_label
        assert slider is not None and label is not None

        # Lower slider to 30% -> already-placed crosshair immediately dims
        slider.setValue(30)
        self.assertEqual(overlay.crosshair_opacity, 30)
        self.assertEqual(label.text(), "30%")
        alpha_30: int = max_crosshair_alpha()
        self.assertGreater(alpha_30, 40)
        self.assertLess(alpha_30, alpha_default - 80)

        # Lower slider to 0% -> already-placed crosshair becomes completely transparent
        slider.setValue(0)
        self.assertEqual(overlay.crosshair_opacity, 0)
        self.assertEqual(label.text(), "0%")
        self.assertEqual(max_crosshair_alpha(), 0)

        # Raise slider to 100% -> already-placed crosshair reappears fully opaque
        slider.setValue(100)
        self.assertEqual(overlay.crosshair_opacity, 100)
        self.assertEqual(label.text(), "100%")
        alpha_100: int = max_crosshair_alpha()
        self.assertEqual(alpha_100, 255)

        # UndoRedoHistory (undo/redo stacks and stroke list) completely untouched!
        self.assertTrue(app.history.can_undo)
        self.assertTrue(app.history.can_redo)
        self.assertEqual(app.history.undo_count, 1)
        self.assertEqual(app.history.redo_count, 1)
        self.assertEqual(app.history.strokes, (s1,))


class TestMarkingVisibilityTogglesAndHotkeys(OsprTestCase):
    """Widget and integration tests for ADR 13 visibility toggles, eye button, and F5-F8."""

    def _create_app(
        self,
    ) -> tuple[OsprApplication, list[_FakeDaemonListener]]:
        fake_listeners: list[_FakeDaemonListener] = []

        def factory(**kw: Any) -> _FakeDaemonListener:
            listener = _FakeDaemonListener(**kw)
            fake_listeners.append(listener)
            return listener

        hotkey_listener = GlobalHotkeyListener(listener_factory=factory)
        settings_manager, _ = self._create_isolated_settings_manager()
        app = OsprApplication(
            hotkey_listener=hotkey_listener,
            settings_manager=settings_manager,
            enable_file_logging=False,
            install_diagnostic_hooks=False,
        )
        return app, fake_listeners

    @staticmethod
    def _has_painted_pixels(image: QImage, rect: QRect) -> bool:
        for y in range(rect.top(), rect.top() + rect.height(), 2):
            for x in range(rect.left(), rect.left() + rect.width(), 2):
                if image.pixelColor(x, y).alpha() > 20:
                    return True
        return False

    def test_right_click_checkboxes_and_eye_button_hide_unhide_non_destructively(
        self,
    ) -> None:
        app, _ = self._create_app()
        overlay = app.screen_drawing_overlay_window
        toolbar = app.floating_toolbar_window
        overlay.setWindowFlags(Qt.WindowType.Widget)
        overlay.resize(400, 300)
        self.addCleanup(toolbar.close)
        self.addCleanup(overlay.close)

        # Three spatially separated categories: Pen (y=50), Ruler (y=150), Crosshair (y=250)
        pen = StraightLineStroke(QPoint(40, 50), QPoint(180, 50))
        ruler = AxisAlignedRulerStroke(QPoint(40, 150), QPoint(180, 150))
        crosshair = FullscreenCrosshairStroke(
            center_point=QPoint(320, 250),
            line_width=6,
            screen_bounds=QRect(0, 0, 400, 300),
        )
        for s in (pen, ruler, crosshair):
            app.history.add_stroke(s)

        pen_box = QRect(60, 42, 100, 16)
        ruler_box = QRect(60, 142, 100, 16)
        cross_box = QRect(60, 240, 100, 20)

        # Initially all three categories render
        img_all = overlay.grab().toImage()
        self.assertTrue(self._has_painted_pixels(img_all, pen_box))
        self.assertTrue(self._has_painted_pixels(img_all, ruler_box))
        self.assertTrue(self._has_painted_pixels(img_all, cross_box))

        # Right-click each tool button opens its popup without activating tool
        for button, popup in (
            (toolbar.draw_button, toolbar.draw_context_popup),
            (toolbar.ruler_button, toolbar.ruler_context_popup),
            (toolbar.crosshair_button, toolbar.crosshair_context_popup),
        ):
            button.customContextMenuRequested.emit(QPoint(8, 8))
            self.assertTrue(popup.isVisible())
            self.assertIsNone(toolbar.active_tool)

        # Hide Pen via draw_context_popup checkbox
        toolbar.draw_context_popup.hide_checkbox.setChecked(True)
        img_no_pen = overlay.grab().toImage()
        self.assertFalse(self._has_painted_pixels(img_no_pen, pen_box))
        self.assertTrue(self._has_painted_pixels(img_no_pen, ruler_box))
        self.assertTrue(self._has_painted_pixels(img_no_pen, cross_box))

        # Hide Rulers via ruler_context_popup checkbox
        toolbar.ruler_context_popup.hide_checkbox.setChecked(True)
        img_no_pen_ruler = overlay.grab().toImage()
        self.assertFalse(self._has_painted_pixels(img_no_pen_ruler, pen_box))
        self.assertFalse(self._has_painted_pixels(img_no_pen_ruler, ruler_box))
        self.assertTrue(self._has_painted_pixels(img_no_pen_ruler, cross_box))

        # Click hide_all_button -> switches eyeClosed.svg, hides remaining crosshair,
        # preserves active_tool & individual category flags
        toolbar.draw_button.click()
        self.assertEqual(toolbar.active_tool, ToolType.DRAW)
        open_icon_img = toolbar.hide_all_button.icon().pixmap(QSize(28, 28)).toImage()

        toolbar.hide_all_button.click()
        self.assertTrue(toolbar.hide_all_button.isChecked())
        self.assertEqual(toolbar.hide_all_button.accessibleName(), "Show All Markings")
        self.assertIn("Markings hidden", toolbar.hide_all_button.toolTip())
        self.assertEqual(toolbar.active_tool, ToolType.DRAW)
        closed_icon_img = toolbar.hide_all_button.icon().pixmap(QSize(28, 28)).toImage()
        self.assertNotEqual(open_icon_img, closed_icon_img)
        self.assertTrue(
            toolbar.crosshair_context_popup.all_hidden_note_label.isVisible()
        )

        img_hidden_all = overlay.grab().toImage()
        self.assertFalse(self._has_painted_pixels(img_hidden_all, pen_box))
        self.assertFalse(self._has_painted_pixels(img_hidden_all, ruler_box))
        self.assertFalse(self._has_painted_pixels(img_hidden_all, cross_box))

        # Toggle Hide All back OFF -> restores prior per-category state (Pen & Ruler stay hidden, Crosshair returns)
        toolbar.hide_all_button.click()
        self.assertFalse(toolbar.hide_all_button.isChecked())
        self.assertEqual(toolbar.hide_all_button.accessibleName(), "Hide All Markings")
        self.assertEqual(
            overlay.visibility,
            MarkingVisibilityState(hide_all=False, hide_pen=True, hide_rulers=True),
        )
        img_restored = overlay.grab().toImage()
        self.assertFalse(self._has_painted_pixels(img_restored, pen_box))
        self.assertFalse(self._has_painted_pixels(img_restored, ruler_box))
        self.assertTrue(self._has_painted_pixels(img_restored, cross_box))

        # History was never mutated by any visibility toggle
        self.assertEqual(app.history.strokes, (pen, ruler, crosshair))
        self.assertEqual(app.history.undo_count, 3)

    def test_f5_to_f8_hotkeys_eraser_skipping_and_auto_unhide_on_commit(self) -> None:
        app, fake_listeners = self._create_app()
        overlay = app.screen_drawing_overlay_window
        toolbar = app.floating_toolbar_window
        overlay.resize(400, 300)

        pen = StraightLineStroke(QPoint(50, 100), QPoint(150, 100))
        crosshair = FullscreenCrosshairStroke(
            center_point=QPoint(100, 100),
            screen_bounds=QRect(0, 0, 400, 300),
        )
        app.history.add_stroke(pen)
        app.history.add_stroke(crosshair)

        app.global_hotkey_listener.start()
        try:
            thread = fake_listeners[0]

            # F8 hides crosshairs and syncs popup checkbox
            thread.simulate_key_from_thread(keyboard.Key.f8)
            self.qt_app.processEvents()
            self.assertTrue(overlay.visibility.hide_crosshairs)
            self.assertTrue(toolbar.crosshair_context_popup.hide_checkbox.isChecked())

            # Sweeping Eraser over (100, 100) erases visible pen but skips hidden crosshair
            toolbar.eraser_button.click()
            overlay.mousePressEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonPress,
                    QPointF(100, 100),
                    QPointF(100, 100),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            overlay.mouseReleaseEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonRelease,
                    QPointF(100, 100),
                    QPointF(100, 100),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            self.assertEqual(app.history.strokes, (crosshair,))

            # F5 toggles Hide All ON, F6 toggles Hide Pen ON, F7 toggles Hide Rulers ON
            for key in (keyboard.Key.f5, keyboard.Key.f6, keyboard.Key.f7):
                thread.simulate_key_from_thread(key)
            self.qt_app.processEvents()
            self.assertTrue(toolbar.hide_all_button.isChecked())
            self.assertTrue(toolbar.draw_context_popup.hide_checkbox.isChecked())
            self.assertTrue(toolbar.ruler_context_popup.hide_checkbox.isChecked())
            self.assertTrue(toolbar.crosshair_context_popup.hide_checkbox.isChecked())

            # Stamping a new crosshair auto-unhides hide_all and hide_crosshairs,
            # while preserving hide_pen and hide_rulers!
            toolbar.crosshair_button.click()
            overlay.mousePressEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonPress,
                    QPointF(200, 150),
                    QPointF(200, 150),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            self.assertFalse(overlay.visibility.hide_all)
            self.assertFalse(overlay.visibility.hide_crosshairs)
            self.assertTrue(overlay.visibility.hide_pen)
            self.assertTrue(overlay.visibility.hide_rulers)
            self.assertFalse(toolbar.hide_all_button.isChecked())
            self.assertFalse(toolbar.crosshair_context_popup.hide_checkbox.isChecked())
        finally:
            app.global_hotkey_listener.stop()


class TestSingleScreenCrosshairBounds(OsprTestCase):
    """Widget and rendering tests for ADR 14 single-screen crosshair confinement."""

    def test_dual_monitor_clipping_for_standard_wide_preview_and_eraser(self) -> None:
        mon1 = QRect(0, 0, 400, 300)
        mon2 = QRect(400, 0, 400, 300)

        overlay = ScreenDrawingOverlayWindow()
        overlay.setWindowFlags(Qt.WindowType.Widget)
        overlay.resize(800, 300)

        def fake_display_context(point: QPoint) -> DisplayContext:
            bounds = mon1 if point.x() < 400 else mon2
            return DisplayContext(
                screen=None, screen_bounds=bounds, device_pixel_ratio=1.0
            )

        with patch.object(
            overlay,
            "_resolve_display_context",
            side_effect=fake_display_context,
        ):
            overlay.set_active_tool(ToolType.CROSSHAIR)

            # 1. Click standard 2px crosshair on Monitor 1 -> stores mon1 screen_bounds
            overlay.mousePressEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonPress,
                    QPointF(200, 150),
                    QPointF(200, 150),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            self.assertEqual(len(overlay.history.strokes), 1)
            thin = overlay.history.strokes[0]
            self.assertIsInstance(thin, FullscreenCrosshairStroke)
            assert isinstance(thin, FullscreenCrosshairStroke)
            self.assertEqual(thin.screen_bounds, mon1)

            # 2. Zoom to max 3600px and hover on Monitor 1 -> preview stays strictly on Monitor 1
            overlay.wheelEvent(_make_wheel_event(QPointF(360, 150), 120 * 25))
            self.assertEqual(overlay.crosshair_tool.line_width, 3600)
            img_preview: QImage = overlay.grab().toImage()
            # Monitor 1 has purple preview; Monitor 2 has zero purple pixels (only <=1 interactive hit fill)
            self.assertGreater(img_preview.pixelColor(200, 150).blue(), 100)
            for y in range(0, 300, 15):
                for x in range(400, 800, 15):
                    px = img_preview.pixelColor(x, y)
                    self.assertLessEqual(
                        px.alpha(), 1, f"Preview leaked onto Mon2 at ({x},{y})"
                    )

            # 3. Stamp 3600px crosshair on Monitor 1, return to STANDBY -> Monitor 2 alpha == 0 everywhere
            overlay.mousePressEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonPress,
                    QPointF(360, 150),
                    QPointF(360, 150),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            wide = overlay.history.strokes[1]
            self.assertIsInstance(wide, FullscreenCrosshairStroke)
            assert isinstance(wide, FullscreenCrosshairStroke)
            self.assertEqual(wide.line_width, 3600)
            self.assertEqual(wide.screen_bounds, mon1)

            overlay.set_active_tool(None)  # STANDBY (alpha == 0 on untouched pixels)
            img_committed: QImage = overlay.grab().toImage()
            # Monitor 1 is painted right up to x=399
            self.assertGreater(img_committed.pixelColor(399, 150).alpha(), 150)
            # Every pixel on Monitor 2 (x=400..799) has alpha == 0
            for y in range(0, 300, 5):
                for x in range(400, 800, 5):
                    self.assertEqual(
                        img_committed.pixelColor(x, y).alpha(),
                        0,
                        f"Committed 3600px crosshair bled onto Mon2 at ({x},{y})",
                    )

            # 4. Sweeping Eraser across Monitor 2 does NOT erase Monitor 1's crosshairs
            overlay.set_active_tool(ToolType.ERASER)
            overlay.mousePressEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonPress,
                    QPointF(450, 150),
                    QPointF(450, 150),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            overlay.mouseMoveEvent(
                QMouseEvent(
                    QEvent.Type.MouseMove,
                    QPointF(750, 150),
                    QPointF(750, 150),
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            overlay.mouseReleaseEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonRelease,
                    QPointF(750, 150),
                    QPointF(750, 150),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            self.assertEqual(len(overlay.history.strokes), 2)

            # 5. Live opacity + visibility toggle compose cleanly with clipped 3600px crosshair
            overlay.set_active_tool(None)
            default_alpha: int = overlay.grab().toImage().pixelColor(50, 50).alpha()
            overlay.set_crosshair_opacity(30)
            img_dim = overlay.grab().toImage()
            dim_alpha: int = img_dim.pixelColor(50, 50).alpha()
            self.assertGreater(dim_alpha, 40)
            self.assertLess(dim_alpha, default_alpha - 60)
            self.assertEqual(img_dim.pixelColor(400, 150).alpha(), 0)

            overlay.set_hide_crosshairs(True)
            img_hidden = overlay.grab().toImage()
            self.assertEqual(img_hidden.pixelColor(50, 50).alpha(), 0)
            self.assertEqual(img_hidden.pixelColor(200, 150).alpha(), 0)
            self.assertEqual(img_hidden.pixelColor(400, 150).alpha(), 0)


class TestSectionEraserIntegration(OsprTestCase):
    """GUI and integration tests for ADR 4 section eraser, slider popup, and Alt+Right-Drag."""

    def _create_app(self) -> OsprApplication:
        hotkey_listener = GlobalHotkeyListener(
            listener_factory=lambda **kw: _FakeDaemonListener(**kw)
        )
        settings_manager, _ = self._create_isolated_settings_manager()
        return OsprApplication(
            hotkey_listener=hotkey_listener,
            settings_manager=settings_manager,
            enable_file_logging=False,
            install_diagnostic_hooks=False,
        )

    def test_slider_popup_wheel_and_alt_right_drag_stay_in_sync(self) -> None:
        app = self._create_app()
        overlay = app.screen_drawing_overlay_window
        toolbar = app.floating_toolbar_window
        self.addCleanup(toolbar.close)
        self.addCleanup(overlay.close)

        toolbar.move(420, 120)
        toolbar.show()
        overlay.resize(400, 300)
        self.qt_app.processEvents()

        # Right-clicking section_eraser_button opens left-anchored SectionEraserPopup
        toolbar.section_eraser_button.customContextMenuRequested.emit(QPoint(10, 10))
        self.qt_app.processEvents()
        popup: SectionEraserPopup = toolbar.section_eraser_context_popup
        self.assertTrue(popup.isVisible())
        self.assertIsNone(toolbar.active_tool)
        self.assertEqual(popup.radius_slider.value(), 12)
        self.assertEqual(popup.radius_value_label.text(), "12 px")
        self.assertEqual(popup.radius_slider.accessibleName(), "Section Eraser Radius")
        self.assertLessEqual(
            popup.frameGeometry().right(), toolbar.frameGeometry().left()
        )

        # Slider updates overlay radius and preview ring immediately
        popup.radius_slider.setValue(36)
        self.assertEqual(overlay.section_eraser_radius, 36.0)
        self.assertEqual(popup.radius_value_label.text(), "36 px")
        popup.keyPressEvent(
            QKeyEvent(
                QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier
            )
        )
        self.assertFalse(popup.isVisible())

        # Activate section eraser and scroll without Ctrl -> adjusts +/- 2 px & syncs slider
        toolbar.section_eraser_button.click()
        self.assertEqual(overlay.active_tool, ToolType.SECTION_ERASER)
        ev_up = _make_wheel_event(
            QPointF(200, 150), 240, modifiers=Qt.KeyboardModifier.NoModifier
        )
        ev_up.ignore()
        overlay.wheelEvent(ev_up)
        self.assertTrue(ev_up.isAccepted())
        self.assertEqual(overlay.section_eraser_radius, 40.0)
        self.assertEqual(popup.radius_slider.value(), 40)
        self.assertEqual(popup.radius_value_label.text(), "40 px")

        ev_down = _make_wheel_event(
            QPointF(200, 150), -120, modifiers=Qt.KeyboardModifier.NoModifier
        )
        overlay.wheelEvent(ev_down)
        self.assertEqual(overlay.section_eraser_radius, 38.0)
        self.assertEqual(popup.radius_slider.value(), 38)

        # Alt + Right-Click drag enlarges outward, shrinks inward, never erases strokes
        line = StraightLineStroke(QPoint(50, 150), QPoint(350, 150))
        app.history.add_stroke(line)
        overlay.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(200, 150),
                QPointF(200, 150),
                Qt.MouseButton.RightButton,
                Qt.MouseButton.RightButton,
                Qt.KeyboardModifier.AltModifier,
            )
        )
        self.assertTrue(overlay.section_eraser_tool.is_resizing_radius)
        overlay.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(230, 150),
                QPointF(230, 150),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.RightButton,
                Qt.KeyboardModifier.AltModifier,
            )
        )
        self.assertEqual(overlay.section_eraser_radius, 68.0)
        self.assertEqual(popup.radius_slider.value(), 68)
        overlay.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(190, 150),
                QPointF(190, 150),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.RightButton,
                Qt.KeyboardModifier.AltModifier,
            )
        )
        self.assertEqual(overlay.section_eraser_radius, 28.0)
        self.assertEqual(popup.radius_slider.value(), 28)

        # Stroke was NOT erased during Alt+Right-Drag
        self.assertEqual(app.history.strokes, (line,))

        # Escape cancels resize and restores radius from before Alt+Right-Press (38.0)
        overlay.keyPressEvent(
            QKeyEvent(
                QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier
            )
        )
        self.assertFalse(overlay.section_eraser_tool.is_resizing_radius)
        self.assertEqual(overlay.section_eraser_radius, 38.0)
        self.assertEqual(popup.radius_slider.value(), 38)

        # Normal Alt+Right-Drag release keeps resized radius
        overlay.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(200, 150),
                QPointF(200, 150),
                Qt.MouseButton.RightButton,
                Qt.MouseButton.RightButton,
                Qt.KeyboardModifier.AltModifier,
            )
        )
        overlay.mouseReleaseEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                QPointF(180, 150),
                QPointF(180, 150),
                Qt.MouseButton.RightButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.AltModifier,
            )
        )
        self.assertFalse(overlay.section_eraser_tool.is_resizing_radius)
        self.assertEqual(overlay.section_eraser_radius, 18.0)
        self.assertEqual(popup.radius_slider.value(), 18)

    def test_rendered_section_cut_crosshair_opacity_and_dual_monitor_clip(self) -> None:
        mon1 = QRect(0, 0, 400, 300)
        overlay = ScreenDrawingOverlayWindow()
        overlay.setWindowFlags(Qt.WindowType.Widget)
        overlay.resize(800, 300)
        overlay.set_section_eraser_radius(15.0)

        # Wide 50px crosshair confined to Monitor 1 (edge sits at x=399 next to Monitor 2)
        wide = FullscreenCrosshairStroke(
            center_point=QPoint(350, 150),
            line_width=50,
            screen_bounds=mon1,
        )
        # Thin 2px crosshair confined to Monitor 1
        thin = FullscreenCrosshairStroke(
            center_point=QPoint(100, 150),
            line_width=2,
            screen_bounds=mon1,
        )
        overlay.history.add_stroke(wide)
        overlay.history.add_stroke(thin)

        # Section-erase at (100, 60) -> materializes thin's vertical arm & cuts a visible gap
        # and slices wide's vertical arm? Wait: wide's horizontal arm is at y=150 (dist 90 > 39)
        overlay.set_active_tool(ToolType.SECTION_ERASER)
        overlay.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(100, 60),
                QPointF(100, 60),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        overlay.mouseReleaseEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                QPointF(100, 60),
                QPointF(100, 60),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        self.assertTrue(
            any(isinstance(s, CrosshairSegmentStroke) for s in overlay.history.strokes)
        )
        # Also section-erase wide crosshair's horizontal arm at (220, 150)
        overlay.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(220, 150),
                QPointF(220, 150),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        overlay.mouseReleaseEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                QPointF(220, 150),
                QPointF(220, 150),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        overlay.set_active_tool(None)

        # Materialized wide crosshair keeps clean cut gap at (220, 150) and zero bleed onto Mon 2
        img = overlay.grab().toImage()
        self.assertEqual(img.pixelColor(220, 150).alpha(), 0)
        self.assertEqual(img.pixelColor(100, 60).alpha(), 0)
        # FlatCap stops cleanly at x=399.0 (pixel 398 is fully painted inside Mon 1)
        self.assertGreater(img.pixelColor(398, 150).alpha(), 150)
        for y in range(0, 300, 20):
            for x in range(400, 800, 20):
                self.assertEqual(img.pixelColor(x, y).alpha(), 0)

        # Live opacity and hide crosshairs toggle affect CrosshairSegmentStroke too
        overlay.set_crosshair_opacity(0)
        img_zero = overlay.grab().toImage()
        self.assertEqual(img_zero.pixelColor(100, 20).alpha(), 0)
        self.assertEqual(img_zero.pixelColor(390, 150).alpha(), 0)

        overlay.set_crosshair_opacity(100)
        overlay.set_hide_crosshairs(True)
        img_hidden = overlay.grab().toImage()
        self.assertEqual(img_hidden.pixelColor(100, 20).alpha(), 0)
        self.assertEqual(img_hidden.pixelColor(390, 150).alpha(), 0)

        # Undo twice restores original FullscreenCrosshairStrokes
        overlay.set_hide_crosshairs(False)
        overlay.undo()
        overlay.undo()
        self.assertEqual(overlay.history.strokes, (wide, thin))

        # SectionEraserTool export smoke check
        self.assertIsInstance(overlay.section_eraser_tool, SectionEraserTool)


class TestPenAndRulerSizingIntegration(OsprTestCase):
    """GUI and integration tests for ADR 16 pen/ruler size sliders, scroll, and Alt+Right-Drag."""

    def _create_app(self) -> OsprApplication:
        hotkey_listener = GlobalHotkeyListener(
            listener_factory=lambda **kw: _FakeDaemonListener(**kw)
        )
        settings_manager, _ = self._create_isolated_settings_manager()
        return OsprApplication(
            hotkey_listener=hotkey_listener,
            settings_manager=settings_manager,
            enable_file_logging=False,
            install_diagnostic_hooks=False,
        )

    def test_pen_and_ruler_sliders_wheel_alt_right_drag_and_history_safety(
        self,
    ) -> None:
        app = self._create_app()
        overlay = app.screen_drawing_overlay_window
        toolbar = app.floating_toolbar_window
        self.addCleanup(toolbar.close)
        self.addCleanup(overlay.close)

        toolbar.move(420, 120)
        toolbar.show()
        overlay.resize(400, 300)
        self.qt_app.processEvents()

        # Verify Draw & Ruler popups carry size sliders above hide checkboxes
        draw_popup = toolbar.draw_context_popup
        ruler_popup = toolbar.ruler_context_popup
        assert draw_popup.size_slider is not None
        assert draw_popup.size_value_label is not None
        assert ruler_popup.size_slider is not None
        assert ruler_popup.size_value_label is not None
        self.assertEqual(draw_popup.size_slider.value(), 3)
        self.assertEqual(draw_popup.size_value_label.text(), "3 px")
        self.assertEqual(ruler_popup.size_slider.value(), 3)
        self.assertEqual(ruler_popup.size_value_label.text(), "3 px")

        # Adjusting sliders syncs overlay without mutating UndoRedoHistory
        draw_popup.size_slider.setValue(18)
        ruler_popup.size_slider.setValue(12)
        self.assertEqual(overlay.pen_line_width, 18)
        self.assertEqual(overlay.ruler_line_width, 12)
        self.assertFalse(app.history.can_undo)
        self.assertFalse(app.history.can_redo)

        # Mouse wheel (without Ctrl) updates active tool size & syncs slider
        toolbar.draw_button.click()
        overlay.wheelEvent(
            _make_wheel_event(
                QPointF(150, 150), 240, modifiers=Qt.KeyboardModifier.NoModifier
            )
        )
        self.assertEqual(overlay.pen_line_width, 20)
        self.assertEqual(draw_popup.size_slider.value(), 20)

        # Alt + Right-Click drag resizes Pen live; Esc cancels & restores pre-drag width
        overlay.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(200, 150),
                QPointF(200, 150),
                Qt.MouseButton.RightButton,
                Qt.MouseButton.RightButton,
                Qt.KeyboardModifier.AltModifier,
            )
        )
        self.assertTrue(overlay.pen_size_controller.is_resizing)
        overlay.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(220, 150),  # dx=30 -> diameter 60
                QPointF(220, 150),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.RightButton,
                Qt.KeyboardModifier.AltModifier,
            )
        )
        self.assertEqual(overlay.pen_line_width, 60)
        self.assertEqual(draw_popup.size_slider.value(), 60)
        self.assertEqual(app.history.strokes, ())

        overlay.keyPressEvent(
            QKeyEvent(
                QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier
            )
        )
        self.assertFalse(overlay.pen_size_controller.is_resizing)
        self.assertEqual(overlay.pen_line_width, 20)
        self.assertEqual(draw_popup.size_slider.value(), 20)

        # Drawing commits a FreehandStroke carrying line_width=20
        overlay.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(50, 80),
                QPointF(50, 80),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        overlay.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(200, 80),
                QPointF(200, 80),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        overlay.mouseReleaseEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                QPointF(200, 80),
                QPointF(200, 80),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        committed_pen = app.history.strokes[-1]
        self.assertIsInstance(committed_pen, FreehandStroke)
        assert isinstance(committed_pen, FreehandStroke)
        self.assertEqual(committed_pen.line_width, 20)

        # Ruler wheel + Alt + Right-Click release keeps resized width and stamps wide ruler
        toolbar.ruler_button.click()
        overlay.wheelEvent(
            _make_wheel_event(
                QPointF(150, 150), 120, modifiers=Qt.KeyboardModifier.NoModifier
            )
        )
        self.assertEqual(overlay.ruler_line_width, 13)
        self.assertEqual(ruler_popup.size_slider.value(), 13)

        overlay.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(200, 200),
                QPointF(200, 200),
                Qt.MouseButton.RightButton,
                Qt.MouseButton.RightButton,
                Qt.KeyboardModifier.AltModifier,
            )
        )
        overlay.mouseReleaseEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                QPointF(214, 200),  # round(13 / 2.0)=6 -> dx=20 -> diameter=40
                QPointF(214, 200),
                Qt.MouseButton.RightButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.AltModifier,
            )
        )
        self.assertEqual(overlay.ruler_line_width, 40)
        self.assertEqual(ruler_popup.size_slider.value(), 40)

        overlay.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(40, 220),
                QPointF(40, 220),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        overlay.mouseReleaseEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                QPointF(240, 220),
                QPointF(240, 220),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        committed_ruler = app.history.strokes[-1]
        self.assertIsInstance(committed_ruler, AxisAlignedRulerStroke)
        assert isinstance(committed_ruler, AxisAlignedRulerStroke)
        self.assertEqual(committed_ruler.line_width, 40)

    def test_rendered_pen_and_ruler_widths_scale_visibly_and_stay_independent(
        self,
    ) -> None:
        overlay = ScreenDrawingOverlayWindow()
        overlay.setWindowFlags(Qt.WindowType.Widget)
        overlay.resize(400, 300)
        overlay.history.add_stroke(
            StraightLineStroke(QPoint(40, 60), QPoint(320, 60), line_width=3)
        )
        overlay.history.add_stroke(
            StraightLineStroke(QPoint(40, 140), QPoint(320, 140), line_width=24)
        )
        overlay.history.add_stroke(
            AxisAlignedRulerStroke(QPoint(40, 220), QPoint(320, 220), line_width=20)
        )

        # Changing live pen/ruler sizes does not retroactively mutate existing strokes
        overlay.set_pen_line_width(40)
        overlay.set_ruler_line_width(4)

        img = overlay.grab().toImage()

        def thickness_at(y_center: int) -> int:
            return sum(
                1
                for y in range(max(0, y_center - 25), min(300, y_center + 26))
                if img.pixelColor(180, y).alpha() > 100
            )

        thin_h = thickness_at(60)
        thick_h = thickness_at(140)
        ruler_h = thickness_at(220)
        self.assertLessEqual(thin_h, 5)
        self.assertGreaterEqual(thick_h, 22)
        self.assertGreaterEqual(ruler_h, 18)

    def test_draw_mid_drag_resize_and_width_change_repaint_active_stroke(
        self,
    ) -> None:
        overlay = ScreenDrawingOverlayWindow()
        overlay.setWindowFlags(Qt.WindowType.Widget)
        overlay.resize(600, 400)
        overlay.set_active_tool(ToolType.DRAW)

        dirty_rects: list[QRect] = []
        original_update_dirty_rect = overlay._update_dirty_rect

        def capture_dirty_rect(rect: QRect) -> None:
            if not rect.isEmpty():
                dirty_rects.append(QRect(rect))
            original_update_dirty_rect(rect)

        with patch.object(
            overlay, "_update_dirty_rect", side_effect=capture_dirty_rect
        ):
            # Begin a left-drag straight/freehand stroke spanning x=40..320
            overlay.mousePressEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonPress,
                    QPointF(40, 120),
                    QPointF(40, 120),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            overlay.mouseMoveEvent(
                QMouseEvent(
                    QEvent.Type.MouseMove,
                    QPointF(320, 120),
                    QPointF(320, 120),
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )

            # Mid-drag wheel scroll widens stroke and must repaint from drag start to cursor
            dirty_rects.clear()
            overlay.wheelEvent(
                _make_wheel_event(
                    QPointF(320, 120), 120, modifiers=Qt.KeyboardModifier.NoModifier
                )
            )
            self.assertEqual(overlay.pen_line_width, 4)
            self.assertTrue(
                any(
                    r.contains(QPoint(40, 120)) and r.contains(QPoint(320, 120))
                    for r in dirty_rects
                )
            )

            # Mid-drag programmatic width change must also repaint the active stroke bounds
            dirty_rects.clear()
            overlay.set_pen_line_width(24)
            self.assertTrue(
                any(
                    r.contains(QPoint(40, 120)) and r.contains(QPoint(320, 120))
                    for r in dirty_rects
                )
            )

            # Alt + Right-Click during an active drag cancels and repaints the abandoned path
            dirty_rects.clear()
            overlay.mousePressEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonPress,
                    QPointF(320, 120),
                    QPointF(320, 120),
                    Qt.MouseButton.RightButton,
                    Qt.MouseButton.RightButton,
                    Qt.KeyboardModifier.AltModifier,
                )
            )
            self.assertTrue(overlay.pen_size_controller.is_resizing)
            self.assertTrue(
                any(
                    r.contains(QPoint(40, 120)) and r.contains(QPoint(320, 120))
                    for r in dirty_rects
                )
            )

    def test_rendered_section_eraser_carves_wide_strokes_at_eraser_radius(
        self,
    ) -> None:
        overlay = ScreenDrawingOverlayWindow()
        overlay.setWindowFlags(Qt.WindowType.Widget)
        overlay.resize(500, 360)
        wide_pen = FreehandStroke(
            points=(QPoint(60, 100), QPoint(420, 100)),
            line_width=100,
        )
        wide_ruler = AxisAlignedRulerStroke(
            QPoint(60, 260), QPoint(420, 260), is_vertical=False, line_width=100
        )
        overlay.history.add_stroke(wide_pen)
        overlay.history.add_stroke(wide_ruler)
        overlay.set_active_tool(ToolType.SECTION_ERASER)

        # Carve a tiny 2px-radius hole at x=160 and a large 30px-radius hole at x=320
        overlay.set_section_eraser_radius(2.0)
        for pos in (QPointF(160, 100), QPointF(160, 260)):
            overlay.mousePressEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonPress,
                    pos,
                    pos,
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            overlay.mouseReleaseEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonRelease,
                    pos,
                    pos,
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )

        overlay.set_section_eraser_radius(30.0)
        for pos in (QPointF(320, 100), QPointF(320, 260)):
            overlay.mousePressEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonPress,
                    pos,
                    pos,
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            overlay.mouseReleaseEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonRelease,
                    pos,
                    pos,
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )

        overlay.set_active_tool(None)
        img = overlay.grab().toImage()

        for y_center in (100, 260):
            # Inside both holes is completely transparent
            self.assertEqual(img.pixelColor(160, y_center).alpha(), 0)
            self.assertEqual(img.pixelColor(320, y_center).alpha(), 0)

            # Vertical transparent span at x=160 (~4px) is dramatically smaller than at x=320 (~60px)
            small_clear = sum(
                1
                for y in range(y_center - 45, y_center + 46)
                if img.pixelColor(160, y).alpha() == 0
            )
            large_clear = sum(
                1
                for y in range(y_center - 45, y_center + 46)
                if img.pixelColor(320, y).alpha() == 0
            )
            self.assertLessEqual(small_clear, 6)
            self.assertGreaterEqual(large_clear, 54)
            # Outer rim at x=160 stays solid above and below the tiny 2px hole
            self.assertGreater(img.pixelColor(160, y_center - 30).alpha(), 200)
            self.assertGreater(img.pixelColor(160, y_center + 30).alpha(), 200)

        # Undo four times restores original untouched wide strokes
        for _ in range(4):
            overlay.undo()
        self.assertEqual(overlay.history.strokes, (wide_pen, wide_ruler))


class TestSettingsDialogAndAboutIntegration(OsprTestCase):
    """GUI & integration tests for ADRs 5 & 6, Keybinds tab, and Home Page link."""

    def _create_app(
        self,
    ) -> tuple[OsprApplication, list[_FakeDaemonListener], Path]:
        fake_listeners: list[_FakeDaemonListener] = []

        def factory(**kw: Any) -> _FakeDaemonListener:
            listener = _FakeDaemonListener(**kw)
            fake_listeners.append(listener)
            return listener

        hotkey_listener = GlobalHotkeyListener(listener_factory=factory)
        settings_manager, config_dir = self._create_isolated_settings_manager()
        app = OsprApplication(
            hotkey_listener=hotkey_listener,
            settings_manager=settings_manager,
            enable_file_logging=False,
            install_diagnostic_hooks=False,
        )
        self.addCleanup(app.logging_controller.shutdown)
        self.addCleanup(app._close_settings_dialog)
        self.addCleanup(app.floating_toolbar_window.close)
        self.addCleanup(app.screen_drawing_overlay_window.close)
        return app, fake_listeners, config_dir

    def test_toolbar_settings_button_layout_signal_and_hotkey_boundary(self) -> None:
        app, _, _ = self._create_app()
        toolbar = app.floating_toolbar_window
        toolbar.show()
        self.qt_app.processEvents()

        # organizationName must remain unset so AppConfigLocation avoids OSPR/OSPR
        self.assertEqual(self.qt_app.organizationName(), "")
        self.assertEqual(self.qt_app.applicationName(), "OSPR")

        # settings_button is non-checkable, has SVG icon, tooltip "Settings",
        # and sits in the bottom utility group below a second horizontal separator
        btn = toolbar.settings_button
        self.assertFalse(btn.isCheckable())
        self.assertEqual(btn.toolTip(), "Settings")
        self.assertEqual(btn.accessibleName(), "Settings")
        self.assertFalse(btn.icon().isNull())
        self.assertTrue(btn.shortcut().isEmpty())
        self.assertGreater(btn.y(), toolbar.clear_all_button.y())

        hlines = [
            frame
            for frame in toolbar.findChildren(
                QFrame,
                options=Qt.FindChildOption.FindDirectChildrenOnly,
            )
            if frame.frameShape() == QFrame.Shape.HLine
        ]
        self.assertEqual(len(hlines), 2)
        self.assertGreater(btn.y(), hlines[1].y())
        self.assertGreater(toolbar.presets_button.y(), hlines[1].y())
        self.assertGreater(btn.y(), toolbar.presets_button.y())
        self.assertFalse(toolbar.presets_button.isCheckable())
        self.assertGreater(hlines[1].y(), toolbar.clear_all_button.y())

        # GlobalHotkeyListener remains strictly limited to the 8 F1-F8 keys
        self.assertEqual(
            len(dataclasses.fields(app.global_hotkey_listener.bindings)), 8
        )

    def test_settings_dialog_lifecycle_standby_auto_hide_and_visibility_hotkeys(
        self,
    ) -> None:
        app, fake_listeners, _ = self._create_app()
        overlay = app.screen_drawing_overlay_window
        toolbar = app.floating_toolbar_window

        # Lazily instantiated: not created until first requested
        self.assertIsNone(app.settings_dialog)

        # Activate Draw mode, then click Settings -> returns to STANDBY and opens dialog
        toolbar.select_tool(ToolType.DRAW)
        self.assertEqual(overlay.mode, OverlayMode.INTERACTIVE)

        toolbar.settings_button.click()
        self.qt_app.processEvents()

        dialog: SettingsDialog | None = app.settings_dialog
        self.assertIsNotNone(dialog)
        assert dialog is not None
        self.assertTrue(dialog.isVisible())
        self.assertFalse(dialog.isModal())
        self.assertTrue(bool(dialog.windowFlags() & Qt.WindowType.WindowStaysOnTopHint))
        self.assertIsNone(toolbar.active_tool)
        self.assertEqual(overlay.mode, OverlayMode.STANDBY)

        # Clicking Settings again reuses the single modeless dialog instance
        toolbar.settings_button.click()
        self.qt_app.processEvents()
        self.assertIs(app.settings_dialog, dialog)
        self.assertTrue(dialog.isVisible())

        # Visibility hotkeys (F5-F8) do NOT enter INTERACTIVE and leave Settings open
        app.global_hotkey_listener.start()
        try:
            thread = fake_listeners[0]
            for vis_key in (
                keyboard.Key.f5,
                keyboard.Key.f6,
                keyboard.Key.f7,
                keyboard.Key.f8,
            ):
                thread.simulate_key_from_thread(vis_key)
                self.qt_app.processEvents()
                self.assertEqual(overlay.mode, OverlayMode.STANDBY)
                self.assertTrue(dialog.isVisible())

            # Interactive hotkeys (F1, F2, F4) hide SettingsDialog automatically
            for tool_key in (keyboard.Key.f1, keyboard.Key.f2, keyboard.Key.f4):
                toolbar.settings_button.click()
                self.qt_app.processEvents()
                self.assertTrue(dialog.isVisible())

                thread.simulate_key_from_thread(tool_key)
                self.qt_app.processEvents()
                self.assertEqual(overlay.mode, OverlayMode.INTERACTIVE)
                self.assertFalse(dialog.isVisible())

                # Toggle tool off via hotkey
                thread.simulate_key_from_thread(tool_key)
                self.qt_app.processEvents()
                self.assertEqual(overlay.mode, OverlayMode.STANDBY)

            # Selecting a tool via toolbar button also auto-hides SettingsDialog
            toolbar.settings_button.click()
            self.qt_app.processEvents()
            self.assertTrue(dialog.isVisible())
            toolbar.eraser_button.click()
            self.qt_app.processEvents()
            self.assertEqual(overlay.mode, OverlayMode.INTERACTIVE)
            self.assertFalse(dialog.isVisible())

            # Re-open and verify aboutToQuit closes dialog and stops hotkeys cleanly
            toolbar.settings_button.click()
            self.qt_app.processEvents()
            self.assertTrue(dialog.isVisible())
            app._on_about_to_quit()
            self.qt_app.processEvents()
            self.assertFalse(dialog.isVisible())
            self.assertFalse(app.global_hotkey_listener.is_listening)
        finally:
            app.global_hotkey_listener.stop()

    def test_settings_dialog_tabs_live_sync_reset_and_history_isolation(self) -> None:
        app, _, config_dir = self._create_app()
        presets_dir = config_dir / "presets"
        presets_dir.mkdir(parents=True)
        preset_slot = presets_dir / "slot_01.ospr.json"
        preset_slot.write_text('{"slot": 1}', encoding="utf-8")

        app.history.add_stroke(
            StraightLineStroke(start_point=QPoint(10, 20), end_point=QPoint(110, 20))
        )

        dialog = app.open_settings_dialog()
        self.qt_app.processEvents()

        # Verify 3 top-level tabs and compact footer
        self.assertEqual(dialog.tab_widget.count(), 3)
        self.assertEqual(dialog.tab_widget.tabText(0), "General")
        self.assertEqual(dialog.tab_widget.tabText(1), "Keybinds")
        self.assertEqual(dialog.tab_widget.tabText(2), "About")
        self.assertIn("v", dialog.version_footer_label.text())

        # Live sync from SettingsManager.update()
        app.settings_manager.update(
            theme=ThemeMode.LIGHT,
            toolbar_size=ToolbarSize.EXTRA_LARGE,
        )
        self.qt_app.processEvents()
        self.assertEqual(dialog.theme_value_label.text(), "Light")
        self.assertIn("Extra Large", dialog.toolbar_size_value_label.text())

        # Reset to Defaults restores defaults, preserves presets, and isolates history
        dialog.reset_defaults_button.click()
        self.qt_app.processEvents()
        self.assertEqual(app.settings_manager.settings, AppSettings())
        self.assertEqual(dialog.theme_value_label.text(), "Dark")
        self.assertIn("Medium", dialog.toolbar_size_value_label.text())
        self.assertTrue(dialog.reset_feedback_label.isVisible())
        self.assertTrue(preset_slot.is_file())
        self.assertEqual(len(app.history.strokes), 1)
        self.assertTrue(app.history.can_undo)

        # Close button closes the modeless dialog cleanly
        dialog.close_button.click()
        self.qt_app.processEvents()
        self.assertFalse(dialog.isVisible())

    def test_keybinds_tab_and_offline_about_tab_with_home_page_and_logo(self) -> None:
        app, _, config_dir = self._create_app()
        dialog = app.open_settings_dialog()
        self.qt_app.processEvents()

        # Verify Keybinds tab completeness
        keybinds_tab = dialog.keybinds_tab
        self.assertEqual(len(keybinds_tab.groups), 3)
        self.assertIn("Ctrl+Z", keybinds_tab.note_label.text())

        # Verify About tab uses strictly native widgets (zero QWebEngineView)
        about_tab: AboutTab = dialog.about_tab
        for child in about_tab.findChildren(QWidget):
            self.assertNotIn("WebEngine", type(child).__name__)

        # Verify 64x64 OSPR LOGO.svg renders crisp tinted pixels
        logo_pixmap = render_tinted_logo_pixmap()
        self.assertFalse(logo_pixmap.isNull())
        self.assertEqual(logo_pixmap.size(), QSize(64, 64))
        logo_img = logo_pixmap.toImage()
        non_transparent = sum(
            1
            for y in range(logo_img.height())
            for x in range(logo_img.width())
            if logo_img.pixelColor(x, y).alpha() > 40
        )
        self.assertGreater(non_transparent, 150)

        # Verify Home Page and Source Code links are visible, selectable,
        # and only invoke QDesktopServices.openUrl on explicit user activation
        self.assertIn("Home Page", about_tab.home_page_label.text())
        self.assertIn(HOME_PAGE_URL, about_tab.home_page_label.text())
        self.assertFalse(about_tab.home_page_label.openExternalLinks())
        self.assertIn("Source Code", about_tab.source_link_label.text())
        self.assertNotIn("Corresponding Source", about_tab.source_link_label.text())
        self.assertIn(SOURCE_REPOSITORY_URL, about_tab.source_link_label.text())

        with patch.object(
            QDesktopServices, "openUrl", return_value=True
        ) as mock_open_url:
            about_tab.home_page_label.linkActivated.emit(HOME_PAGE_URL)
            mock_open_url.assert_called_once_with(QUrl(HOME_PAGE_URL))
            mock_open_url.reset_mock()
            # Non-allowlisted URLs are ignored by _open_external_url
            about_tab.home_page_label.linkActivated.emit("https://example.invalid/")
            mock_open_url.assert_not_called()

        # Verify all 5 About sub-tabs (License, Third-Party, Deployment, Privacy, Diagnostics)
        self.assertEqual(about_tab.sub_tabs.count(), 5)
        self.assertIn("ABSOLUTELY NO WARRANTY", about_tab.legal_notice_label.text())
        self.assertIn("Sections 15–16", about_tab.legal_notice_label.text())
        self.assertNotIn("§", about_tab.legal_notice_label.text())
        self.assertIn("Source Code", about_tab.legal_notice_label.text())
        self.assertNotIn("Corresponding Source", about_tab.legal_notice_label.text())
        self.assertIn(HOME_PAGE_URL, about_tab.legal_notice_label.text())
        self.assertIn(
            "GNU GENERAL PUBLIC LICENSE", about_tab.license_text_edit.toPlainText()
        )
        self.assertIn(
            "PySide6-Essentials", about_tab.third_party_text_edit.toPlainText()
        )
        self.assertIn("Wayland", about_tab.deployment_text_edit.toPlainText())
        self.assertEqual(about_tab.config_path_edit.text(), str(config_dir))
        self.assertIn(str(config_dir), about_tab.privacy_text_edit.toPlainText())
        self.assertIn(
            "not constitute formal legal advice",
            about_tab.privacy_text_edit.toPlainText().lower(),
        )

        # Verify Copy Path and Copy Build Info clipboard actions
        clipboard = QApplication.clipboard()
        assert clipboard is not None
        about_tab.copy_path_button.click()
        self.assertEqual(clipboard.text(), str(config_dir))

        about_tab.copy_build_info_button.click()
        self.assertIn("OSPR ", clipboard.text())

        # Verify memory-only AboutTab disables Copy Path cleanly
        memory_about = AboutTab(config_dir=None)
        self.addCleanup(memory_about.close)
        self.assertFalse(memory_about.copy_path_button.isEnabled())
        self.assertIn("memory-only", memory_about.config_path_edit.text().lower())

    def test_closing_settings_dialog_does_not_quit_application(self) -> None:
        app, _, _ = self._create_app()
        overlay = app.screen_drawing_overlay_window
        toolbar = app.floating_toolbar_window
        overlay.show()
        toolbar.show()
        self.qt_app.processEvents()

        last_window_closed_events: list[bool] = []

        def on_last_window_closed() -> None:
            last_window_closed_events.append(True)

        self.qt_app.lastWindowClosed.connect(on_last_window_closed)
        self.addCleanup(
            lambda: self.qt_app.lastWindowClosed.disconnect(on_last_window_closed)
        )

        # Ensure quitOnLastWindowClosed stays enabled in this test so we actually
        # exercise Qt's window-close termination path.
        self.assertTrue(self.qt_app.quitOnLastWindowClosed())

        # Every dismissal path must hide/close only SettingsDialog without
        # triggering lastWindowClosed, and reopening must reuse the same instance.
        close_actions = (
            lambda d: d.close_button.click(),
            lambda d: d.close(),
            lambda d: d.reject(),
            lambda d: d.keyPressEvent(
                QKeyEvent(
                    QEvent.Type.KeyPress,
                    Qt.Key.Key_Escape,
                    Qt.KeyboardModifier.NoModifier,
                )
            ),
        )
        first_dialog: SettingsDialog | None = None
        for action in close_actions:
            dialog = app.open_settings_dialog()
            self.qt_app.processEvents()
            if first_dialog is None:
                first_dialog = dialog
            self.assertIs(dialog, first_dialog)
            self.assertFalse(dialog.testAttribute(Qt.WidgetAttribute.WA_QuitOnClose))
            self.assertTrue(dialog.isVisible())

            action(dialog)
            self.qt_app.processEvents()
            self.assertFalse(dialog.isVisible())
            self.assertEqual(last_window_closed_events, [])
            self.assertTrue(toolbar.isVisible())
            self.assertTrue(overlay.isVisible())


class TestThemeAndToolbarSizeIntegration(OsprTestCase):
    """GUI & integration tests for ADR 7 theming and ADR 8 toolbar resizing."""

    def _create_app(
        self,
        *,
        initial_settings: AppSettings | None = None,
    ) -> tuple[OsprApplication, Path]:
        hotkey_listener = GlobalHotkeyListener(listener_factory=_FakeDaemonListener)
        settings_manager, config_dir = self._create_isolated_settings_manager()
        if initial_settings is not None:
            settings_manager.update(
                theme=initial_settings.theme,
                toolbar_size=initial_settings.toolbar_size,
            )
        app = OsprApplication(
            hotkey_listener=hotkey_listener,
            settings_manager=settings_manager,
            enable_file_logging=False,
            install_diagnostic_hooks=False,
        )
        self.addCleanup(app.logging_controller.shutdown)
        self.addCleanup(app._close_settings_dialog)
        self.addCleanup(app.floating_toolbar_window.close)
        self.addCleanup(app.screen_drawing_overlay_window.close)
        return app, config_dir

    @staticmethod
    def _first_opaque_pixel_rgb(image: QImage) -> tuple[int, int, int]:
        for y in range(image.height()):
            for x in range(image.width()):
                color = image.pixelColor(x, y)
                if color.alpha() == 255:
                    return (color.red(), color.green(), color.blue())
        for y in range(image.height()):
            for x in range(image.width()):
                color = image.pixelColor(x, y)
                if color.alpha() >= 200:
                    return (color.red(), color.green(), color.blue())
        raise AssertionError("Expected at least one opaque pixel in rendered SVG.")

    def test_startup_applies_persisted_theme_and_size_without_global_stylesheet(
        self,
    ) -> None:
        app, _ = self._create_app(
            initial_settings=AppSettings(
                theme=ThemeMode.LIGHT,
                toolbar_size=ToolbarSize.LARGE,
            )
        )
        toolbar = app.floating_toolbar_window
        overlay = app.screen_drawing_overlay_window

        self.assertEqual(self.qt_app.styleSheet(), "")
        self.assertEqual(toolbar.current_palette, LIGHT_PALETTE)
        self.assertEqual(toolbar.requested_toolbar_size, ToolbarSize.LARGE)
        self.assertEqual(
            overlay.ruler_tool.hud_bg_color.getRgb(),
            parse_css_color_rgba(LIGHT_PALETTE.hud_bg),
        )
        self.assertEqual(
            overlay.crosshair_tool.hud_bg_color.getRgb(),
            parse_css_color_rgba(LIGHT_PALETTE.hud_bg),
        )

    def test_live_theme_toggle_updates_icons_popups_huds_about_and_isolates_canvas(
        self,
    ) -> None:
        app, _ = self._create_app()
        toolbar = app.floating_toolbar_window
        overlay = app.screen_drawing_overlay_window
        dialog = app.open_settings_dialog()
        self.qt_app.processEvents()

        # Seed canvas stroke and snapshot invariant pens/geometry/history
        overlay.history.add_stroke(
            StraightLineStroke(start_point=QPoint(10, 20), end_point=QPoint(110, 20))
        )
        pen_freehand_before = overlay._pen_freehand.color().getRgb()
        pen_straight_before = overlay._pen_straight.color().getRgb()
        pen_ruler_before = overlay._pen_ruler.color().getRgb()
        pen_crosshair_before = overlay._pen_crosshair.color().getRgb()
        ruler_pen_before = overlay.ruler_tool._pen_ruler.color().getRgb()
        ruler_guide_before = overlay.ruler_tool._pen_guide.color().getRgb()
        crosshair_guide_before = (
            overlay.crosshair_tool._pen_passive_guide.color().getRgb()
        )
        eraser_pen_before = overlay.eraser_tool._pen_cursor_ring.color().getRgb()
        overlay_geo_before = overlay.geometry()
        ruler_dpr_before = overlay.ruler_tool.device_pixel_ratio
        eraser_radius_before = overlay.eraser_tool.radius
        section_radius_before = overlay.section_eraser_radius
        dark_logo_rgb = self._first_opaque_pixel_rgb(
            dialog.about_tab.logo_label.pixmap().toImage()
        )
        dark_btn_rgb = self._first_opaque_pixel_rgb(
            toolbar.settings_button.icon()
            .pixmap(QSize(28, 28), QIcon.Mode.Normal, QIcon.State.Off)
            .toImage()
        )
        dark_handle_rgb = self._first_opaque_pixel_rgb(
            toolbar.drag_handle.pixmap().toImage()
        )
        dark_eye_open_rgb = self._first_opaque_pixel_rgb(
            toolbar.hide_all_button.icon()
            .pixmap(QSize(28, 28), QIcon.Mode.Normal, QIcon.State.Off)
            .toImage()
        )
        dark_popup_qss = toolbar.crosshair_context_popup._container.styleSheet()
        dark_section_popup_qss = (
            toolbar.section_eraser_context_popup._container.styleSheet()
        )

        # Toggle to LIGHT mode live
        dialog.theme_buttons[ThemeMode.LIGHT].click()
        self.qt_app.processEvents()

        self.assertEqual(app.settings_manager.settings.theme, ThemeMode.LIGHT)
        self.assertEqual(self.qt_app.styleSheet(), "")
        self.assertEqual(toolbar.current_palette, LIGHT_PALETTE)
        self.assertEqual(dialog.current_palette, LIGHT_PALETTE)

        # Toolbar SVG icons preserve their original blue artwork (#1E3A5F) in both
        # themes — only backgrounds/borders/chrome switch between Dark and Light.
        light_btn_rgb = self._first_opaque_pixel_rgb(
            toolbar.settings_button.icon()
            .pixmap(QSize(28, 28), QIcon.Mode.Normal, QIcon.State.Off)
            .toImage()
        )
        light_handle_rgb = self._first_opaque_pixel_rgb(
            toolbar.drag_handle.pixmap().toImage()
        )
        light_eye_open_rgb = self._first_opaque_pixel_rgb(
            toolbar.hide_all_button.icon()
            .pixmap(QSize(28, 28), QIcon.Mode.Normal, QIcon.State.Off)
            .toImage()
        )
        self.assertEqual(dark_btn_rgb, (30, 58, 95))
        self.assertEqual(light_btn_rgb, (30, 58, 95))
        self.assertEqual(dark_handle_rgb, (30, 58, 95))
        self.assertEqual(light_handle_rgb, (30, 58, 95))
        self.assertEqual(dark_eye_open_rgb, (30, 58, 95))
        self.assertEqual(light_eye_open_rgb, (30, 58, 95))
        self.assertIn(LIGHT_PALETTE.button_bg, toolbar.settings_button.styleSheet())
        self.assertIn(LIGHT_PALETTE.handle_bg, toolbar.drag_handle.styleSheet())

        # Hide All eye-closed icon also preserves original #1E3A5F blue artwork
        toolbar.set_visibility_state(MarkingVisibilityState(hide_all=True))
        eye_closed_checked_rgb = self._first_opaque_pixel_rgb(
            toolbar.hide_all_button.icon()
            .pixmap(QSize(28, 28), QIcon.Mode.Normal, QIcon.State.On)
            .toImage()
        )
        self.assertEqual(eye_closed_checked_rgb, (30, 58, 95))

        # All 4 flyout popups received Light theme QSS
        self.assertNotEqual(
            dark_popup_qss,
            toolbar.crosshair_context_popup._container.styleSheet(),
        )
        self.assertNotEqual(
            dark_section_popup_qss,
            toolbar.section_eraser_context_popup._container.styleSheet(),
        )
        self.assertIn(
            LIGHT_PALETTE.popup_bg,
            toolbar.draw_context_popup._container.styleSheet(),
        )
        self.assertIn(
            LIGHT_PALETTE.popup_bg,
            toolbar.ruler_context_popup._container.styleSheet(),
        )

        # Separators updated
        for sep in toolbar.separators:
            self.assertIn(LIGHT_PALETTE.separator_color, sep.styleSheet())

        # RulerTool & FullscreenCrosshairTool HUD colors updated + renderable
        self.assertEqual(
            overlay.ruler_tool.hud_bg_color.getRgb(),
            parse_css_color_rgba(LIGHT_PALETTE.hud_bg),
        )
        self.assertEqual(
            overlay.ruler_tool.hud_text_color.getRgb(),
            parse_css_color_rgba(LIGHT_PALETTE.hud_text),
        )
        self.assertEqual(
            overlay.crosshair_tool.hud_bg_color.getRgb(),
            parse_css_color_rgba(LIGHT_PALETTE.hud_bg),
        )
        self.assertEqual(
            overlay.crosshair_tool.hud_text_color.getRgb(),
            parse_css_color_rgba(LIGHT_PALETTE.hud_text),
        )

        # AboutTab logo re-tinted and rich-text link color switched to WCAG Light link
        light_logo_rgb = self._first_opaque_pixel_rgb(
            dialog.about_tab.logo_label.pixmap().toImage()
        )
        self.assertNotEqual(dark_logo_rgb, light_logo_rgb)
        self.assertEqual(
            light_logo_rgb, parse_css_color_rgba(LIGHT_PALETTE.logo_tint)[:3]
        )
        self.assertIn(
            LIGHT_PALETTE.dialog_link, dialog.about_tab.home_page_label.text()
        )
        self.assertIn(
            LIGHT_PALETTE.dialog_link, dialog.about_tab.source_link_label.text()
        )

        # Strictly untouched canvas pens, overlay geometry, DPR, radii, and history
        self.assertEqual(overlay._pen_freehand.color().getRgb(), pen_freehand_before)
        self.assertEqual(overlay._pen_straight.color().getRgb(), pen_straight_before)
        self.assertEqual(overlay._pen_ruler.color().getRgb(), pen_ruler_before)
        self.assertEqual(overlay._pen_crosshair.color().getRgb(), pen_crosshair_before)
        self.assertEqual(
            overlay.ruler_tool._pen_ruler.color().getRgb(), ruler_pen_before
        )
        self.assertEqual(
            overlay.ruler_tool._pen_guide.color().getRgb(), ruler_guide_before
        )
        self.assertEqual(
            overlay.crosshair_tool._pen_passive_guide.color().getRgb(),
            crosshair_guide_before,
        )
        self.assertEqual(
            overlay.eraser_tool._pen_cursor_ring.color().getRgb(), eraser_pen_before
        )
        self.assertEqual(overlay.geometry(), overlay_geo_before)
        self.assertEqual(overlay.ruler_tool.device_pixel_ratio, ruler_dpr_before)
        self.assertEqual(overlay.eraser_tool.radius, eraser_radius_before)
        self.assertEqual(overlay.section_eraser_radius, section_radius_before)
        self.assertEqual(len(overlay.history.strokes), 1)
        self.assertTrue(overlay.history.can_undo)

    def test_theme_and_size_compose_without_clobbering_and_dismiss_popup_on_resize(
        self,
    ) -> None:
        app, _ = self._create_app()
        toolbar = app.floating_toolbar_window
        toolbar.show()
        self.qt_app.processEvents()

        # Resize using apply_size across all presets (including shrinking back down)
        for target_size in (
            ToolbarSize.SMALL,
            ToolbarSize.EXTRA_LARGE,
            ToolbarSize.MEDIUM,
        ):
            toolbar.apply_size(target_size)
            self.qt_app.processEvents()
            metrics = get_toolbar_metrics(toolbar.effective_toolbar_size)
            self.assertEqual(
                toolbar.draw_button.size(),
                QSize(metrics.button_size, metrics.button_size),
            )
            self.assertEqual(
                toolbar.draw_button.iconSize(),
                QSize(metrics.button_icon_size, metrics.button_icon_size),
            )
            self.assertEqual(
                toolbar.drag_handle.size(),
                QSize(metrics.button_size, metrics.handle_height),
            )
            self.assertEqual(toolbar.size(), toolbar.sizeHint())

        # Resize to SMALL, then toggle theme -> size metrics stay SMALL
        toolbar.apply_size(ToolbarSize.SMALL)
        toolbar.apply_theme(LIGHT_PALETTE)
        self.qt_app.processEvents()
        small_metrics = get_toolbar_metrics(ToolbarSize.SMALL)
        self.assertEqual(toolbar.draw_button.size(), QSize(34, 34))
        self.assertIn(
            f"border-radius: {small_metrics.button_border_radius}px;",
            toolbar.draw_button.styleSheet(),
        )
        self.assertIn(LIGHT_PALETTE.button_bg, toolbar.draw_button.styleSheet())

        # Resize to MEDIUM after Light theme -> Light colors stay intact
        toolbar.apply_size(ToolbarSize.MEDIUM)
        self.qt_app.processEvents()
        self.assertEqual(toolbar.draw_button.size(), QSize(46, 46))
        self.assertIn(LIGHT_PALETTE.button_bg, toolbar.draw_button.styleSheet())

        # Theme-only toggle keeps open flyout popup open; size change dismisses it
        popup = toolbar.crosshair_context_popup
        popup.show_anchored_to(toolbar.crosshair_button, toolbar)
        self.qt_app.processEvents()
        self.assertTrue(popup.isVisible())
        toolbar.apply_theme(DARK_PALETTE)
        self.qt_app.processEvents()
        self.assertTrue(popup.isVisible())
        toolbar.apply_size(ToolbarSize.SMALL)
        self.qt_app.processEvents()
        self.assertFalse(popup.isVisible())

    def test_constrained_height_step_down_hint_reset_and_edge_drag_clamping(
        self,
    ) -> None:
        app, _ = self._create_app()
        toolbar = app.floating_toolbar_window
        dialog = app.open_settings_dialog()
        toolbar.show()
        self.qt_app.processEvents()

        # Simulate a constrained 720p logical-height display (availableGeometry = 720 px)
        # where Medium (674 px) fits (<= 704 px) while Large/Extra Large step down.
        short_bounds = QRect(0, 0, 1280, 720)
        with patch.object(
            toolbar, "_available_bounds_for_screen", return_value=short_bounds
        ):
            dialog.toolbar_size_buttons[ToolbarSize.EXTRA_LARGE].click()
            self.qt_app.processEvents()

            # Requested preference persists as EXTRA_LARGE while effective steps down
            self.assertEqual(
                app.settings_manager.settings.toolbar_size, ToolbarSize.EXTRA_LARGE
            )
            self.assertEqual(toolbar.requested_toolbar_size, ToolbarSize.EXTRA_LARGE)
            self.assertEqual(toolbar.effective_toolbar_size, ToolbarSize.MEDIUM)
            self.assertTrue(dialog.size_clamp_note_label.isVisible())
            self.assertIn("Medium", dialog.size_clamp_note_label.text())

            # Dragging past the screen edge clamps cleanly back inside on mouse release
            toolbar.move(QPoint(1250, 500))
            toolbar.mousePressEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonPress,
                    QPointF(10, 10),
                    QPointF(1260, 510),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            toolbar.mouseReleaseEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonRelease,
                    QPointF(10, 10),
                    QPointF(1260, 510),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            self.assertLessEqual(
                toolbar.x() + toolbar.width(), short_bounds.right() + 1
            )
            self.assertLessEqual(
                toolbar.y() + toolbar.height(), short_bounds.bottom() + 1
            )

            # Reset to Defaults restores DARK + MEDIUM live and hides the clamp note
            dialog.theme_buttons[ThemeMode.LIGHT].click()
            self.qt_app.processEvents()
            dialog.reset_defaults_button.click()
            self.qt_app.processEvents()

            self.assertEqual(app.settings_manager.settings, AppSettings())
            self.assertEqual(toolbar.current_palette, get_theme_palette(ThemeMode.DARK))
            self.assertEqual(toolbar.requested_toolbar_size, ToolbarSize.MEDIUM)
            self.assertEqual(toolbar.effective_toolbar_size, ToolbarSize.MEDIUM)
            self.assertFalse(dialog.size_clamp_note_label.isVisible())
            self.assertEqual(dialog.theme_value_label.text(), "Dark")
            self.assertIn("Medium", dialog.toolbar_size_value_label.text())

        # Ensure every preset enum is accounted for
        self.assertEqual(len(TOOLBAR_SIZE_ORDER), 4)

    def test_ruler_tool_set_hud_colors_positional_and_keyword(self) -> None:
        tool = RulerTool()
        tool.set_hud_colors(
            QColor(248, 250, 252, 240),
            QColor(15, 23, 42, 255),
            QColor(109, 40, 217, 215),
        )
        self.assertEqual(tool.hud_bg_color, QColor(248, 250, 252, 240))
        self.assertEqual(tool.hud_text_color, QColor(15, 23, 42, 255))
        self.assertEqual(tool.hud_border_color, QColor(109, 40, 217, 215))

        tool.set_hud_colors(text=QColor(255, 255, 255, 255))
        self.assertEqual(tool.hud_text_color, QColor(255, 255, 255, 255))
        self.assertEqual(tool.hud_bg_color, QColor(248, 250, 252, 240))

    def test_custom_scale_slider_live_resize_theme_preservation_and_clamping(
        self,
    ) -> None:
        app, _ = self._create_app()
        toolbar = app.floating_toolbar_window
        dialog = app.open_settings_dialog()
        toolbar.show()
        self.qt_app.processEvents()

        # Slider starts synced to default Medium (100%)
        self.assertEqual(dialog.toolbar_size_slider.value(), 100)
        self.assertEqual(dialog.toolbar_scale_percent_label.text(), "100%")
        self.assertIn(ToolbarSize.CUSTOM, dialog.toolbar_size_buttons)

        # Clicking a preset updates the slider readout cleanly
        dialog.toolbar_size_buttons[ToolbarSize.LARGE].click()
        self.qt_app.processEvents()
        self.assertEqual(dialog.toolbar_size_slider.value(), 125)
        self.assertEqual(dialog.toolbar_scale_percent_label.text(), "125%")

        # Simulating a 1080p screen: dragging slider to 50% hits floor cleanly,
        # 200% clamps smoothly below 200% without mutating requested setting,
        # and 4K restores full 200% automatically.
        hd_bounds = QRect(0, 0, 1920, 1080)
        uhd_bounds = QRect(0, 0, 3840, 2160)
        with patch.object(
            toolbar, "_available_bounds_for_screen", return_value=hd_bounds
        ):
            dialog.toolbar_size_slider.setValue(50)
            self.qt_app.processEvents()
            self.assertEqual(
                app.settings_manager.settings.toolbar_size, ToolbarSize.CUSTOM
            )
            self.assertEqual(
                app.settings_manager.settings.custom_toolbar_scale_percent, 50
            )
            self.assertEqual(toolbar.effective_scale_percent, 50)
            self.assertEqual(toolbar.draw_button.size(), QSize(24, 24))
            self.assertEqual(dialog.toolbar_size_value_label.text(), "Custom (50%)")
            self.assertFalse(dialog.size_clamp_note_label.isVisible())

            dialog.toolbar_size_slider.setValue(240)
            self.qt_app.processEvents()
            self.assertEqual(
                app.settings_manager.settings.custom_toolbar_scale_percent, 240
            )
            self.assertEqual(toolbar.requested_scale_percent, 240)
            self.assertGreater(toolbar.effective_scale_percent, 150)
            self.assertLess(toolbar.effective_scale_percent, 240)
            self.assertTrue(dialog.size_clamp_note_label.isVisible())
            self.assertIn("240%", dialog.size_clamp_note_label.text())
            self.assertIn(
                f"{toolbar.effective_scale_percent}%",
                dialog.size_clamp_note_label.text(),
            )

            # Toggling Light theme while on Custom scale preserves custom scale & blue icon
            clamped_pct = toolbar.effective_scale_percent
            dialog.theme_buttons[ThemeMode.LIGHT].click()
            self.qt_app.processEvents()
            self.assertEqual(toolbar.effective_scale_percent, clamped_pct)
            self.assertEqual(toolbar.current_palette, LIGHT_PALETTE)
            self.assertEqual(
                self._first_opaque_pixel_rgb(
                    toolbar.settings_button.icon()
                    .pixmap(
                        toolbar.settings_button.iconSize(),
                        QIcon.Mode.Normal,
                        QIcon.State.Off,
                    )
                    .toImage()
                ),
                (30, 58, 95),
            )

        # On a 4K display, full 240% restores automatically with clamp note hidden
        with patch.object(
            toolbar, "_available_bounds_for_screen", return_value=uhd_bounds
        ):
            toolbar._reclamp_to_screen()
            self.qt_app.processEvents()
            self.assertEqual(toolbar.effective_scale_percent, 240)
            self.assertGreater(toolbar.draw_button.width(), 100)
            self.assertFalse(dialog.size_clamp_note_label.isVisible())

        # Reset to Defaults restores DARK, MEDIUM, and 100%
        dialog.reset_defaults_button.click()
        self.qt_app.processEvents()
        self.assertEqual(app.settings_manager.settings, AppSettings())
        self.assertEqual(dialog.toolbar_size_slider.value(), 100)
        self.assertEqual(toolbar.effective_scale_percent, 100)


class TestConfigurableKeybindsIntegration(OsprTestCase):
    """GUI & integration tests for ADR 17 user-configurable global hotkeys."""

    def _create_app(
        self,
        *,
        settings_manager: SettingsManager | None = None,
    ) -> tuple[OsprApplication, list[_FakeDaemonListener], Path]:
        fake_listeners: list[_FakeDaemonListener] = []

        def factory(**kw: Any) -> _FakeDaemonListener:
            listener = _FakeDaemonListener(**kw)
            fake_listeners.append(listener)
            return listener

        hotkey_listener = GlobalHotkeyListener(listener_factory=factory)
        if settings_manager is None:
            settings_manager, config_dir = self._create_isolated_settings_manager()
        else:
            assert settings_manager.config_dir is not None
            config_dir = settings_manager.config_dir
        app = OsprApplication(
            hotkey_listener=hotkey_listener,
            settings_manager=settings_manager,
            enable_file_logging=False,
            install_diagnostic_hooks=False,
        )
        self.addCleanup(app.logging_controller.shutdown)
        self.addCleanup(app._close_presets_panel)
        self.addCleanup(app._close_settings_dialog)
        self.addCleanup(app.floating_toolbar_window.close)
        self.addCleanup(app.screen_drawing_overlay_window.close)
        return app, fake_listeners, config_dir

    def test_recorder_suspends_listener_handles_escape_conflicts_and_live_sync(
        self,
    ) -> None:
        app, fake_listeners, config_dir = self._create_app()
        overlay = app.screen_drawing_overlay_window
        toolbar = app.floating_toolbar_window
        app.global_hotkey_listener.start()
        self.addCleanup(app.global_hotkey_listener.stop)
        thread = fake_listeners[0]

        dialog = app.open_settings_dialog()
        dialog.tab_widget.setCurrentWidget(dialog.keybinds_tab)
        self.qt_app.processEvents()
        tab = dialog.keybinds_tab

        # Clicking recorder suspends GlobalHotkeyListener so F1 does not activate Draw
        draw_rec = tab.recorder_buttons["toggle_drawing"]
        draw_rec.click()
        self.assertTrue(app.global_hotkey_listener.is_suspended)

        # Switching straight from Draw recorder to Ruler recorder stays suspended
        ruler_rec = tab.recorder_buttons["toggle_ruler"]
        ruler_rec.click()
        self.assertTrue(app.global_hotkey_listener.is_suspended)
        self.assertFalse(draw_rec.isChecked())
        self.assertTrue(ruler_rec.isChecked())

        # Pressing Escape cancels capture without closing SettingsDialog and resumes
        ruler_rec.keyPressEvent(
            QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_Escape,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        self.qt_app.processEvents()
        self.assertFalse(app.global_hotkey_listener.is_suspended)
        self.assertTrue(dialog.isVisible())
        self.assertEqual(ruler_rec.text(), "F2")

        # Attempting to bind F1 (already assigned to Draw) shows conflict & never steals
        ruler_rec.click()
        ruler_rec.keyPressEvent(
            QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_F1,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        self.qt_app.processEvents()
        self.assertFalse(app.global_hotkey_listener.is_suspended)
        self.assertEqual(overlay.mode, OverlayMode.STANDBY)
        self.assertTrue(dialog.isVisible())
        self.assertTrue(tab.validation_message_label.isVisible())
        self.assertIn("Toggle Draw Mode", tab.validation_message_label.text())
        self.assertEqual(ruler_rec.text(), "F2")
        self.assertEqual(draw_rec.text(), "F1")

        # Disallowed bare printable / Ctrl+Z / Tab show inline errors cleanly
        for key_code, mods in (
            (Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier),
            (Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier),
            (Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier),
        ):
            draw_rec.click()
            self.assertTrue(app.global_hotkey_listener.is_suspended)
            draw_rec.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key_code, mods))
            self.qt_app.processEvents()
            self.assertFalse(app.global_hotkey_listener.is_suspended)
            self.assertTrue(tab.validation_message_label.isVisible())
            self.assertEqual(draw_rec.text(), "F1")

        # Valid rebind: Draw -> F9, Hide Pen -> F10, Hide All -> F11
        for action, qt_key in (
            ("toggle_drawing", Qt.Key.Key_F9),
            ("toggle_hide_pen", Qt.Key.Key_F10),
            ("toggle_hide_all", Qt.Key.Key_F11),
        ):
            rec = tab.recorder_buttons[action]
            rec.click()
            self.assertTrue(app.global_hotkey_listener.is_suspended)
            rec.keyPressEvent(
                QKeyEvent(
                    QEvent.Type.KeyPress,
                    qt_key,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            self.qt_app.processEvents()
            self.assertFalse(app.global_hotkey_listener.is_suspended)

        # Tooltips and ToolContextPopup labels synchronized live
        self.assertIn("F9", toolbar.draw_button.toolTip())
        self.assertIn("F11", toolbar.hide_all_button.toolTip())
        self.assertEqual(
            toolbar.draw_context_popup.hide_checkbox.text(), "Hide Pen (F10)"
        )
        self.assertEqual(
            toolbar.crosshair_context_popup.all_hidden_note_label.text(),
            "All markings hidden (F11)",
        )

        # Old F1 ignored; new F9 triggers Draw from daemon thread
        thread.simulate_key_from_thread(keyboard.Key.f1)
        self.qt_app.processEvents()
        self.assertIsNone(toolbar.active_tool)
        thread.simulate_key_from_thread(keyboard.Key.f9)
        self.qt_app.processEvents()
        self.assertEqual(toolbar.active_tool, ToolType.DRAW)
        thread.simulate_key_from_thread(keyboard.Key.f9)
        self.qt_app.processEvents()
        self.assertIsNone(toolbar.active_tool)

        # Chord binding Ctrl+Alt+D triggers Draw live (on macOS, Qt maps physical
        # Control to MetaModifier while Command maps to ControlModifier)
        ctrl_mod = (
            Qt.KeyboardModifier.MetaModifier
            if sys.platform == "darwin"
            else Qt.KeyboardModifier.ControlModifier
        )
        draw_rec.click()
        draw_rec.keyPressEvent(
            QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_D,
                ctrl_mod | Qt.KeyboardModifier.AltModifier,
            )
        )
        self.qt_app.processEvents()
        self.assertEqual(
            app.global_hotkey_listener.bindings.toggle_drawing,
            HotkeyChord(modifiers=MOD_CTRL | MOD_ALT, key="d"),
        )
        thread.simulate_key_from_thread(keyboard.Key.ctrl_l)
        thread.simulate_key_from_thread(keyboard.Key.alt_l)
        thread.simulate_key_from_thread(keyboard.KeyCode.from_char("\x04"))
        thread.simulate_key_release_from_thread(keyboard.Key.ctrl_l)
        thread.simulate_key_release_from_thread(keyboard.Key.alt_l)
        self.qt_app.processEvents()
        self.assertEqual(toolbar.active_tool, ToolType.DRAW)
        toolbar.select_tool(None)

        # Closing SettingsDialog while recording resumes GlobalHotkeyListener
        dialog = app.open_settings_dialog()
        dialog.tab_widget.setCurrentWidget(dialog.keybinds_tab)
        dialog.keybinds_tab.recorder_buttons["clear_all"].click()
        self.assertTrue(app.global_hotkey_listener.is_suspended)
        dialog.close()
        self.qt_app.processEvents()
        self.assertFalse(app.global_hotkey_listener.is_suspended)

        # Restart persistence: fresh app loads saved custom bindings from settings.json
        restarted_store = SettingsStore(config_path=config_dir / "settings.json")
        restarted_mgr = SettingsManager(store=restarted_store)
        restarted_app, _, _ = self._create_app(settings_manager=restarted_mgr)
        self.assertEqual(
            restarted_app.global_hotkey_listener.bindings.toggle_hide_pen,
            keyboard.Key.f10,
        )
        self.assertIn(
            "Ctrl+Alt+D", restarted_app.floating_toolbar_window.draw_button.toolTip()
        )

        # Reset Keybinds to Defaults preserves saved preset slot and UndoRedoHistory
        presets_dir = config_dir / "presets"
        presets_dir.mkdir(parents=True, exist_ok=True)
        sentinel_slot = presets_dir / "slot_01.ospr.json"
        sentinel_slot.write_text("{}", encoding="utf-8")
        app.history.add_stroke(StraightLineStroke(QPoint(0, 0), QPoint(50, 50)))

        dialog = app.open_settings_dialog()
        dialog.tab_widget.setCurrentWidget(dialog.keybinds_tab)
        dialog.keybinds_tab.reset_action_buttons["toggle_hide_pen"].click()
        self.qt_app.processEvents()
        self.assertEqual(
            app.global_hotkey_listener.bindings.toggle_hide_pen, keyboard.Key.f6
        )

        dialog.keybinds_tab.reset_keybinds_button.click()
        self.qt_app.processEvents()
        self.assertEqual(app.settings_manager.settings.keybinds, KeybindSettings())
        self.assertEqual(app.global_hotkey_listener.bindings, HotkeyBindings())
        self.assertIn("F1", toolbar.draw_button.toolTip())
        self.assertEqual(
            toolbar.draw_context_popup.hide_checkbox.text(), "Hide Pen (F6)"
        )
        self.assertTrue(sentinel_slot.is_file())
        self.assertEqual(len(app.history.strokes), 1)
        self.assertTrue(app.history.can_undo)


class TestPresetsAndSlotsIntegration(OsprTestCase):
    """GUI & integration tests for ADR 1 presets panel, slots, thumbnails, and I/O."""

    def _create_app(self) -> tuple[OsprApplication, Path, list[OverlayMode]]:
        hotkey_listener = GlobalHotkeyListener(listener_factory=_FakeDaemonListener)
        settings_manager, config_dir = self._create_isolated_settings_manager()
        presets_manager = PresetManager(
            store=PresetStore(presets_dir=config_dir / "presets")
        )
        app = OsprApplication(
            hotkey_listener=hotkey_listener,
            settings_manager=settings_manager,
            presets_manager=presets_manager,
            enable_file_logging=False,
            install_diagnostic_hooks=False,
        )
        self.addCleanup(app.logging_controller.shutdown)
        recorded_modes: list[OverlayMode] = []
        app.screen_drawing_overlay_window.mode_changed.connect(recorded_modes.append)
        self.addCleanup(app._close_presets_panel)
        self.addCleanup(app._close_settings_dialog)
        self.addCleanup(app.floating_toolbar_window.close)
        self.addCleanup(app.screen_drawing_overlay_window.close)
        return app, config_dir, recorded_modes

    def test_presets_panel_lifecycle_slots_undo_local_keys_and_theme(self) -> None:
        app, config_dir, _ = self._create_app()
        overlay = app.screen_drawing_overlay_window
        toolbar = app.floating_toolbar_window
        overlay.resize(1280, 720)

        # Presets folder must not exist before any explicit save
        presets_dir = config_dir / "presets"
        self.assertFalse(presets_dir.exists())
        self.assertIsNone(app.presets_panel)

        # Global HotkeyBindings stays strictly at 8 fields (ADR 1 contract)
        self.assertEqual(
            len(dataclasses.fields(app.global_hotkey_listener.bindings)), 8
        )

        # Activate Draw mode, then click Presets -> returns to STANDBY and opens panel
        toolbar.select_tool(ToolType.DRAW)
        self.assertEqual(overlay.mode, OverlayMode.INTERACTIVE)
        toolbar.presets_button.click()
        self.qt_app.processEvents()

        panel: PresetsPanelWindow | None = app.presets_panel
        self.assertIsNotNone(panel)
        assert panel is not None
        self.assertTrue(panel.isVisible())
        self.assertFalse(panel.isModal())
        self.assertFalse(panel.testAttribute(Qt.WidgetAttribute.WA_QuitOnClose))
        self.assertEqual(overlay.mode, OverlayMode.STANDBY)
        self.assertFalse(presets_dir.exists())
        self.assertEqual(len(panel.slot_cards), 10)

        # Seed canvas with mixed strokes and customized tool config
        s_free = FreehandStroke(
            points=(QPoint(20, 20), QPoint(120, 80), QPoint(240, 40)),
            line_width=6,
        )
        s_line = StraightLineStroke(QPoint(50, 150), QPoint(350, 150), line_width=5)
        s_cross = FullscreenCrosshairStroke(
            center_point=QPoint(640, 360),
            line_width=4,
            screen_bounds=QRect(0, 0, 1280, 720),
        )
        app.history.add_stroke(s_free)
        app.history.add_stroke(s_line)
        app.history.add_stroke(s_cross)
        overlay.eraser_tool.set_radius(30.0)
        overlay.set_crosshair_opacity(55)
        overlay.set_section_eraser_radius(22.0)
        overlay.set_pen_line_width(9)
        overlay.set_ruler_line_width(7)

        empty_thumb = panel.slot_cards[1].thumbnail_label.pixmap().toImage()

        # Save to empty Slot 1 (no confirmation needed)
        panel.slot_cards[1].save_button.click()
        self.qt_app.processEvents()
        self.assertTrue((presets_dir / "slot_01.ospr.json").is_file())
        self.assertTrue(panel.slot_cards[1].load_button.isEnabled())
        self.assertIn("3 strokes", panel.slot_cards[1].count_label.text())
        occupied_thumb = panel.slot_cards[1].thumbnail_label.pixmap().toImage()
        self.assertNotEqual(empty_thumb, occupied_thumb)

        # Saving to occupied Slot 1 triggers inline overwrite confirmation
        panel.slot_cards[1].save_button.click()
        self.qt_app.processEvents()
        self.assertTrue(panel.slot_cards[1].is_confirming_overwrite)
        panel.slot_cards[1].confirm_no_button.click()
        self.assertFalse(panel.slot_cards[1].is_confirming_overwrite)
        self.assertIn("3 strokes", panel.slot_cards[1].count_label.text())

        # Rename Slot 1 inline
        panel.slot_cards[1].rename_button.click()
        self.assertTrue(panel.slot_cards[1].is_renaming)
        panel.slot_cards[1].rename_input.setText("HUD Layout")
        panel.slot_cards[1].rename_ok_button.click()
        self.qt_app.processEvents()
        self.assertEqual(app.presets_manager.get_slot(1).name, "HUD Layout")  # type: ignore[union-attr]

        # Clear canvas & save a different preset to Slot 10
        replacement = StraightLineStroke(QPoint(10, 10), QPoint(100, 10))
        app.history.clear_all()
        app.history.add_stroke(replacement)
        overlay.set_crosshair_opacity(90)
        panel.slot_cards[10].save_button.click()
        self.qt_app.processEvents()
        self.assertIn("1 stroke", panel.slot_cards[10].count_label.text())

        # Local focus-only key '1' hot-loads Slot 1 undoably & applies tool_config
        panel.keyPressEvent(
            QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_1,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        self.qt_app.processEvents()
        self.assertEqual(len(app.history.strokes), 3)
        self.assertEqual(overlay.eraser_tool.radius, 30.0)
        self.assertEqual(overlay.crosshair_opacity, 55)
        self.assertEqual(overlay.section_eraser_radius, 22.0)
        self.assertEqual(overlay.pen_line_width, 9)
        self.assertEqual(overlay.ruler_line_width, 7)

        # Toolbar Undo restores exact prior stroke; Redo reapplies Slot 1 strokes
        toolbar.undo_button.click()
        self.qt_app.processEvents()
        self.assertEqual(app.history.strokes, (replacement,))
        toolbar.redo_button.click()
        self.qt_app.processEvents()
        self.assertEqual(len(app.history.strokes), 3)

        # Local focus-only key '0' hot-loads Slot 10
        panel.keyPressEvent(
            QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_0,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        self.qt_app.processEvents()
        self.assertEqual(len(app.history.strokes), 1)

        # Typing '1' inside focused rename QLineEdit must NOT hot-load Slot 1
        panel.slot_cards[10].rename_button.click()
        panel.slot_cards[10].rename_input.setFocus()
        panel.keyPressEvent(
            QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_1,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        self.qt_app.processEvents()
        self.assertEqual(len(app.history.strokes), 1)
        panel.slot_cards[10].cancel_inline_states()

        # Live theme switch updates PresetsPanelWindow & keeps presets_button blue SVG
        app.settings_manager.update(theme=ThemeMode.LIGHT)
        self.qt_app.processEvents()
        self.assertEqual(panel.current_palette, LIGHT_PALETTE)
        self.assertEqual(
            TestThemeAndToolbarSizeIntegration._first_opaque_pixel_rgb(
                toolbar.presets_button.icon()
                .pixmap(QSize(28, 28), QIcon.Mode.Normal, QIcon.State.Off)
                .toImage()
            ),
            (30, 58, 95),
        )

        # Entering INTERACTIVE auto-hides PresetsPanelWindow
        toolbar.select_tool(ToolType.DRAW)
        self.qt_app.processEvents()
        self.assertFalse(panel.isVisible())

        # Clear Slot 10 disables Load/Export/Rename/Clear
        panel.slot_cards[10].clear_button.click()
        self.qt_app.processEvents()
        self.assertFalse(panel.slot_cards[10].load_button.isEnabled())
        self.assertFalse(panel.slot_cards[10].clear_button.isEnabled())

    def test_export_import_standby_guard_and_dimension_mismatch_warning(self) -> None:
        app, config_dir, _ = self._create_app()
        overlay = app.screen_drawing_overlay_window
        toolbar = app.floating_toolbar_window
        overlay.resize(1280, 720)

        config_dir.mkdir(parents=True, exist_ok=True)
        export_target = config_dir / "exported_scene"
        corrupt_path = config_dir / "corrupt.ospr.json"
        corrupt_path.write_text('{"bad": true}', encoding="utf-8")

        standby_seen: list[OverlayMode] = []

        def fake_save(_parent: QWidget, _name: str) -> str:
            standby_seen.append(overlay.mode)
            return str(export_target)

        chosen_import: list[str] = [str(config_dir / "exported_scene.ospr.json")]

        def fake_open(_parent: QWidget) -> str:
            standby_seen.append(overlay.mode)
            return chosen_import[0]

        panel = PresetsPanelWindow(
            preset_manager=app.presets_manager,
            get_canvas_snapshot=app._capture_canvas_snapshot,
            get_canvas_reference=overlay.get_canvas_reference,
            on_prepare_modal_dialog=app._prepare_for_modal_dialog,
            save_file_dialog=fake_save,
            open_file_dialog=fake_open,
            palette=toolbar.current_palette,
        )
        self.addCleanup(panel.close)
        app._presets_panel = panel
        panel.show()
        self.qt_app.processEvents()

        # Header no longer has panel-wide Export Current or Import File buttons
        self.assertFalse(hasattr(panel, "export_current_button"))
        self.assertFalse(hasattr(panel, "import_file_button"))

        # Save to Slot 1, then per-slot Export forces STANDBY even if Draw was active
        # and appends .ospr.json
        initial_stroke = StraightLineStroke(QPoint(5, 5), QPoint(95, 5))
        app.history.add_stroke(initial_stroke)
        panel.slot_cards[1].save_button.click()
        self.qt_app.processEvents()
        toolbar.select_tool(ToolType.DRAW)
        self.assertEqual(overlay.mode, OverlayMode.INTERACTIVE)
        panel.slot_cards[1].export_button.click()
        panel.show()
        self.qt_app.processEvents()
        self.assertEqual(standby_seen[-1], OverlayMode.STANDBY)
        saved_file = config_dir / "exported_scene.ospr.json"
        self.assertTrue(saved_file.is_file())

        # Per-slot Import into empty Slot 3 forces STANDBY, updates Slot 3's card and
        # thumbnail immediately, and does NOT auto-load onto the canvas
        diff_preset_path = config_dir / "different_res.ospr.json"
        diff_preset: Preset = build_preset_from_canvas(
            name="4K Guide",
            strokes=(StraightLineStroke(QPoint(10, 20), QPoint(300, 20)),),
            canvas_reference=CanvasReference(width=3840, height=2160),
            tool_config=ToolConfig(),
        )
        app.presets_manager.export_preset(diff_preset, diff_preset_path)
        chosen_import[0] = str(diff_preset_path)
        empty_slot3_thumb = panel.slot_cards[3].thumbnail_label.pixmap().toImage()

        toolbar.select_tool(ToolType.RULER)
        self.assertEqual(overlay.mode, OverlayMode.INTERACTIVE)
        self.assertFalse(panel.isVisible())  # auto-hidden on INTERACTIVE entry
        panel.slot_cards[3].import_button.click()
        panel.show()
        self.qt_app.processEvents()
        self.assertEqual(standby_seen[-1], OverlayMode.STANDBY)
        self.assertEqual(app.presets_manager.get_slot(3).name, "4K Guide")  # type: ignore[union-attr]
        self.assertIn("1 stroke", panel.slot_cards[3].count_label.text())
        self.assertTrue(panel.slot_cards[3].load_button.isEnabled())
        self.assertNotEqual(
            empty_slot3_thumb, panel.slot_cards[3].thumbnail_label.pixmap().toImage()
        )
        # Canvas strokes stay untouched (no auto-load) and mismatch banner stays hidden
        self.assertEqual(app.history.strokes, (initial_stroke,))
        self.assertFalse(panel.dimension_warning_label.isVisible())

        # Clicking Load on Slot 3 applies the 4K preset and shows mismatch warning
        panel.slot_cards[3].load_button.click()
        self.qt_app.processEvents()
        self.assertTrue(panel.dimension_warning_label.isVisible())
        self.assertIn("3840×2160", panel.dimension_warning_label.text())
        self.assertIn("1280×720", panel.dimension_warning_label.text())
        self.assertEqual(len(app.history.strokes), 1)
        self.assertNotEqual(app.history.strokes, (initial_stroke,))

        # Per-slot Import on occupied Slot 3 requires inline overwrite confirmation
        chosen_import[0] = str(saved_file)
        panel.slot_cards[3].import_button.click()
        self.qt_app.processEvents()
        self.assertTrue(panel.slot_cards[3].is_confirming_overwrite)
        panel.slot_cards[3].confirm_no_button.click()
        self.assertFalse(panel.slot_cards[3].is_confirming_overwrite)
        self.assertEqual(app.presets_manager.get_slot(3).name, "4K Guide")  # type: ignore[union-attr]

        panel.slot_cards[3].import_button.click()
        panel.slot_cards[3].confirm_yes_button.click()
        self.qt_app.processEvents()
        self.assertFalse(panel.slot_cards[3].is_confirming_overwrite)
        self.assertEqual(app.presets_manager.get_slot(3).name, "Slot 1")  # type: ignore[union-attr]

        # Importing corrupt JSON into empty Slot 4 fails gracefully without updating slot
        chosen_import[0] = str(corrupt_path)
        panel.slot_cards[4].import_button.click()
        self.qt_app.processEvents()
        self.assertIn("Import failed", panel.feedback_label.text())
        self.assertIsNone(app.presets_manager.get_slot(4))
        self.assertEqual(len(app.history.strokes), 1)

        # Preset labels force PlainText so imported HTML names never render rich text
        self.assertEqual(
            panel.slot_cards[1].name_label.textFormat(), Qt.TextFormat.PlainText
        )
        self.assertEqual(
            panel.dimension_warning_label.textFormat(), Qt.TextFormat.PlainText
        )
        self.assertEqual(panel.feedback_label.textFormat(), Qt.TextFormat.PlainText)


class TestVersionAndDiagnosticsIntegration(OsprTestCase):
    """GUI integration tests for ADRs 9 & 11 (version display & Diagnostics UI)."""

    def _create_app(
        self,
        *,
        debug_log: bool = False,
    ) -> tuple[OsprApplication, Path, Path]:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        root = Path(temp_dir.name)
        config_dir = root / "config" / "OSPR"
        log_dir = root / "logs" / "OSPR"
        settings_manager = SettingsManager(
            store=SettingsStore(config_path=config_dir / "settings.json")
        )
        hotkey_listener = GlobalHotkeyListener(listener_factory=_FakeDaemonListener)
        app = OsprApplication(
            hotkey_listener=hotkey_listener,
            settings_manager=settings_manager,
            log_dir=log_dir,
            enable_file_logging=True,
            debug_log=debug_log,
            install_diagnostic_hooks=False,
        )
        self.addCleanup(app.logging_controller.shutdown)
        self.addCleanup(app._close_settings_dialog)
        self.addCleanup(app.floating_toolbar_window.close)
        self.addCleanup(app.screen_drawing_overlay_window.close)
        return app, config_dir, log_dir

    def test_application_version_footer_about_header_and_deployment_metadata(
        self,
    ) -> None:
        app, _, log_dir = self._create_app()
        self.assertEqual(self.qt_app.applicationVersion(), __version__)

        dialog = app.open_settings_dialog()
        self.qt_app.processEvents()

        # Footer and About header display BuildInfo.short_label() and detailed summary
        expected_short = app.build_info.short_label()
        self.assertEqual(dialog.version_footer_label.text(), f"OSPR {expected_short}")
        about_tab = dialog.about_tab
        self.assertEqual(about_tab.version_pill_label.text(), expected_short)
        self.assertIn("Build:", about_tab.build_info_label.text())
        self.assertIn("Runtime:", about_tab.build_info_label.text())
        self.assertIn("Platform:", about_tab.build_info_label.text())

        # Copy Build Info copies exact BuildInfo.detailed_text() with Copied feedback
        clipboard = QApplication.clipboard()
        assert clipboard is not None
        about_tab.copy_build_info_button.click()
        self.assertEqual(clipboard.text(), app.build_info.detailed_text())
        self.assertEqual(about_tab.copy_build_info_button.text(), "Copied")

        # Deployment & Platform shows distribution mode and build channel
        deploy_text = about_tab.deployment_text_edit.toPlainText()
        self.assertIn(f"Distribution Mode: {app.build_info.distribution}", deploy_text)
        self.assertIn(f"Build Channel: {app.build_info.build_channel}", deploy_text)

        # Privacy & PIPA discloses local diagnostic log folder
        privacy_text = about_tab.privacy_text_edit.toPlainText()
        self.assertIn(str(log_dir), privacy_text)
        self.assertIn("4 MiB", privacy_text)
        self.assertIn("14 days", privacy_text)

    def test_diagnostics_subtab_toggle_copy_export_standby_clear_and_themes(
        self,
    ) -> None:
        app, config_dir, log_dir = self._create_app()
        overlay = app.screen_drawing_overlay_window
        toolbar = app.floating_toolbar_window

        # Clean default startup creates zero log files (delay=True at WARNING)
        self.assertFalse(log_dir.exists())
        self.assertFalse(app.logging_controller.verbose_enabled)
        self.assertFalse(app.logging_controller.is_faulthandler_active)

        dialog = app.open_settings_dialog()
        about_tab = dialog.about_tab
        self.qt_app.processEvents()

        # Verify Diagnostics is the 5th sub-tab inside About
        self.assertEqual(about_tab.sub_tabs.count(), 5)
        self.assertEqual(about_tab.sub_tabs.tabText(4), "Diagnostics")
        self.assertEqual(about_tab.log_path_edit.text(), str(log_dir))
        self.assertFalse(about_tab.diagnostics_logging_checkbox.isChecked())
        self.assertFalse(about_tab.diagnostics_cli_note_label.isVisible())
        self.assertTrue(about_tab.export_logs_button.isEnabled())

        # Copy Log Folder Path copies resolved log_dir cleanly
        clipboard = QApplication.clipboard()
        assert clipboard is not None
        about_tab.copy_log_path_button.click()
        self.assertEqual(clipboard.text(), str(log_dir))
        self.assertEqual(about_tab.copy_log_path_button.text(), "Copied")

        # Toggle Enable Diagnostic Logging (Verbose) on -> persists, enables DEBUG & crash.log
        app.history.add_stroke(
            StraightLineStroke(start_point=QPoint(5, 5), end_point=QPoint(50, 5))
        )
        about_tab.diagnostics_logging_checkbox.setChecked(True)
        self.qt_app.processEvents()
        self.assertTrue(app.settings_manager.settings.diagnostic_logging_enabled)
        self.assertTrue(app.logging_controller.verbose_enabled)
        self.assertTrue(app.logging_controller.is_faulthandler_active)
        self.assertTrue((log_dir / CRASH_LOG_FILENAME).is_file())
        self.assertTrue((log_dir / LOG_FILENAME).is_file())
        # Settings toggle never mutates UndoRedoHistory
        self.assertEqual(len(app.history.strokes), 1)
        self.assertTrue(app.history.can_undo)

        # Export Support Logs defensively returns overlay to STANDBY before QFileDialog
        bundle_dest = config_dir.parent / "exported-support.zip"
        observed_modes: list[OverlayMode] = []

        def fake_save_dialog(_parent: QWidget, _suggested: str) -> str:
            observed_modes.append(overlay.mode)
            return str(bundle_dest)

        about_tab._save_support_bundle_dialog = fake_save_dialog
        dialog.tab_widget.setCurrentWidget(about_tab)
        about_tab.sub_tabs.setCurrentIndex(4)
        toolbar.select_tool(ToolType.DRAW)
        self.assertEqual(overlay.mode, OverlayMode.INTERACTIVE)
        about_tab.export_logs_button.click()
        dialog.show()
        self.qt_app.processEvents()

        self.assertEqual(observed_modes, [OverlayMode.STANDBY])
        self.assertEqual(overlay.mode, OverlayMode.STANDBY)
        self.assertTrue(bundle_dest.is_file())
        self.assertTrue(about_tab.diagnostics_feedback_label.isVisible())
        self.assertIn(
            "exported-support.zip", about_tab.diagnostics_feedback_label.text()
        )
        with zipfile.ZipFile(bundle_dest, "r") as zf:
            names = set(zf.namelist())
            self.assertIn("system-info.txt", names)
            self.assertIn("README.txt", names)
            self.assertIn(LOG_FILENAME, names)

        # Clear Logs deletes log files, resets lazy handler, shows "Logs cleared"
        about_tab.clear_logs_button.click()
        self.qt_app.processEvents()
        self.assertEqual(about_tab.diagnostics_feedback_label.text(), "Logs cleared")
        self.assertEqual(list(log_dir.iterdir()), [])
        self.assertFalse(app.logging_controller.is_faulthandler_active)

        # Reset to Defaults disables verbose diagnostic logging cleanly
        dialog.reset_defaults_button.click()
        self.qt_app.processEvents()
        self.assertFalse(app.settings_manager.settings.diagnostic_logging_enabled)
        self.assertFalse(about_tab.diagnostics_logging_checkbox.isChecked())
        self.assertFalse(app.logging_controller.verbose_enabled)

        # Theme switching (Light / Dark) applies cleanly to About -> Diagnostics
        app.settings_manager.update(theme=ThemeMode.LIGHT)
        self.qt_app.processEvents()
        self.assertEqual(dialog.current_palette, LIGHT_PALETTE)
        app.settings_manager.update(theme=ThemeMode.DARK)
        self.qt_app.processEvents()
        self.assertEqual(dialog.current_palette, DARK_PALETTE)

    def test_debug_log_cli_override_does_not_mutate_settings_json(self) -> None:
        app, config_dir, _log_dir = self._create_app(debug_log=True)
        self.assertTrue(app.logging_controller.verbose_enabled)
        self.assertTrue(app.logging_controller.debug_log_override)
        self.assertFalse(app.settings_manager.settings.diagnostic_logging_enabled)
        self.assertFalse((config_dir / "settings.json").exists())

        dialog = app.open_settings_dialog()
        dialog.tab_widget.setCurrentWidget(dialog.about_tab)
        dialog.about_tab.sub_tabs.setCurrentIndex(4)
        self.qt_app.processEvents()
        self.assertFalse(dialog.about_tab.diagnostics_logging_checkbox.isChecked())
        self.assertTrue(dialog.about_tab.diagnostics_cli_note_label.isVisible())

    def test_corrupt_settings_json_warning_is_logged_at_startup(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        root = Path(temp_dir.name)
        config_dir = root / "config" / "OSPR"
        config_dir.mkdir(parents=True)
        (config_dir / "settings.json").write_text("{corrupt json", encoding="utf-8")
        log_dir = root / "logs" / "OSPR"

        hotkey_listener = GlobalHotkeyListener(listener_factory=_FakeDaemonListener)
        with patch(
            "ospr.settings.store.get_user_config_dir",
            return_value=config_dir,
        ):
            app = OsprApplication(
                hotkey_listener=hotkey_listener,
                log_dir=log_dir,
                enable_file_logging=True,
                install_diagnostic_hooks=False,
            )
            self.addCleanup(app.logging_controller.shutdown)
            self.addCleanup(app.floating_toolbar_window.close)
            self.addCleanup(app.screen_drawing_overlay_window.close)

        app.logging_controller.flush()
        log_file = log_dir / LOG_FILENAME
        self.assertTrue(log_file.is_file())
        content = log_file.read_text(encoding="utf-8")
        self.assertIn("settings_load_failed", content)


if __name__ == "__main__":
    unittest.main()
