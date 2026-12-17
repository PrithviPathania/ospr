"""Automated verification suite for OSPR tools, command-pattern history, and global hotkeys."""

from __future__ import annotations

import dataclasses
import threading
import unittest
from importlib.resources import as_file, files
from typing import Any

from pynput import keyboard
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPixmap,
    QScreen,
    QWheelEvent,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

from ospr.app import OsprApplication
from ospr.history import (
    AddStrokeCommand,
    ClearAllStrokesCommand,
    EraseStrokesCommand,
    UndoRedoHistory,
)
from ospr.hotkeys import GlobalHotkeyListener, HotkeyBindings
from ospr.models import (
    AxisAlignedRulerStroke,
    FreehandStroke,
    FullscreenCrosshairStroke,
    StraightLineStroke,
)
from ospr.overlay import OverlayMode, ScreenDrawingOverlayWindow
from ospr.toolbar import FloatingToolbarWindow
from ospr.tools import (
    EraserTool,
    FullscreenCrosshairTool,
    RulerMeasurement,
    RulerTool,
    ToolType,
)


class _FakeDaemonListener(threading.Thread):
    """Test double mimicking pynput.keyboard.Listener as a threading.Thread."""

    def __init__(self, on_press: Any = None, **_kwargs: Any) -> None:
        super().__init__(daemon=False)
        self.on_press = on_press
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


class OsprTestCase(unittest.TestCase):
    """Base test case ensuring a shared QApplication instance exists."""

    qt_app: QApplication

    @classmethod
    def setUpClass(cls) -> None:
        existing = QApplication.instance()
        cls.qt_app = existing if isinstance(existing, QApplication) else QApplication([])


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
        self.assertEqual(h_meas.start_edge_px + h_meas.length_px + h_meas.end_edge_px, 3840)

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
        self.assertEqual(v_meas.start_edge_px + v_meas.length_px + v_meas.end_edge_px, 1620)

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
    """Widget and integration tests for ADR 2 Crosshair Ctrl+Scroll zoom magnifier."""

    @staticmethod
    def _build_synthetic_backdrop(width: int = 800, height: int = 600) -> QImage:
        """Generate a deterministic synthetic coordinate backdrop with a unique center marker."""
        image = QImage(width, height, QImage.Format.Format_ARGB32)
        image.fill(QColor(30, 41, 59))
        # Paint a red vertical line at x=200 and a bright green pixel at (200, 150)
        for y in range(height):
            image.setPixelColor(200, y, QColor(239, 68, 68))
        for x in range(width):
            image.setPixelColor(x, 150, QColor(59, 130, 246))
        image.setPixelColor(200, 150, QColor(34, 197, 94))
        return image

    def test_wheel_event_scoped_exclusively_to_interactive_crosshair_with_ctrl(self) -> None:
        capture_calls: list[tuple[int, int, int, int]] = []

        def fake_capture(
            _screen: QScreen | None, x: int, y: int, w: int, h: int
        ) -> QPixmap:
            capture_calls.append((x, y, w, h))
            pm = QPixmap(w, h)
            pm.fill(QColor(50, 100, 150))
            return pm

        overlay = ScreenDrawingOverlayWindow(screen_capture=fake_capture)
        overlay.resize(800, 600)

        # 1. STANDBY mode -> ignored, zero capture
        ev_standby = _make_wheel_event(QPointF(200, 150), 120)
        ev_standby.ignore()
        overlay.wheelEvent(ev_standby)
        self.assertFalse(ev_standby.isAccepted())
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 1.0)
        self.assertEqual(capture_calls, [])

        # 2. Other active tools (DRAW, RULER, ERASER) -> ignored, zero capture
        for other_tool in (ToolType.DRAW, ToolType.RULER, ToolType.ERASER):
            overlay.set_active_tool(other_tool)
            ev_other = _make_wheel_event(QPointF(200, 150), 120)
            ev_other.ignore()
            overlay.wheelEvent(ev_other)
            self.assertFalse(ev_other.isAccepted())
            self.assertEqual(overlay.crosshair_tool.zoom_factor, 1.0)
        self.assertEqual(capture_calls, [])

        # 3. CROSSHAIR without Ctrl modifier -> ignored, zero capture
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
        self.assertEqual(capture_calls, [])

        # 4. CROSSHAIR with Ctrl+Scroll up -> accepted, zooms to 2.0x and captures patch
        ev_zoom_in = _make_wheel_event(QPointF(200, 150), 120)
        ev_zoom_in.ignore()
        overlay.wheelEvent(ev_zoom_in)
        self.assertTrue(ev_zoom_in.isAccepted())
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 2.0)
        self.assertEqual(len(capture_calls), 1)
        self.assertEqual(capture_calls[0][2:], (81, 81))
        self.assertIsNotNone(overlay.crosshair_tool.magnifier.captured_pixmap)

        # 5. Ctrl+Scroll down back to 1.0x -> clears transient QPixmap immediately
        ev_zoom_out = _make_wheel_event(QPointF(200, 150), -120)
        overlay.wheelEvent(ev_zoom_out)
        self.assertTrue(ev_zoom_out.isAccepted())
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 1.0)
        self.assertIsNone(overlay.crosshair_tool.magnifier.captured_pixmap)
        self.assertEqual(len(capture_calls), 1)

    def test_click_commits_exact_unscaled_point_and_preserves_zoom_factor(self) -> None:
        backdrop = self._build_synthetic_backdrop()

        def fake_capture(
            _screen: QScreen | None, x: int, y: int, w: int, h: int
        ) -> QPixmap:
            return QPixmap.fromImage(backdrop.copy(x, y, w, h))

        overlay = ScreenDrawingOverlayWindow(screen_capture=fake_capture)
        overlay.resize(800, 600)
        overlay.set_active_tool(ToolType.CROSSHAIR)

        # Zoom to 8.0x (5 steps: 2, 3, 4, 6, 8)
        overlay.wheelEvent(_make_wheel_event(QPointF(200, 150), 120 * 5))
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 8.0)

        # Click at (200, 150) and (215, 165) consecutively while zoomed
        for target in (QPoint(200, 150), QPoint(215, 165)):
            press = QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(target),
                QPointF(target),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            overlay.mousePressEvent(press)

        self.assertEqual(overlay.crosshair_tool.zoom_factor, 8.0)
        self.assertEqual(len(overlay.history.strokes), 2)
        self.assertIsInstance(overlay.history.strokes[0], FullscreenCrosshairStroke)
        self.assertEqual(overlay.history.strokes[0].center_point, QPoint(200, 150))
        self.assertEqual(overlay.history.strokes[1].center_point, QPoint(215, 165))

    def test_leave_preserves_zoom_while_deactivation_and_standby_reset_and_discard(
        self,
    ) -> None:
        def fake_capture(
            _screen: QScreen | None, _x: int, _y: int, w: int, h: int
        ) -> QPixmap:
            pm = QPixmap(w, h)
            pm.fill(QColor(80, 90, 100))
            return pm

        overlay = ScreenDrawingOverlayWindow(screen_capture=fake_capture)
        overlay.resize(800, 600)
        overlay.set_active_tool(ToolType.CROSSHAIR)
        overlay.wheelEvent(_make_wheel_event(QPointF(200, 150), 120 * 3))  # 4.0x
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 4.0)
        self.assertIsNotNone(overlay.crosshair_tool.magnifier.captured_pixmap)

        # leaveEvent clears visible preview and discards transient QPixmap, preserving zoom
        overlay.leaveEvent(QEvent(QEvent.Type.Leave))
        self.assertIsNone(overlay.crosshair_tool.cursor_position)
        self.assertIsNone(overlay.crosshair_tool.magnifier.captured_pixmap)
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 4.0)

        # Moving back onto the overlay resumes capture at the preserved 4.0x zoom
        overlay.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(250, 180),
                QPointF(250, 180),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 4.0)
        self.assertIsNotNone(overlay.crosshair_tool.magnifier.captured_pixmap)

        # Switching to another tool resets zoom to 1.0x and discards transient QPixmap
        overlay.set_active_tool(ToolType.DRAW)
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 1.0)
        self.assertIsNone(overlay.crosshair_tool.magnifier.captured_pixmap)

        # Reactivating Crosshair starts cleanly at 1.0x, then switching to STANDBY resets zoom
        overlay.set_active_tool(ToolType.CROSSHAIR)
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 1.0)
        overlay.wheelEvent(_make_wheel_event(QPointF(200, 150), 120 * 2))  # 3.0x
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 3.0)
        overlay.set_mode(OverlayMode.STANDBY)
        self.assertEqual(overlay.crosshair_tool.zoom_factor, 1.0)
        self.assertIsNone(overlay.crosshair_tool.magnifier.captured_pixmap)

    def test_rate_limiting_throttles_rapid_moves_and_refreshes_immediately_on_zoom(
        self,
    ) -> None:
        now: list[float] = [100.0]
        capture_count: list[int] = [0]

        def fake_capture(
            _screen: QScreen | None, _x: int, _y: int, w: int, h: int
        ) -> QPixmap:
            capture_count[0] += 1
            pm = QPixmap(w, h)
            pm.fill(QColor(100, 120, 140))
            return pm

        overlay = ScreenDrawingOverlayWindow(
            screen_capture=fake_capture,
            monotonic_clock=lambda: now[0],
            magnifier_capture_interval=0.016,
        )
        overlay.resize(800, 600)
        overlay.set_active_tool(ToolType.CROSSHAIR)

        # Initial zoom triggers immediate capture (#1)
        overlay.wheelEvent(_make_wheel_event(QPointF(200, 150), 120))
        self.assertEqual(capture_count[0], 1)

        # Rapid mouse moves within 16ms are throttled (no extra captures yet)
        for offset in (2, 4, 6, 8):
            now[0] += 0.002
            overlay.mouseMoveEvent(
                QMouseEvent(
                    QEvent.Type.MouseMove,
                    QPointF(200 + offset, 150),
                    QPointF(200 + offset, 150),
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
        self.assertEqual(capture_count[0], 1)

        # Zoom change refreshes immediately even inside the 16ms window (#2)
        now[0] += 0.002
        overlay.wheelEvent(_make_wheel_event(QPointF(208, 150), 120))
        self.assertEqual(capture_count[0], 2)

        # Once >= 16ms elapses, the next mouse move captures immediately (#3)
        now[0] += 0.020
        overlay.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(220, 160),
                QPointF(220, 160),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        self.assertEqual(capture_count[0], 3)

    def test_render_centers_magnified_target_pixel_leaves_guide_gap_and_handles_null_pixmap(
        self,
    ) -> None:
        backdrop = self._build_synthetic_backdrop()

        def fake_capture(
            _screen: QScreen | None, x: int, y: int, w: int, h: int
        ) -> QPixmap:
            return QPixmap.fromImage(backdrop.copy(x, y, w, h))

        overlay = ScreenDrawingOverlayWindow(screen_capture=fake_capture)
        overlay.resize(800, 600)
        overlay.set_active_tool(ToolType.CROSSHAIR)
        overlay.wheelEvent(_make_wheel_event(QPointF(200, 150), 120 * 5))  # 8.0x

        tool = overlay.crosshair_tool
        layout = tool.magnifier.compute_layout(QPoint(200, 150), tool.screen_bounds)

        canvas = QImage(800, 600, QImage.Format.Format_ARGB32)
        canvas.fill(Qt.GlobalColor.transparent)
        painter = QPainter(canvas)
        tool.render_active_preview(painter)
        painter.end()

        # Verify passive dotted line leaves a clear gap around the target pixel (200, 150)
        self.assertEqual(canvas.pixelColor(200, 150).alpha(), 0)
        self.assertEqual(canvas.pixelColor(205, 150).alpha(), 0)
        self.assertEqual(canvas.pixelColor(200, 145).alpha(), 0)

        # Verify the center magnified pixel inside the loupe shows the exact green target pixel
        center_sample_x = layout.center_pixel_rect.x() + (
            layout.center_pixel_rect.width() // 2
        )
        center_sample_y = layout.center_pixel_rect.y() + (
            layout.center_pixel_rect.height() // 2
        )
        sampled = canvas.pixelColor(center_sample_x, center_sample_y)
        self.assertEqual((sampled.red(), sampled.green(), sampled.blue()), (34, 197, 94))

        # Verify null QPixmap triggers graceful fallback without crashing
        overlay.set_screen_capture(lambda *_args: QPixmap())
        overlay.wheelEvent(_make_wheel_event(QPointF(200, 150), 120))  # 12.0x
        self.assertTrue(tool.magnifier.capture_failed)

        fallback_canvas = QImage(800, 600, QImage.Format.Format_ARGB32)
        fallback_canvas.fill(Qt.GlobalColor.transparent)
        painter = QPainter(fallback_canvas)
        tool.render_active_preview(painter)
        painter.end()
        self.assertGreater(
            fallback_canvas.pixelColor(
                layout.frame_rect.center().x(),
                layout.frame_rect.center().y(),
            ).alpha(),
            0,
        )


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

    def test_eraser_click_and_drag_removes_all_stroke_types_including_crosshair(self) -> None:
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
        self.assertEqual(
            {f.name for f in dataclasses.fields(HotkeyBindings)},
            {"toggle_drawing", "toggle_ruler", "clear_all", "toggle_crosshair"},
        )

        # Duplicate keys rejected
        with self.assertRaises(ValueError):
            HotkeyBindings(toggle_drawing=keyboard.Key.f1, toggle_ruler=keyboard.Key.f1)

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
        listener.toggle_crosshair_mode_requested.connect(lambda: events.append("crosshair"))

        listener.start()
        try:
            self.assertTrue(listener.is_listening)
            self.assertEqual(len(created_listeners), 1)
            thread = created_listeners[0]
            self.assertTrue(thread.daemon)

            # Bound keys from background thread emit Qt signals
            thread.simulate_key_from_thread(keyboard.Key.f1)
            thread.simulate_key_from_thread(keyboard.Key.f2)
            thread.simulate_key_from_thread(keyboard.Key.f3)
            thread.simulate_key_from_thread(keyboard.Key.f4)
            self.qt_app.processEvents()
            self.assertEqual(events, ["draw", "ruler", "clear", "crosshair"])

            # Unbound / sensitive keys (letters, Ctrl+Z, F5, space) are ignored & NEVER stored
            secret_keys: list[Any] = [
                keyboard.KeyCode.from_char("p"),
                keyboard.KeyCode.from_char("a"),
                keyboard.KeyCode.from_char("s"),
                keyboard.KeyCode.from_char("z"),
                keyboard.Key.ctrl_l,
                keyboard.Key.f5,
                keyboard.Key.space,
                None,
            ]
            for key in secret_keys:
                thread.simulate_key_from_thread(key)
            self.qt_app.processEvents()

            self.assertEqual(events, ["draw", "ruler", "clear", "crosshair"])
            # Verify no attribute on listener stores any pressed key
            for attr_value in listener.__dict__.values():
                if isinstance(attr_value, (list, set, tuple, dict)):
                    self.assertEqual(len(attr_value), 0)
        finally:
            listener.stop()
            self.assertFalse(listener.is_listening)
            self.assertTrue(created_listeners[0].stopped)

    def test_real_pynput_listener_runs_on_daemon_thread(self) -> None:
        listener = GlobalHotkeyListener()
        listener.start()
        try:
            self.assertTrue(listener.is_listening)
            self.assertIsNotNone(listener.listener_thread)
            self.assertTrue(listener.listener_thread.daemon)
            self.assertTrue(listener.listener_thread.is_alive())
        finally:
            listener.stop()
            self.assertFalse(listener.is_listening)


class TestAppIntegrationAndStrictConstraints(OsprTestCase):
    """End-to-end tests of OsprApplication, overlay, toolbar, and strict constraints."""

    def test_undo_redo_strictly_toolbar_buttons_only(self) -> None:
        fake_listeners: list[_FakeDaemonListener] = []
        hotkey_listener = GlobalHotkeyListener(
            listener_factory=lambda **kw: (
                fake_listeners.append(_FakeDaemonListener(**kw)) or fake_listeners[-1]
            )
        )
        app = OsprApplication(hotkey_listener=hotkey_listener)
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
        self.assertIsInstance(app.history.strokes[0], AxisAlignedRulerStroke)
        self.assertTrue(app.history.strokes[0].is_vertical)

        # Undo and Redo via toolbar buttons
        toolbar.undo_button.click()
        self.assertEqual(len(app.history.strokes), 0)
        toolbar.redo_button.click()
        self.assertEqual(len(app.history.strokes), 1)

    def test_hotkeys_wire_f1_f2_f3_f4_to_toolbar_and_overlay(self) -> None:
        fake_listeners: list[_FakeDaemonListener] = []
        hotkey_listener = GlobalHotkeyListener(
            listener_factory=lambda **kw: (
                fake_listeners.append(_FakeDaemonListener(**kw)) or fake_listeners[-1]
            )
        )
        app = OsprApplication(hotkey_listener=hotkey_listener)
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

    def test_all_eight_svg_assets_resolve_and_render_transparently(self) -> None:
        expected_svgs: tuple[str, ...] = (
            "dotsDragHandle.svg",
            "draw.svg",
            "ruler.svg",
            "crosshair.svg",
            "eraser.svg",
            "undo.svg",
            "redo.svg",
            "clear.svg",
        )
        assets_dir = files("ospr").joinpath("assets")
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

        # All 7 toolbar buttons have SVG icons, empty text, 46x46 size, and labels
        expected_buttons = (
            (toolbar.draw_button, "Draw", "F1"),
            (toolbar.ruler_button, "Ruler", "F2"),
            (toolbar.crosshair_button, "Crosshair", "F4"),
            (toolbar.eraser_button, "Eraser", "Eraser"),
            (toolbar.undo_button, "Undo", "Undo"),
            (toolbar.redo_button, "Redo", "Redo"),
            (toolbar.clear_all_button, "Clear All", "F3"),
        )
        for button, accessible_name, tooltip_fragment in expected_buttons:
            self.assertEqual(button.text(), "")
            self.assertEqual(button.size(), QSize(46, 46))
            self.assertEqual(button.iconSize(), QSize(28, 28))
            self.assertFalse(button.icon().isNull())
            self.assertEqual(button.accessibleName(), accessible_name)
            self.assertIn(tooltip_fragment, button.toolTip())

        # Preserves toolbar dragging behavior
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


if __name__ == "__main__":
    unittest.main()
