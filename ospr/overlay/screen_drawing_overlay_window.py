"""Full-screen transparent drawing overlay window for OSPR."""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QScreen
from PySide6.QtWidgets import QApplication, QWidget


class ScreenDrawingOverlayWindow(QWidget):
    """Full-screen, frameless, and transparent overlay window for rendering user strokes."""

    def __init__(self, parent_widget: QWidget | None = None) -> None:
        """Initialize the full-screen transparent overlay window.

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
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setMouseTracking(True)

        self._configure_screen_geometry()

    def _configure_screen_geometry(self) -> None:
        """Position and size the window to span the primary display screen."""
        primary_screen: QScreen | None = QApplication.primaryScreen()
        if primary_screen is not None:
            screen_geometry: QRect = primary_screen.geometry()
            self.setGeometry(screen_geometry)
