"""Always-on-top 2x5 quick-load Presets panel window for OSPR (ADR 1)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Literal

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QKeyEvent, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ospr.presets.manager import PresetManager, build_preset_from_canvas
from ospr.presets.models import (
    MAX_PRESET_NAME_LENGTH,
    PRESET_FILE_EXTENSION,
    PRESET_SLOT_COUNT,
    CanvasReference,
    Preset,
    PresetSlotSummary,
    PresetValidationError,
    ToolConfig,
)
from ospr.presets.store import ensure_preset_extension
from ospr.presets.thumbnail import THUMBNAIL_DEFAULT_SIZE
from ospr.settings.theme import DARK_PALETTE, ThemePalette, build_dialog_stylesheet

_FILE_DIALOG_FILTER: str = (
    f"OSPR Presets (*{PRESET_FILE_EXTENSION});;JSON Files (*.json)"
)


def _format_short_timestamp(iso_utc: str | None) -> str:
    """Format an ISO-8601 UTC timestamp concisely for compact slot cards."""
    if not iso_utc:
        return "No preset saved"
    try:
        dt = datetime.fromisoformat(iso_utc.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return iso_utc


class _PresetSlotCard(QFrame):
    """Single compact slot card inside the 2x5 Presets panel grid."""

    def __init__(
        self,
        slot: int,
        panel: PresetsPanelWindow,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._slot: int = slot
        self._panel: PresetsPanelWindow = panel
        self._is_occupied: bool = False
        self._is_confirming_overwrite: bool = False
        self._pending_overwrite_action: Literal["save", "import"] | None = None
        self._is_renaming: bool = False

        self.setObjectName("presetSlotCard")
        self.setProperty("occupied", "false")
        self.setMinimumWidth(190)

        layout: QVBoxLayout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # Header: slot number + full-width slot name
        top_row: QHBoxLayout = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)

        self._badge_label: QLabel = QLabel(str(slot), self)
        self._badge_label.setObjectName("slotNumberBadge")
        self._badge_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._badge_label.setFixedHeight(22)
        self._badge_label.setMinimumWidth(24)

        self._name_label: QLabel = QLabel(f"Slot {slot}", self)
        self._name_label.setObjectName("slotNameLabel")
        self._name_label.setTextFormat(Qt.TextFormat.PlainText)
        self._name_label.setToolTip(f"Slot {slot}")

        self._count_label: QLabel = QLabel("Empty", self)
        self._count_label.setObjectName("mutedLabel")

        top_row.addWidget(self._badge_label)
        top_row.addWidget(self._name_label, 1)
        layout.addLayout(top_row)

        # Vector-only thumbnail
        self._thumbnail_label: QLabel = QLabel(self)
        self._thumbnail_label.setObjectName("presetThumbnailLabel")
        self._thumbnail_label.setFixedSize(THUMBNAIL_DEFAULT_SIZE)
        self._thumbnail_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._thumbnail_label.setAccessibleName(f"Slot {slot} vector preview")
        layout.addWidget(self._thumbnail_label, 0, Qt.AlignmentFlag.AlignHCenter)

        # Metadata: stroke count + timestamp
        meta_row: QHBoxLayout = QHBoxLayout()
        meta_row.setContentsMargins(2, 0, 2, 0)
        meta_row.setSpacing(4)
        self._timestamp_label: QLabel = QLabel("No preset saved", self)
        self._timestamp_label.setObjectName("mutedLabel")
        self._timestamp_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        meta_row.addWidget(self._count_label)
        meta_row.addStretch(1)
        meta_row.addWidget(self._timestamp_label)
        layout.addLayout(meta_row)

        # Inline rename row (hidden until Rename clicked)
        self._rename_bar: QWidget = QWidget(self)
        rename_layout: QHBoxLayout = QHBoxLayout(self._rename_bar)
        rename_layout.setContentsMargins(0, 0, 0, 0)
        rename_layout.setSpacing(4)

        self._rename_input: QLineEdit = QLineEdit(self._rename_bar)
        self._rename_input.setMaxLength(MAX_PRESET_NAME_LENGTH)
        self._rename_input.setPlaceholderText("Preset name")
        self._rename_input.setAccessibleName(f"Rename Slot {slot}")
        self._rename_input.returnPressed.connect(self._commit_rename)

        self._rename_ok_button: QPushButton = QPushButton("OK", self._rename_bar)
        self._rename_ok_button.setObjectName("primaryButton")
        self._rename_ok_button.setStyleSheet("padding: 3px 6px; font-size: 10px;")
        self._rename_ok_button.clicked.connect(self._commit_rename)

        self._rename_cancel_button: QPushButton = QPushButton("✕", self._rename_bar)
        self._rename_cancel_button.setObjectName("secondaryButton")
        self._rename_cancel_button.setStyleSheet("padding: 3px 6px; font-size: 10px;")
        self._rename_cancel_button.setToolTip("Cancel rename")
        self._rename_cancel_button.clicked.connect(self.cancel_inline_states)

        rename_layout.addWidget(self._rename_input, 1)
        rename_layout.addWidget(self._rename_ok_button)
        rename_layout.addWidget(self._rename_cancel_button)
        self._rename_bar.setVisible(False)
        layout.addWidget(self._rename_bar)

        # Inline overwrite confirmation bar (hidden until Save/Import on occupied slot)
        self._confirm_bar: QFrame = QFrame(self)
        self._confirm_bar.setObjectName("presetConfirmBar")
        confirm_layout: QHBoxLayout = QHBoxLayout(self._confirm_bar)
        confirm_layout.setContentsMargins(6, 4, 6, 4)
        confirm_layout.setSpacing(4)

        confirm_label: QLabel = QLabel("Overwrite?", self._confirm_bar)
        confirm_label.setStyleSheet("font-size: 10px; font-weight: 700;")

        self._confirm_yes_button: QPushButton = QPushButton("Yes", self._confirm_bar)
        self._confirm_yes_button.setObjectName("dangerButton")
        self._confirm_yes_button.setAccessibleName(f"Confirm overwrite Slot {slot}")
        self._confirm_yes_button.setStyleSheet("padding: 2px 7px; font-size: 10px;")
        self._confirm_yes_button.clicked.connect(self._on_confirm_overwrite_yes)

        self._confirm_no_button: QPushButton = QPushButton("No", self._confirm_bar)
        self._confirm_no_button.setObjectName("secondaryButton")
        self._confirm_no_button.setAccessibleName(f"Cancel overwrite Slot {slot}")
        self._confirm_no_button.setStyleSheet("padding: 2px 7px; font-size: 10px;")
        self._confirm_no_button.clicked.connect(self.cancel_inline_states)

        confirm_layout.addWidget(confirm_label, 1)
        confirm_layout.addWidget(self._confirm_yes_button)
        confirm_layout.addWidget(self._confirm_no_button)
        self._confirm_bar.setVisible(False)
        layout.addWidget(self._confirm_bar)

        # Row 1 — Primary actions: Load & Save
        primary_row: QHBoxLayout = QHBoxLayout()
        primary_row.setContentsMargins(0, 0, 0, 0)
        primary_row.setSpacing(4)

        self._load_button: QPushButton = QPushButton("Load", self)
        self._load_button.setObjectName("primaryButton")
        self._load_button.setAccessibleName(f"Load Slot {slot}")
        self._load_button.setStyleSheet("padding: 4px 8px; font-size: 11px;")
        self._load_button.clicked.connect(lambda: self._panel._load_slot(self._slot))

        self._save_button: QPushButton = QPushButton("Save", self)
        self._save_button.setObjectName("secondaryButton")
        self._save_button.setAccessibleName(f"Save Slot {slot}")
        self._save_button.setStyleSheet("padding: 4px 8px; font-size: 11px;")
        self._save_button.clicked.connect(
            lambda: self._panel._save_to_slot(self._slot, confirmed=False)
        )

        primary_row.addWidget(self._load_button, 1)
        primary_row.addWidget(self._save_button, 1)
        layout.addLayout(primary_row)

        # Row 2 — Per-slot file I/O: Import & Export
        file_row: QHBoxLayout = QHBoxLayout()
        file_row.setContentsMargins(0, 0, 0, 0)
        file_row.setSpacing(4)

        self._import_button: QPushButton = QPushButton("Import", self)
        self._import_button.setObjectName("secondaryButton")
        self._import_button.setAccessibleName(f"Import into Slot {slot}")
        self._import_button.setToolTip(
            f"Import a .ospr.json preset file into Slot {slot}"
        )
        self._import_button.setStyleSheet("padding: 3px 6px; font-size: 10px;")
        self._import_button.clicked.connect(
            lambda: self._panel._import_to_slot(self._slot, confirmed=False)
        )

        self._export_button: QPushButton = QPushButton("Export", self)
        self._export_button.setObjectName("secondaryButton")
        self._export_button.setAccessibleName(f"Export Slot {slot}")
        self._export_button.setStyleSheet("padding: 3px 6px; font-size: 10px;")
        self._export_button.clicked.connect(
            lambda: self._panel._export_slot(self._slot)
        )

        file_row.addWidget(self._import_button, 1)
        file_row.addWidget(self._export_button, 1)
        layout.addLayout(file_row)

        # Row 3 — Slot management: Rename & Clear
        manage_row: QHBoxLayout = QHBoxLayout()
        manage_row.setContentsMargins(0, 0, 0, 0)
        manage_row.setSpacing(4)

        self._rename_button: QPushButton = QPushButton("Rename", self)
        self._rename_button.setObjectName("secondaryButton")
        self._rename_button.setAccessibleName(f"Rename Slot {slot}")
        self._rename_button.setStyleSheet("padding: 3px 6px; font-size: 10px;")
        self._rename_button.clicked.connect(self.start_rename)

        self._clear_button: QPushButton = QPushButton("Clear", self)
        self._clear_button.setObjectName("dangerButton")
        self._clear_button.setAccessibleName(f"Clear Slot {slot}")
        self._clear_button.setStyleSheet("padding: 3px 6px; font-size: 10px;")
        self._clear_button.clicked.connect(lambda: self._panel._clear_slot(self._slot))

        manage_row.addWidget(self._rename_button, 1)
        manage_row.addWidget(self._clear_button, 1)
        layout.addLayout(manage_row)

    @property
    def is_confirming_overwrite(self) -> bool:
        return self._is_confirming_overwrite

    @property
    def is_renaming(self) -> bool:
        return self._is_renaming

    @property
    def name_label(self) -> QLabel:
        return self._name_label

    @property
    def count_label(self) -> QLabel:
        return self._count_label

    @property
    def timestamp_label(self) -> QLabel:
        return self._timestamp_label

    @property
    def thumbnail_label(self) -> QLabel:
        return self._thumbnail_label

    @property
    def load_button(self) -> QPushButton:
        return self._load_button

    @property
    def save_button(self) -> QPushButton:
        return self._save_button

    @property
    def import_button(self) -> QPushButton:
        return self._import_button

    @property
    def rename_button(self) -> QPushButton:
        return self._rename_button

    @property
    def export_button(self) -> QPushButton:
        return self._export_button

    @property
    def clear_button(self) -> QPushButton:
        return self._clear_button

    @property
    def confirm_bar(self) -> QFrame:
        return self._confirm_bar

    @property
    def confirm_yes_button(self) -> QPushButton:
        return self._confirm_yes_button

    @property
    def confirm_no_button(self) -> QPushButton:
        return self._confirm_no_button

    @property
    def rename_bar(self) -> QWidget:
        return self._rename_bar

    @property
    def rename_input(self) -> QLineEdit:
        return self._rename_input

    @property
    def rename_ok_button(self) -> QPushButton:
        return self._rename_ok_button

    def show_overwrite_confirmation(
        self, action: Literal["save", "import"] = "save"
    ) -> None:
        self.cancel_inline_states()
        self._is_confirming_overwrite = True
        self._pending_overwrite_action = action
        self._confirm_bar.setVisible(True)

    def _on_confirm_overwrite_yes(self) -> None:
        action: Literal["save", "import"] | None = self._pending_overwrite_action
        self.cancel_inline_states()
        if action == "import":
            self._panel._import_to_slot(self._slot, confirmed=True)
        else:
            self._panel._save_to_slot(self._slot, confirmed=True)

    def start_rename(self) -> None:
        if not self._is_occupied:
            return
        self.cancel_inline_states()
        self._is_renaming = True
        self._rename_input.setText(self._name_label.toolTip())
        self._rename_bar.setVisible(True)
        self._rename_input.setFocus(Qt.FocusReason.OtherFocusReason)
        self._rename_input.selectAll()

    def cancel_inline_states(self) -> None:
        self._is_confirming_overwrite = False
        self._pending_overwrite_action = None
        self._is_renaming = False
        self._confirm_bar.setVisible(False)
        self._rename_bar.setVisible(False)

    def _commit_rename(self) -> None:
        new_name: str = self._rename_input.text()
        if self._panel._rename_slot(self._slot, new_name):
            self.cancel_inline_states()

    def update_summary(
        self,
        summary: PresetSlotSummary,
        thumbnail_pixmap: QPixmap,
    ) -> None:
        self._is_occupied = summary.is_occupied
        self.setProperty("occupied", "true" if summary.is_occupied else "false")
        style = self.style()
        if style is not None:
            style.unpolish(self)
            style.polish(self)

        display_name: str = summary.name
        if len(display_name) > 20:
            display_name = display_name[:19] + "…"
        self._name_label.setText(display_name)
        self._name_label.setToolTip(summary.name)

        if summary.is_occupied:
            noun: str = "stroke" if summary.stroke_count == 1 else "strokes"
            self._count_label.setText(f"{summary.stroke_count} {noun}")
        else:
            self._count_label.setText("Empty")

        self._timestamp_label.setText(
            _format_short_timestamp(summary.updated_at).replace(" UTC", "Z")
            if summary.updated_at
            else "—"
        )
        self._timestamp_label.setToolTip(_format_short_timestamp(summary.updated_at))
        self._thumbnail_label.setPixmap(thumbnail_pixmap)

        self._load_button.setEnabled(summary.is_occupied)
        self._rename_button.setEnabled(summary.is_occupied)
        self._export_button.setEnabled(summary.is_occupied)
        self._clear_button.setEnabled(summary.is_occupied)
        if not summary.is_occupied:
            self.cancel_inline_states()


class PresetsPanelWindow(QDialog):
    """Always-on-top themed 2x5 quick-load Presets panel (ADR 1).

    Supports local focus-only ``1``–``9`` (Slots 1–9) and ``0`` (Slot 10)
    quick-loading without registering any global ``pynput`` hotkeys.
    """

    def __init__(
        self,
        preset_manager: PresetManager,
        *,
        get_canvas_snapshot: Callable[[], tuple[tuple, CanvasReference, ToolConfig]]
        | None = None,
        get_canvas_reference: Callable[[], CanvasReference] | None = None,
        on_prepare_modal_dialog: Callable[[], None] | None = None,
        save_file_dialog: Callable[[QWidget, str], str] | None = None,
        open_file_dialog: Callable[[QWidget], str] | None = None,
        palette: ThemePalette = DARK_PALETTE,
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the modeless Presets panel window."""
        super().__init__(parent)
        self._preset_manager: PresetManager = preset_manager
        self._get_canvas_snapshot = get_canvas_snapshot
        self._get_canvas_reference = get_canvas_reference
        self._on_prepare_modal_dialog = on_prepare_modal_dialog
        self._save_file_dialog = save_file_dialog
        self._open_file_dialog = open_file_dialog
        self._current_palette: ThemePalette = palette
        self._slot_cards: dict[int, _PresetSlotCard] = {}

        self.setObjectName("osprPresetsPanel")
        self.setWindowTitle("OSPR Presets & Quick-Load Slots")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setModal(False)
        self.setMinimumSize(1020, 620)
        self.resize(1060, 680)

        root_layout: QVBoxLayout = QVBoxLayout(self)
        root_layout.setContentsMargins(14, 12, 14, 12)
        root_layout.setSpacing(10)

        # Header
        title_col: QVBoxLayout = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)

        title_label: QLabel = QLabel("Presets & Quick-Load Slots", self)
        title_label.setObjectName("aboutTitleLabel")
        subtitle_label: QLabel = QLabel(
            "Local offline .ospr.json slots with vector-only previews (no screenshots). "
            "Press 1–9 or 0 while focused to quick-load; Undo restores previous strokes.",
            self,
        )
        subtitle_label.setObjectName("mutedLabel")
        subtitle_label.setWordWrap(True)
        title_col.addWidget(title_label)
        title_col.addWidget(subtitle_label)
        root_layout.addLayout(title_col)

        # Non-blocking dimension mismatch warning banner
        self._dimension_warning_label: QLabel = QLabel("", self)
        self._dimension_warning_label.setObjectName("warningLabel")
        self._dimension_warning_label.setTextFormat(Qt.TextFormat.PlainText)
        self._dimension_warning_label.setWordWrap(True)
        self._dimension_warning_label.setVisible(False)
        root_layout.addWidget(self._dimension_warning_label)

        # Inline status / error feedback label
        self._feedback_label: QLabel = QLabel("", self)
        self._feedback_label.setObjectName("statusFeedbackLabel")
        self._feedback_label.setTextFormat(Qt.TextFormat.PlainText)
        self._feedback_label.setWordWrap(True)
        self._feedback_label.setVisible(False)
        root_layout.addWidget(self._feedback_label)

        # 2x5 slot grid (Slots 1-5 on row 0, Slots 6-10 on row 1)
        grid_layout: QGridLayout = QGridLayout()
        grid_layout.setContentsMargins(0, 0, 0, 0)
        grid_layout.setHorizontalSpacing(8)
        grid_layout.setVerticalSpacing(8)

        for slot in range(1, PRESET_SLOT_COUNT + 1):
            card = _PresetSlotCard(slot, self, self)
            self._slot_cards[slot] = card
            row: int = (slot - 1) // 5
            col: int = (slot - 1) % 5
            grid_layout.addWidget(card, row, col)
            grid_layout.setColumnStretch(col, 1)

        root_layout.addLayout(grid_layout, 1)

        # Footer showing storage location + Close button
        footer_row: QHBoxLayout = QHBoxLayout()
        footer_row.setContentsMargins(2, 0, 2, 0)
        footer_row.setSpacing(10)

        storage_text: str = (
            str(self._preset_manager.presets_dir)
            if self._preset_manager.presets_dir is not None
            else "Unavailable (memory-only mode)"
        )
        self._storage_path_label: QLabel = QLabel(
            f"Presets folder: {storage_text}",
            self,
        )
        self._storage_path_label.setObjectName("mutedLabel")
        self._storage_path_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )

        self._close_button: QPushButton = QPushButton("Close", self)
        self._close_button.setObjectName("secondaryButton")
        self._close_button.setAccessibleName("Close Presets Panel")
        self._close_button.clicked.connect(self.close)

        footer_row.addWidget(self._storage_path_label, 1)
        footer_row.addWidget(self._close_button)
        root_layout.addLayout(footer_row)

        self._preset_manager.slots_changed.connect(self.refresh_slots)
        self.apply_theme(palette)

    @property
    def current_palette(self) -> ThemePalette:
        return self._current_palette

    @property
    def slot_cards(self) -> dict[int, _PresetSlotCard]:
        return dict(self._slot_cards)

    @property
    def dimension_warning_label(self) -> QLabel:
        return self._dimension_warning_label

    @property
    def feedback_label(self) -> QLabel:
        return self._feedback_label

    @property
    def close_button(self) -> QPushButton:
        return self._close_button

    @property
    def storage_path_label(self) -> QLabel:
        return self._storage_path_label

    def apply_theme(self, palette: ThemePalette) -> None:
        """Apply ``palette`` to the panel and regenerate cached vector thumbnails."""
        self._current_palette = palette
        self.setStyleSheet(build_dialog_stylesheet(palette))
        self.refresh_slots()

    def refresh_slots(self) -> None:
        """Refresh all 10 slot cards from ``PresetManager``'s in-memory cache."""
        summaries: tuple[PresetSlotSummary, ...] = self._preset_manager.list_summaries()
        for summary in summaries:
            card: _PresetSlotCard = self._slot_cards[summary.slot]
            pixmap = self._preset_manager.get_thumbnail(
                summary.slot,
                palette=self._current_palette,
                size=QSize(160, 90),
            )
            card.update_summary(summary, pixmap)

    def notify_preset_loaded(self, preset: Preset) -> None:
        """Show a non-blocking warning if ``preset.canvas_reference`` differs from current."""
        if self._get_canvas_reference is None:
            self._dimension_warning_label.setVisible(False)
            return
        current: CanvasReference = self._get_canvas_reference()
        saved: CanvasReference = preset.canvas_reference
        if saved.width != current.width or saved.height != current.height:
            self._dimension_warning_label.setText(
                f'Loaded "{preset.name}" saved at {saved.width}×{saved.height}, '
                f"which differs from the current canvas ({current.width}×{current.height}). "
                "Coordinates were loaded 1:1 to preserve measurement accuracy."
            )
            self._dimension_warning_label.setVisible(True)
        else:
            self._dimension_warning_label.setText("")
            self._dimension_warning_label.setVisible(False)

    def _show_feedback(self, message: str, *, is_error: bool = False) -> None:
        self._feedback_label.setObjectName(
            "warningLabel" if is_error else "statusFeedbackLabel"
        )
        self._feedback_label.setText(message)
        self._feedback_label.setVisible(True)
        style = self._feedback_label.style()
        if style is not None:
            style.unpolish(self._feedback_label)
            style.polish(self._feedback_label)

    def _capture_current_preset(self, name: str) -> Preset | None:
        if self._get_canvas_snapshot is None:
            self._show_feedback(
                "Canvas snapshot provider is unavailable.", is_error=True
            )
            return None
        strokes, canvas_ref, tool_config = self._get_canvas_snapshot()
        return build_preset_from_canvas(
            name=name,
            strokes=strokes,
            canvas_reference=canvas_ref,
            tool_config=tool_config,
        )

    def _load_slot(self, slot: int) -> None:
        try:
            preset: Preset = self._preset_manager.load_slot(slot)
        except ValueError:
            self._show_feedback(f"Slot {slot} is empty.", is_error=True)
            return
        self._show_feedback(
            f'Loaded Slot {slot}: "{preset.name}" (click toolbar Undo to revert).'
        )

    def _save_to_slot(self, slot: int, *, confirmed: bool) -> None:
        card: _PresetSlotCard = self._slot_cards[slot]
        existing: Preset | None = self._preset_manager.get_slot(slot)
        if existing is not None and not confirmed:
            card.show_overwrite_confirmation()
            return

        default_name: str = existing.name if existing is not None else f"Slot {slot}"
        preset: Preset | None = self._capture_current_preset(default_name)
        if preset is None:
            return
        try:
            saved: Preset = self._preset_manager.save_slot(slot, preset)
        except (OSError, PresetValidationError) as exc:
            self._show_feedback(f"Failed to save Slot {slot}: {exc}", is_error=True)
            return
        card.cancel_inline_states()
        self._show_feedback(
            f'Saved {len(saved.strokes)} stroke(s) to Slot {slot}: "{saved.name}".'
        )

    def _rename_slot(self, slot: int, new_name: str) -> bool:
        try:
            updated: Preset = self._preset_manager.rename_slot(slot, new_name)
        except (OSError, ValueError, PresetValidationError) as exc:
            self._show_feedback(f"Rename failed: {exc}", is_error=True)
            return False
        self._show_feedback(f'Renamed Slot {slot} to "{updated.name}".')
        return True

    def _clear_slot(self, slot: int) -> None:
        try:
            self._preset_manager.clear_slot(slot)
        except OSError as exc:
            self._show_feedback(f"Failed to clear Slot {slot}: {exc}", is_error=True)
            return
        self._show_feedback(f"Cleared Slot {slot}.")

    def _prompt_save_path(self, suggested_name: str) -> str:
        if self._on_prepare_modal_dialog is not None:
            self._on_prepare_modal_dialog()
        if self._save_file_dialog is not None:
            return self._save_file_dialog(self, suggested_name)
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "Export OSPR Preset",
            f"{suggested_name}{PRESET_FILE_EXTENSION}",
            _FILE_DIALOG_FILTER,
        )
        return selected

    def _prompt_open_path(self, slot: int) -> str:
        if self._on_prepare_modal_dialog is not None:
            self._on_prepare_modal_dialog()
        if self._open_file_dialog is not None:
            return self._open_file_dialog(self)
        selected, _ = QFileDialog.getOpenFileName(
            self,
            f"Import OSPR Preset into Slot {slot}",
            "",
            _FILE_DIALOG_FILTER,
        )
        return selected

    def _export_slot(self, slot: int) -> None:
        preset: Preset | None = self._preset_manager.get_slot(slot)
        if preset is None:
            return
        chosen: str = self._prompt_save_path(f"slot_{slot:02d}")
        if not chosen:
            return
        target: Path = ensure_preset_extension(Path(chosen))
        try:
            self._preset_manager.export_slot(slot, target)
        except (OSError, ValueError, PresetValidationError) as exc:
            self._show_feedback(f"Export failed: {exc}", is_error=True)
            return
        self._show_feedback(f"Exported Slot {slot} to {target.name}.")

    def _import_to_slot(self, slot: int, *, confirmed: bool) -> None:
        card: _PresetSlotCard = self._slot_cards[slot]
        existing: Preset | None = self._preset_manager.get_slot(slot)
        if existing is not None and not confirmed:
            card.show_overwrite_confirmation("import")
            return

        chosen: str = self._prompt_open_path(slot)
        if not chosen:
            card.cancel_inline_states()
            return
        try:
            preset: Preset = self._preset_manager.import_file(
                Path(chosen),
                target_slot=slot,
            )
        except (OSError, PresetValidationError) as exc:
            self._show_feedback(f"Import failed: {exc}", is_error=True)
            return
        card.cancel_inline_states()
        self._show_feedback(
            f'Imported "{preset.name}" into Slot {slot} ({len(preset.strokes)} strokes).'
        )

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Handle local focus-only ``1``–``9`` / ``0`` quick-load and Escape dismissal."""
        focused = self.focusWidget()
        if isinstance(focused, QLineEdit):
            if event.key() == Qt.Key.Key_Escape:
                for card in self._slot_cards.values():
                    if card.is_renaming:
                        card.cancel_inline_states()
                        event.accept()
                        return
            super().keyPressEvent(event)
            return

        if event.key() == Qt.Key.Key_Escape:
            canceled_any: bool = False
            for card in self._slot_cards.values():
                if card.is_confirming_overwrite or card.is_renaming:
                    card.cancel_inline_states()
                    canceled_any = True
            if canceled_any:
                event.accept()
                return
            super().keyPressEvent(event)
            return

        # Local focus-only slot hot-loading (1–9 -> Slots 1–9, 0 -> Slot 10); no pynput.
        if event.modifiers() == Qt.KeyboardModifier.NoModifier:
            key: int = event.key()
            slot: int | None = None
            if Qt.Key.Key_1 <= key <= Qt.Key.Key_9:
                slot = int(key - Qt.Key.Key_1) + 1
            elif key == Qt.Key.Key_0:
                slot = 10
            if slot is not None:
                self._load_slot(slot)
                event.accept()
                return

        super().keyPressEvent(event)


__all__: list[str] = [
    "PresetsPanelWindow",
]
