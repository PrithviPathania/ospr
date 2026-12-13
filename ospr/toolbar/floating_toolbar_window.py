"""Floating draggable toolbar window for OSPR."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QMouseEvent, QScreen
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget


class FloatingToolbarWindow(QWidget):
    """Floating draggable toolbar palette providing tool selection and canvas actions."""

    def __init__(self, parent_widget: QWidget | None = None) -> None:
        """Initialize the floating toolbar window.

        Args:
            parent_widget: Optional parent widget.
        """
        super().__init__(parent_widget)

        self.setWindowTitle("OSPR")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._mouse_drag_start_position: QPoint = QPoint()
        self._initialize_user_interface()
        self._position_toolbar_on_screen()

    def _initialize_user_interface(self) -> None:
        """Initialize layout and container widgets."""
        layout: QVBoxLayout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

    def _position_toolbar_on_screen(self) -> None:
        """Position the toolbar along the right edge of the primary display screen."""
        primary_screen: QScreen | None = QApplication.primaryScreen()
        if primary_screen is not None:
            screen_geometry: QRect = primary_screen.geometry()
            target_horizontal_coordinate: int = screen_geometry.width() - 70
            target_vertical_coordinate: int = (screen_geometry.height() // 2) - 170
            self.move(target_horizontal_coordinate, target_vertical_coordinate)

    def mousePressEvent(self, mouse_event: QMouseEvent) -> None:
        """Handle mouse press events to initialize window dragging.

        Args:
            mouse_event: The Qt mouse event.
        """
        if mouse_event.button() == Qt.MouseButton.LeftButton:
            global_mouse_position: QPoint = mouse_event.globalPosition().toPoint()
            top_left_window_corner: QPoint = self.frameGeometry().topLeft()
            self._mouse_drag_start_position = (
                global_mouse_position - top_left_window_corner
            )
            mouse_event.accept()

    def mouseMoveEvent(self, mouse_event: QMouseEvent) -> None:
        """Handle mouse move events to reposition the toolbar during dragging.

        Args:
            mouse_event: The Qt mouse event.
        """
        if (
            mouse_event.buttons() == Qt.MouseButton.LeftButton
            and not self._mouse_drag_start_position.isNull()
        ):
            global_mouse_position: QPoint = mouse_event.globalPosition().toPoint()
            new_window_position: QPoint = (
                global_mouse_position - self._mouse_drag_start_position
            )
            self.move(new_window_position)
            mouse_event.accept()
