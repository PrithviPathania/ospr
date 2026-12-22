"""Base tool abstraction and tool enumeration for interactive drawing tools in OSPR."""

from __future__ import annotations

from abc import ABC, abstractmethod
from enum import Enum

from PySide6.QtCore import QPoint
from PySide6.QtGui import QPainter


class ToolType(Enum):
    """Enumerates selectable interactive tools on the floating toolbar."""

    DRAW = "draw"
    RULER = "ruler"
    CROSSHAIR = "crosshair"
    ERASER = "eraser"
    SECTION_ERASER = "section_eraser"


class DrawingTool(ABC):
    """Abstract base class representing an interactive drawing tool on the overlay canvas."""

    @abstractmethod
    def handle_mouse_press(self, position: QPoint) -> None:
        """Handle mouse press input at the specified position.

        Args:
            position: Screen coordinate where the mouse button was pressed.
        """

    @abstractmethod
    def handle_mouse_move(self, position: QPoint) -> None:
        """Handle mouse movement input to the specified position.

        Args:
            position: Screen coordinate where the mouse cursor moved.
        """

    @abstractmethod
    def handle_mouse_release(self, position: QPoint) -> None:
        """Handle mouse release input at the specified position.

        Args:
            position: Screen coordinate where the mouse button was released.
        """

    @abstractmethod
    def render_active_preview(self, painter: QPainter) -> None:
        """Render any in-progress drawing preview onto the active painter.

        Args:
            painter: The QPainter instance configured for overlay rendering.
        """
