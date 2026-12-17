"""Floating draggable toolbar window for OSPR."""

from __future__ import annotations

from importlib.resources import as_file, files

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QMouseEvent, QPainter, QPixmap, QScreen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ospr.tools.drawing_tool import ToolType

_TOOLBAR_BUTTON_STYLESHEET: str = """
QPushButton {
    background-color: rgba(30, 30, 35, 230);
    color: #d1d5db;
    border: 1px solid rgba(255, 255, 255, 30);
    border-radius: 8px;
    font-size: 18px;
    font-weight: bold;
}
QPushButton:hover {
    background-color: rgba(50, 50, 60, 240);
    border-color: rgba(255, 255, 255, 70);
}
QPushButton:checked {
    background-color: #2563eb;
    color: #ffffff;
    border: 1px solid #60a5fa;
}
QPushButton:checked:hover {
    background-color: #1d4ed8;
    color: #ffffff;
    border: 1px solid #93c5fd;
}
QPushButton#standbyButton:checked {
    background-color: rgba(71, 85, 105, 235);
    color: #f8fafc;
    border: 1px solid #94a3b8;
}
QPushButton#standbyButton:checked:hover {
    background-color: rgba(82, 98, 120, 240);
    color: #ffffff;
    border: 1px solid #cbd5e1;
}
QPushButton:disabled {
    background-color: rgba(20, 20, 25, 110);
    color: rgba(255, 255, 255, 45);
    border: 1px solid rgba(255, 255, 255, 12);
}
"""

_DRAG_HANDLE_STYLESHEET: str = """
QLabel {
    background-color: rgba(30, 30, 35, 210);
    border: 1px solid rgba(255, 255, 255, 25);
    border-radius: 6px;
    padding: 0px;
}
"""

_TOOLBAR_ICON_SIZE: QSize = QSize(28, 28)
_DRAG_HANDLE_ICON_SIZE: QSize = QSize(16, 16)


def _load_svg_icon(icon_filename: str) -> QIcon:
    """Load an SVG asset from ``ospr/assets`` as a ``QIcon``."""
    resource = files("ospr").joinpath("assets", icon_filename)
    if not resource.is_file():
        raise FileNotFoundError(f"Missing toolbar SVG asset: {icon_filename}")
    with as_file(resource) as svg_path:
        icon: QIcon = QIcon(str(svg_path))
    if icon.isNull():
        raise ValueError(f"Failed to load toolbar SVG icon: {icon_filename}")
    return icon


def _load_svg_pixmap(
    icon_filename: str,
    logical_size: QSize,
    device_pixel_ratio: float,
) -> QPixmap:
    """Render an SVG asset from ``ospr/assets`` onto a transparent HiDPI ``QPixmap``."""
    resource = files("ospr").joinpath("assets", icon_filename)
    if not resource.is_file():
        raise FileNotFoundError(f"Missing toolbar SVG asset: {icon_filename}")

    scale: float = max(1.0, device_pixel_ratio)
    pixel_width: int = max(1, round(logical_size.width() * scale))
    pixel_height: int = max(1, round(logical_size.height() * scale))

    pixmap: QPixmap = QPixmap(pixel_width, pixel_height)
    pixmap.fill(Qt.GlobalColor.transparent)

    with as_file(resource) as svg_path:
        renderer: QSvgRenderer = QSvgRenderer(str(svg_path))
        if not renderer.isValid():
            raise ValueError(f"Invalid toolbar SVG asset: {icon_filename}")
        painter: QPainter = QPainter(pixmap)
        try:
            renderer.render(painter)
        finally:
            painter.end()

    pixmap.setDevicePixelRatio(scale)
    return pixmap


class FloatingToolbarWindow(QWidget):
    """Floating draggable toolbar palette providing tool selection and canvas actions."""

    tool_changed: Signal = Signal(object)
    undo_requested: Signal = Signal()
    redo_requested: Signal = Signal()
    clear_all_requested: Signal = Signal()

    def __init__(self, parent_widget: QWidget | None = None) -> None:
        """Initialize the floating toolbar window.

        Args:
            parent_widget: Optional parent widget.
        """
        super().__init__(parent_widget)

        self.setWindowTitle("OSPR Toolbar")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._mouse_drag_start_position: QPoint = QPoint()
        self._tool_buttons: dict[ToolType, QPushButton] = {}

        self._initialize_user_interface()
        self._position_toolbar_on_screen()

    @property
    def drag_handle(self) -> QLabel:
        """Return the toolbar drag handle label."""
        return self._drag_handle

    @property
    def standby_button(self) -> QPushButton:
        """Return the Pointer / Standby toggle button."""
        return self._standby_button

    @property
    def draw_button(self) -> QPushButton:
        """Return the Draw toggle button."""
        return self._draw_button

    @property
    def ruler_button(self) -> QPushButton:
        """Return the Ruler toggle button."""
        return self._ruler_button

    @property
    def crosshair_button(self) -> QPushButton:
        """Return the Crosshair toggle button."""
        return self._crosshair_button

    @property
    def eraser_button(self) -> QPushButton:
        """Return the Eraser toggle button."""
        return self._eraser_button

    @property
    def undo_button(self) -> QPushButton:
        """Return the Undo action button."""
        return self._undo_button

    @property
    def redo_button(self) -> QPushButton:
        """Return the Redo action button."""
        return self._redo_button

    @property
    def clear_all_button(self) -> QPushButton:
        """Return the Clear All action button."""
        return self._clear_all_button

    @property
    def active_tool(self) -> ToolType | None:
        """Return the currently checked ToolType, or None if no tool is selected."""
        for tool_type, button in self._tool_buttons.items():
            if button.isChecked():
                return tool_type
        return None

    def _create_toolbar_button(
        self,
        icon_filename: str,
        accessible_name: str,
        tooltip_text: str,
        checkable: bool,
    ) -> QPushButton:
        """Create a uniformly styled toolbar button with an SVG icon."""
        button: QPushButton = QPushButton("", self)
        button.setIcon(_load_svg_icon(icon_filename))
        button.setIconSize(_TOOLBAR_ICON_SIZE)
        button.setAccessibleName(accessible_name)
        button.setCheckable(checkable)
        button.setFixedSize(46, 46)
        button.setToolTip(tooltip_text)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setStyleSheet(_TOOLBAR_BUTTON_STYLESHEET)
        return button

    def _initialize_user_interface(self) -> None:
        """Initialize layout, drag handle, tool toggle buttons, and history action buttons."""
        layout: QVBoxLayout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self._drag_handle: QLabel = QLabel(self)
        self._drag_handle.setPixmap(
            _load_svg_pixmap(
                "dotsDragHandle.svg",
                _DRAG_HANDLE_ICON_SIZE,
                self.devicePixelRatioF(),
            )
        )
        self._drag_handle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drag_handle.setFixedSize(46, 18)
        self._drag_handle.setAccessibleName("Drag Handle")
        self._drag_handle.setToolTip("Drag to move toolbar")
        self._drag_handle.setStyleSheet(_DRAG_HANDLE_STYLESHEET)
        self._drag_handle.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        layout.addWidget(self._drag_handle)

        # Dedicated Pointer / Standby (Deselect) button kept outside _tool_buttons
        self._standby_button: QPushButton = self._create_toolbar_button(
            "pointer.svg",
            "Pointer / Standby",
            "Pointer / Standby — Click to deselect active tool and click through",
            checkable=True,
        )
        self._standby_button.setObjectName("standbyButton")

        # Tool toggle buttons
        self._draw_button: QPushButton = self._create_toolbar_button(
            "draw.svg",
            "Draw",
            "Draw (F1) — Hold Shift for 45° straight lines (click again to deselect)",
            checkable=True,
        )
        self._ruler_button: QPushButton = self._create_toolbar_button(
            "ruler.svg",
            "Ruler",
            "Ruler (F2) — Hold Shift for vertical (physical px) (click again to deselect)",
            checkable=True,
        )
        self._crosshair_button: QPushButton = self._create_toolbar_button(
            "crosshair.svg",
            "Crosshair",
            "Full-Screen Crosshair (F4) — Hold Ctrl + Scroll to resize lines (click again to deselect)",
            checkable=True,
        )
        self._eraser_button: QPushButton = self._create_toolbar_button(
            "eraser.svg",
            "Eraser",
            "Eraser — Click or drag over strokes (click again to deselect)",
            checkable=True,
        )

        self._tool_buttons = {
            ToolType.DRAW: self._draw_button,
            ToolType.RULER: self._ruler_button,
            ToolType.CROSSHAIR: self._crosshair_button,
            ToolType.ERASER: self._eraser_button,
        }

        # Separator between tool toggles and history/canvas actions
        separator: QFrame = QFrame(self)
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFixedHeight(2)
        separator.setStyleSheet("background-color: rgba(255, 255, 255, 30); border: none;")

        # History & canvas action buttons (Undo/Redo strictly button-only; no hotkeys)
        self._undo_button: QPushButton = self._create_toolbar_button(
            "undo.svg",
            "Undo",
            "Undo",
            checkable=False,
        )
        self._redo_button: QPushButton = self._create_toolbar_button(
            "redo.svg",
            "Redo",
            "Redo",
            checkable=False,
        )
        self._clear_all_button: QPushButton = self._create_toolbar_button(
            "clear.svg",
            "Clear All",
            "Clear All Strokes (F3)",
            checkable=False,
        )

        # Undo and Redo start visually dimmed and disabled until history exists
        self.set_history_state(can_undo=False, can_redo=False)

        # Wire Standby and tool toggle buttons
        self._standby_button.toggled.connect(self._on_standby_button_toggled)
        self._draw_button.toggled.connect(
            lambda checked: self._on_tool_button_toggled(ToolType.DRAW, checked)
        )
        self._ruler_button.toggled.connect(
            lambda checked: self._on_tool_button_toggled(ToolType.RULER, checked)
        )
        self._crosshair_button.toggled.connect(
            lambda checked: self._on_tool_button_toggled(ToolType.CROSSHAIR, checked)
        )
        self._eraser_button.toggled.connect(
            lambda checked: self._on_tool_button_toggled(ToolType.ERASER, checked)
        )

        # Wire action buttons
        self._undo_button.clicked.connect(self.undo_requested.emit)
        self._redo_button.clicked.connect(self.redo_requested.emit)
        self._clear_all_button.clicked.connect(self.clear_all_requested.emit)

        for widget in (
            self._standby_button,
            self._draw_button,
            self._ruler_button,
            self._crosshair_button,
            self._eraser_button,
            separator,
            self._undo_button,
            self._redo_button,
            self._clear_all_button,
        ):
            layout.addWidget(widget)

        self._sync_standby_button()

    def _sync_standby_button(self) -> None:
        """Keep standby_button checked whenever no interactive tool is active."""
        should_be_checked: bool = self.active_tool is None
        if self._standby_button.isChecked() != should_be_checked:
            self._standby_button.blockSignals(True)
            self._standby_button.setChecked(should_be_checked)
            self._standby_button.blockSignals(False)

    def _on_standby_button_toggled(self, checked: bool) -> None:
        """Deselect any active tool when checked, or keep checked when already in Standby."""
        if checked:
            self.select_tool(None)
            return
        self._sync_standby_button()

    def _on_tool_button_toggled(self, tool_type: ToolType, checked: bool) -> None:
        """Enforce mutual exclusion between Eraser and drawing tools, and emit tool_changed."""
        if checked:
            for other_type, other_button in self._tool_buttons.items():
                if other_type is not tool_type and other_button.isChecked():
                    other_button.blockSignals(True)
                    other_button.setChecked(False)
                    other_button.blockSignals(False)

        self._sync_standby_button()
        self.tool_changed.emit(self.active_tool)

    def select_tool(self, tool_type: ToolType | None) -> None:
        """Programmatically select a tool, or pass None to deselect all tools (STANDBY).

        Args:
            tool_type: The ToolType to activate, or None to deselect everything.
        """
        previous_tool: ToolType | None = self.active_tool
        for candidate_type, button in self._tool_buttons.items():
            should_check: bool = candidate_type is tool_type
            if button.isChecked() != should_check:
                button.blockSignals(True)
                button.setChecked(should_check)
                button.blockSignals(False)

        self._sync_standby_button()
        new_tool: ToolType | None = self.active_tool
        if new_tool is not previous_tool:
            self.tool_changed.emit(new_tool)

    def toggle_tool(self, tool_type: ToolType) -> None:
        """Toggle a specific tool button on or off."""
        button: QPushButton = self._tool_buttons[tool_type]
        button.toggle()

    def set_history_state(self, can_undo: bool, can_redo: bool) -> None:
        """Enable or disable (and visually dim) the Undo and Redo buttons.

        Args:
            can_undo: True when the undo stack is non-empty.
            can_redo: True when the redo stack is non-empty.
        """
        self._undo_button.setEnabled(can_undo)
        self._redo_button.setEnabled(can_redo)

    def _position_toolbar_on_screen(self) -> None:
        """Position the toolbar along the right edge of the primary display screen."""
        primary_screen: QScreen | None = QApplication.primaryScreen()
        if primary_screen is not None:
            screen_geometry: QRect = primary_screen.geometry()
            target_horizontal_coordinate: int = screen_geometry.right() - 70
            target_vertical_coordinate: int = (
                screen_geometry.top() + (screen_geometry.height() // 2) - 180
            )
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
            mouse_event.buttons() & Qt.MouseButton.LeftButton
            and not self._mouse_drag_start_position.isNull()
        ):
            global_mouse_position: QPoint = mouse_event.globalPosition().toPoint()
            new_window_position: QPoint = (
                global_mouse_position - self._mouse_drag_start_position
            )
            self.move(new_window_position)
            mouse_event.accept()

    def mouseReleaseEvent(self, mouse_event: QMouseEvent) -> None:
        """Finalize window dragging when the left mouse button is released.

        Args:
            mouse_event: The Qt mouse event.
        """
        if mouse_event.button() == Qt.MouseButton.LeftButton:
            self._mouse_drag_start_position = QPoint()
            mouse_event.accept()
