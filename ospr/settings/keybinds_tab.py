"""Interactive Keybinds tab for SettingsDialog (ADR 17)."""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QCloseEvent, QFocusEvent, QHideEvent, QKeyEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ospr.hotkeys.global_hotkey_listener import HotkeyBindings
from ospr.settings.keybind_codec import (
    DEFAULT_KEYBIND_TOKENS,
    HOTKEY_ACTION_LABELS,
    HOTKEY_ACTIONS,
    KeybindValidationError,
    KeyCaptureResult,
    find_conflicting_action,
    format_token_label,
    hotkey_bindings_to_tokens,
    qt_key_event_to_capture_result,
)
from ospr.settings.keybinds_info import (
    KEYBINDS_CUSTOMIZABLE_NOTE,
    KeybindGroup,
    build_keybind_groups,
)
from ospr.settings.manager import SettingsManager
from ospr.settings.models import AppSettings, KeybindSettings


class _KeyRecorderButton(QPushButton):
    """Focus-local key recorder button that traps Escape and Tab while capturing."""

    recording_started: Signal = Signal()
    recording_stopped: Signal = Signal()
    key_captured: Signal = Signal(str)
    capture_error: Signal = Signal(str)
    capture_canceled: Signal = Signal()

    def __init__(self, action: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._action: str = action
        self._is_recording: bool = False
        self._display_label: str = ""

        self.setObjectName("keyRecorderButton")
        self.setCheckable(True)
        self.setMinimumWidth(136)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip(
            "Click to record a new global hotkey (F1–F20 or Ctrl/Alt/Meta chord). "
            "Press Escape to cancel."
        )
        self.clicked.connect(self._on_clicked)

    @property
    def action(self) -> str:
        """Return the ``HotkeyBindings`` action name controlled by this recorder."""
        return self._action

    @property
    def is_recording(self) -> bool:
        """Return True while this button is actively awaiting a key press."""
        return self._is_recording

    def set_binding_label(self, label: str) -> None:
        """Update the idle button text and accessible name."""
        self._display_label = label
        if not self._is_recording:
            self.setText(label)
            action_title: str = HOTKEY_ACTION_LABELS.get(self._action, self._action)
            self.setAccessibleName(f"{action_title} shortcut {label}")

    def start_recording(self) -> None:
        """Enter active capture mode and grab local Qt focus."""
        if self._is_recording:
            return
        self._is_recording = True
        self.setChecked(True)
        self.setText("Press key… (Esc)")
        action_title: str = HOTKEY_ACTION_LABELS.get(self._action, self._action)
        self.setAccessibleName(f"Recording shortcut for {action_title}")
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        self.recording_started.emit()

    def stop_recording(self) -> None:
        """Exit active capture mode and restore the current binding label."""
        if not self._is_recording:
            if self.isChecked():
                self.setChecked(False)
            return
        self._is_recording = False
        self.setChecked(False)
        self.setText(self._display_label)
        action_title: str = HOTKEY_ACTION_LABELS.get(self._action, self._action)
        self.setAccessibleName(f"{action_title} shortcut {self._display_label}")
        self.recording_stopped.emit()

    def _on_clicked(self) -> None:
        """Toggle capture mode on click."""
        if self._is_recording:
            self.stop_recording()
            self.capture_canceled.emit()
        else:
            self.start_recording()

    def _handle_capture_key(self, event: QKeyEvent) -> None:
        """Interpret a pressed key during active recording."""
        event.accept()
        result: KeyCaptureResult = qt_key_event_to_capture_result(event)
        if result.status == "modifier_only":
            return
        if result.status == "cancel":
            self.stop_recording()
            self.capture_canceled.emit()
            return
        if result.status == "error":
            self.stop_recording()
            self.capture_error.emit(result.message)
            return
        if result.token is not None:
            self.stop_recording()
            self.key_captured.emit(result.token)

    def event(self, event: QEvent) -> bool:
        """Intercept Tab/Backtab and ShortcutOverride while actively recording."""
        if self._is_recording:
            event_type: QEvent.Type = event.type()
            if event_type == QEvent.Type.ShortcutOverride:
                event.accept()
                return True
            if event_type == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
                self._handle_capture_key(event)
                return True
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Handle direct keyPressEvent delivery during recording (including tests)."""
        if self._is_recording:
            self._handle_capture_key(event)
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        """Cancel active capture whenever focus leaves the recorder button."""
        if self._is_recording:
            self.stop_recording()
            self.capture_canceled.emit()
        super().focusOutEvent(event)


class KeybindsTab(QWidget):
    """Interactive Global Hotkeys editor plus read-only local controls reference."""

    recording_state_changed: Signal = Signal(bool)
    keybinds_changed: Signal = Signal(object)

    def __init__(
        self,
        hotkey_bindings: HotkeyBindings | None = None,
        parent: QWidget | None = None,
        *,
        settings_manager: SettingsManager | None = None,
    ) -> None:
        """Initialize the Keybinds tab.

        Args:
            hotkey_bindings: Optional initial ``HotkeyBindings``. When
                ``settings_manager`` is provided and ``hotkey_bindings`` is omitted,
                reads ``settings_manager.settings.keybinds``.
            parent: Optional parent widget.
            settings_manager: Optional shared ``SettingsManager`` for instant-apply
                persistence.
        """
        super().__init__(parent)
        self._settings_manager: SettingsManager | None = settings_manager
        if hotkey_bindings is not None:
            initial_tokens: dict[str, str] = hotkey_bindings_to_tokens(hotkey_bindings)
            self._keybind_settings: KeybindSettings = KeybindSettings.from_dict(
                initial_tokens
            )
            initial_bindings: HotkeyBindings = hotkey_bindings
        elif settings_manager is not None:
            self._keybind_settings = settings_manager.settings.keybinds
            initial_bindings = self._keybind_settings.to_hotkey_bindings()
        else:
            self._keybind_settings = KeybindSettings()
            initial_bindings = HotkeyBindings()

        self._active_recorder: _KeyRecorderButton | None = None
        self._recorder_buttons: dict[str, _KeyRecorderButton] = {}
        self._reset_action_buttons: dict[str, QPushButton] = {}
        self._groups: tuple[KeybindGroup, ...] = build_keybind_groups(initial_bindings)
        self._readonly_container: QWidget | None = None
        self._readonly_layout: QVBoxLayout | None = None

        outer_layout: QVBoxLayout = QVBoxLayout(self)
        outer_layout.setContentsMargins(12, 12, 12, 12)
        outer_layout.setSpacing(10)

        self._note_label: QLabel = QLabel(KEYBINDS_CUSTOMIZABLE_NOTE, self)
        self._note_label.setObjectName("settingsNoticeLabel")
        self._note_label.setWordWrap(True)
        outer_layout.addWidget(self._note_label)

        scroll_area: QScrollArea = QScrollArea(self)
        scroll_area.setObjectName("keybindsScrollArea")
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.Shape.NoFrame)

        content_widget: QWidget = QWidget(scroll_area)
        content_widget.setObjectName("keybindsContent")
        content_layout: QVBoxLayout = QVBoxLayout(content_widget)
        content_layout.setContentsMargins(0, 0, 6, 0)
        content_layout.setSpacing(12)

        content_layout.addWidget(self._build_global_hotkeys_card(content_widget))

        # Clearly separated read-only Canvas/Tool and Toolbar/Flyout sections
        self._readonly_container = QWidget(content_widget)
        self._readonly_container.setObjectName("keybindsContent")
        self._readonly_layout = QVBoxLayout(self._readonly_container)
        self._readonly_layout.setContentsMargins(0, 0, 0, 0)
        self._readonly_layout.setSpacing(12)
        self._rebuild_readonly_cards()
        content_layout.addWidget(self._readonly_container)

        content_layout.addStretch(1)
        scroll_area.setWidget(content_widget)
        outer_layout.addWidget(scroll_area, 1)

        if self._settings_manager is not None:
            self._settings_manager.settings_changed.connect(self._on_settings_changed)

        self._sync_controls()

    @property
    def groups(self) -> tuple[KeybindGroup, ...]:
        """Return the immutable keybind groups (Global + read-only sections)."""
        return self._groups

    @property
    def note_label(self) -> QLabel:
        """Return the informational notice banner at the top of the tab."""
        return self._note_label

    @property
    def keybind_settings(self) -> KeybindSettings:
        """Return the active immutable ``KeybindSettings`` displayed in this tab."""
        return self._keybind_settings

    @property
    def recorder_buttons(self) -> dict[str, QPushButton]:
        """Return the per-action interactive key recorder buttons."""
        return dict(self._recorder_buttons)

    @property
    def reset_action_buttons(self) -> dict[str, QPushButton]:
        """Return the per-action Reset buttons for the eight global hotkeys."""
        return dict(self._reset_action_buttons)

    @property
    def reset_keybinds_button(self) -> QPushButton:
        """Return the 'Reset Keybinds to Defaults' button."""
        return self._reset_keybinds_button

    @property
    def validation_message_label(self) -> QLabel:
        """Return the inline validation, conflict, or confirmation message label."""
        return self._validation_message_label

    @property
    def is_recording(self) -> bool:
        """Return True while any key recorder button is actively capturing."""
        return self._active_recorder is not None

    def cancel_recording(self) -> None:
        """Cancel any active recorder session so global hotkeys always resume."""
        active: _KeyRecorderButton | None = self._active_recorder
        if active is not None:
            active.stop_recording()

    def set_bindings(self, bindings: HotkeyBindings | KeybindSettings) -> None:
        """Synchronize displayed controls and read-only reference labels."""
        if isinstance(bindings, KeybindSettings):
            self._keybind_settings = bindings
            hotkey_bindings: HotkeyBindings = bindings.to_hotkey_bindings()
        else:
            tokens: dict[str, str] = hotkey_bindings_to_tokens(bindings)
            self._keybind_settings = KeybindSettings.from_dict(tokens)
            hotkey_bindings = bindings
        self._groups = build_keybind_groups(hotkey_bindings)
        self._sync_controls()
        self._rebuild_readonly_cards()

    def apply_candidate_token(self, action: str, candidate_token: str) -> bool:
        """Validate and persist a single action's new binding token immediately.

        Rejects duplicate bindings without silently stealing another action's key.
        """
        if action not in HOTKEY_ACTIONS:
            return False

        current_tokens: dict[str, str] = self._keybind_settings.as_token_dict()
        conflicting: str | None = find_conflicting_action(
            current_tokens, action, candidate_token
        )
        formatted_key: str = format_token_label(candidate_token)
        if conflicting is not None:
            conflict_label: str = HOTKEY_ACTION_LABELS[conflicting]
            self._show_message(
                f"{formatted_key} is already assigned to {conflict_label}. "
                "Choose a different key or reset the conflicting action first.",
                is_error=True,
            )
            return False

        if current_tokens[action] == candidate_token:
            self._clear_message()
            return True

        current_tokens[action] = candidate_token
        try:
            updated: KeybindSettings = KeybindSettings(**current_tokens)
        except KeybindValidationError as exc:
            self._show_message(str(exc), is_error=True)
            return False

        self._commit_keybind_settings(updated)
        action_label: str = HOTKEY_ACTION_LABELS[action]
        self._show_message(
            f"Updated {action_label} to {formatted_key}.", is_error=False
        )
        return True

    def reset_single_action(self, action: str) -> bool:
        """Reset one action back to its default (``F1``–``F8``) without stealing keys."""
        if action not in HOTKEY_ACTIONS:
            return False
        default_token: str = DEFAULT_KEYBIND_TOKENS[action]
        return self.apply_candidate_token(action, default_token)

    def reset_all_keybinds(self) -> None:
        """Reset all eight global hotkeys back to ``F1``–``F8``."""
        self.cancel_recording()
        defaults: KeybindSettings = KeybindSettings()
        self._commit_keybind_settings(defaults)
        self._show_message("Global hotkeys reset to defaults (F1–F8).", is_error=False)

    def _commit_keybind_settings(self, updated: KeybindSettings) -> None:
        """Persist ``updated`` via SettingsManager (when attached) and refresh UI."""
        self._keybind_settings = updated
        if self._settings_manager is not None:
            self._settings_manager.update(keybinds=updated)
        self._groups = build_keybind_groups(updated.to_hotkey_bindings())
        self._sync_controls()
        self._rebuild_readonly_cards()
        self.keybinds_changed.emit(updated)

    def _show_message(self, message: str, *, is_error: bool) -> None:
        """Display an inline error/conflict warning or success status message."""
        self._validation_message_label.setObjectName(
            "warningLabel" if is_error else "statusFeedbackLabel"
        )
        self._validation_message_label.setText(message)
        self._validation_message_label.setVisible(True)
        style = self._validation_message_label.style()
        if style is not None:
            style.unpolish(self._validation_message_label)
            style.polish(self._validation_message_label)

    def _clear_message(self) -> None:
        """Hide the inline feedback banner."""
        self._validation_message_label.setText("")
        self._validation_message_label.setVisible(False)

    def _on_settings_changed(self, settings: object) -> None:
        """Refresh UI when ``SettingsManager`` changes (including General Reset)."""
        if not isinstance(settings, AppSettings):
            return
        if settings.keybinds == self._keybind_settings:
            return
        self.cancel_recording()
        self._keybind_settings = settings.keybinds
        self._groups = build_keybind_groups(settings.keybinds.to_hotkey_bindings())
        self._sync_controls()
        self._rebuild_readonly_cards()

    def _on_recorder_started(self, recorder: _KeyRecorderButton) -> None:
        """Ensure only one recorder is active at a time and suspend global hotkeys."""
        previous: _KeyRecorderButton | None = self._active_recorder
        was_recording: bool = previous is not None
        # Assign before stopping previous so switching recorders never emits False.
        self._active_recorder = recorder
        if previous is not None and previous is not recorder:
            previous.stop_recording()
        self._clear_message()
        if not was_recording:
            self.recording_state_changed.emit(True)

    def _on_recorder_stopped(self, recorder: _KeyRecorderButton) -> None:
        """Resume global hotkeys when the active recorder exits capture mode."""
        if self._active_recorder is recorder:
            self._active_recorder = None
            self.recording_state_changed.emit(False)

    def _on_key_captured(self, action: str, token: str) -> None:
        """Apply a newly captured valid binding token."""
        self.apply_candidate_token(action, token)

    def _on_capture_error(self, message: str) -> None:
        """Display an inline validation message when a disallowed key is pressed."""
        self._show_message(message, is_error=True)

    def _sync_controls(self) -> None:
        """Update recorder button labels and per-action reset button states."""
        tokens: dict[str, str] = self._keybind_settings.as_token_dict()
        for action in HOTKEY_ACTIONS:
            token: str = tokens[action]
            label: str = format_token_label(token)
            recorder = self._recorder_buttons.get(action)
            if recorder is not None:
                recorder.set_binding_label(label)
            reset_btn = self._reset_action_buttons.get(action)
            if reset_btn is not None:
                reset_btn.setEnabled(token != DEFAULT_KEYBIND_TOKENS[action])
        self._reset_keybinds_button.setEnabled(
            self._keybind_settings != KeybindSettings()
        )

    def _build_global_hotkeys_card(self, parent: QWidget) -> QFrame:
        """Build the interactive Global Hotkeys card with recorders and reset controls."""
        card: QFrame = QFrame(parent)
        card.setObjectName("settingsCard")

        layout: QVBoxLayout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        top_row: QHBoxLayout = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(10)

        header_col: QVBoxLayout = QVBoxLayout()
        header_col.setContentsMargins(0, 0, 0, 0)
        header_col.setSpacing(2)

        header: QLabel = QLabel("Global Hotkeys (Customizable)", card)
        header.setObjectName("sectionTitleLabel")
        header_col.addWidget(header)

        desc: QLabel = QLabel(
            "System-wide keys matched statelessly via pynput; all other keystrokes "
            "are ignored immediately. Allowed: F1–F20 or Ctrl/Alt/Meta chords.",
            card,
        )
        desc.setObjectName("mutedLabel")
        desc.setWordWrap(True)
        header_col.addWidget(desc)
        top_row.addLayout(header_col, 1)

        self._reset_keybinds_button: QPushButton = QPushButton(
            "Reset Keybinds to Defaults",
            card,
        )
        self._reset_keybinds_button.setObjectName("secondaryButton")
        self._reset_keybinds_button.setAccessibleName("Reset Keybinds to Defaults")
        self._reset_keybinds_button.setToolTip(
            "Restore all eight global hotkeys back to F1–F8 without affecting presets "
            "or Undo/Redo history"
        )
        self._reset_keybinds_button.clicked.connect(self.reset_all_keybinds)
        top_row.addWidget(self._reset_keybinds_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top_row)

        self._validation_message_label: QLabel = QLabel("", card)
        self._validation_message_label.setObjectName("warningLabel")
        self._validation_message_label.setWordWrap(True)
        self._validation_message_label.setVisible(False)
        layout.addWidget(self._validation_message_label)

        divider: QFrame = QFrame(card)
        divider.setObjectName("settingsDivider")
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setFixedHeight(1)
        layout.addWidget(divider)

        header_row: QHBoxLayout = QHBoxLayout()
        header_row.setContentsMargins(0, 2, 0, 2)
        header_row.setSpacing(12)

        col_action: QLabel = QLabel("Action", card)
        col_action.setObjectName("tableHeaderLabel")
        col_action.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )
        col_key: QLabel = QLabel("Binding", card)
        col_key.setObjectName("tableHeaderLabel")
        col_key.setFixedWidth(140)
        col_reset: QLabel = QLabel("Reset", card)
        col_reset.setObjectName("tableHeaderLabel")
        col_reset.setFixedWidth(68)
        col_reset.setAlignment(Qt.AlignmentFlag.AlignCenter)

        header_row.addWidget(col_action, 1)
        header_row.addWidget(col_key)
        header_row.addWidget(col_reset)
        layout.addLayout(header_row)

        global_entries = self._groups[0].entries
        for index, action in enumerate(HOTKEY_ACTIONS):
            row_layout: QHBoxLayout = QHBoxLayout()
            row_layout.setContentsMargins(0, 2, 0, 2)
            row_layout.setSpacing(12)

            label_col: QVBoxLayout = QVBoxLayout()
            label_col.setContentsMargins(0, 0, 0, 0)
            label_col.setSpacing(1)

            action_title: QLabel = QLabel(HOTKEY_ACTION_LABELS[action], card)
            action_title.setObjectName("keybindScopeLabel")
            action_desc: QLabel = QLabel(global_entries[index].action, card)
            action_desc.setObjectName("mutedLabel")
            action_desc.setWordWrap(True)
            label_col.addWidget(action_title)
            label_col.addWidget(action_desc)

            recorder = _KeyRecorderButton(action, card)
            recorder.setFixedWidth(140)
            recorder.recording_started.connect(
                lambda r=recorder: self._on_recorder_started(r)
            )
            recorder.recording_stopped.connect(
                lambda r=recorder: self._on_recorder_stopped(r)
            )
            recorder.key_captured.connect(
                lambda token, act=action: self._on_key_captured(act, token)
            )
            recorder.capture_error.connect(self._on_capture_error)
            self._recorder_buttons[action] = recorder

            default_label: str = format_token_label(DEFAULT_KEYBIND_TOKENS[action])
            reset_btn: QPushButton = QPushButton("Reset", card)
            reset_btn.setObjectName("secondaryButton")
            reset_btn.setFixedWidth(68)
            reset_btn.setAccessibleName(
                f"Reset {HOTKEY_ACTION_LABELS[action]} to {default_label}"
            )
            reset_btn.setToolTip(f"Reset to {default_label}")
            reset_btn.clicked.connect(
                lambda _checked=False, act=action: self.reset_single_action(act)
            )
            self._reset_action_buttons[action] = reset_btn

            row_layout.addLayout(label_col, 1)
            row_layout.addWidget(recorder, 0, Qt.AlignmentFlag.AlignVCenter)
            row_layout.addWidget(reset_btn, 0, Qt.AlignmentFlag.AlignVCenter)
            layout.addLayout(row_layout)

        return card

    def _rebuild_readonly_cards(self) -> None:
        """Rebuild the read-only Canvas/Tool and Toolbar/Flyout reference cards."""
        if self._readonly_layout is None or self._readonly_container is None:
            return
        while self._readonly_layout.count():
            item = self._readonly_layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()

        for group in self._groups[1:]:
            self._readonly_layout.addWidget(
                self._build_readonly_group_card(group, self._readonly_container)
            )

    @staticmethod
    def _build_readonly_group_card(group: KeybindGroup, parent: QWidget) -> QFrame:
        """Render a single read-only reference card for local modifiers/controls."""
        card: QFrame = QFrame(parent)
        card.setObjectName("settingsCard")

        layout: QVBoxLayout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        header: QLabel = QLabel(f"{group.title} (Read-Only)", card)
        header.setObjectName("sectionTitleLabel")
        layout.addWidget(header)

        desc: QLabel = QLabel(group.description, card)
        desc.setObjectName("mutedLabel")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        divider: QFrame = QFrame(card)
        divider.setObjectName("settingsDivider")
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setFixedHeight(1)
        layout.addWidget(divider)

        header_row: QHBoxLayout = QHBoxLayout()
        header_row.setContentsMargins(0, 2, 0, 2)
        header_row.setSpacing(12)

        col_key: QLabel = QLabel("Key / Control", card)
        col_key.setObjectName("tableHeaderLabel")
        col_key.setFixedWidth(148)
        col_scope: QLabel = QLabel("Scope", card)
        col_scope.setObjectName("tableHeaderLabel")
        col_scope.setFixedWidth(156)
        col_action: QLabel = QLabel("Action", card)
        col_action.setObjectName("tableHeaderLabel")
        col_action.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )

        header_row.addWidget(col_key)
        header_row.addWidget(col_scope)
        header_row.addWidget(col_action, 1)
        layout.addLayout(header_row)

        for entry in group.entries:
            row_layout: QHBoxLayout = QHBoxLayout()
            row_layout.setContentsMargins(0, 2, 0, 2)
            row_layout.setSpacing(12)

            badge_container: QWidget = QWidget(card)
            badge_container.setFixedWidth(148)
            badge_box: QHBoxLayout = QHBoxLayout(badge_container)
            badge_box.setContentsMargins(0, 0, 0, 0)
            badge_box.setSpacing(0)

            key_badge: QLabel = QLabel(entry.shortcut, badge_container)
            key_badge.setObjectName("keybindBadge")
            key_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            key_badge.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )
            badge_box.addWidget(key_badge, 0, Qt.AlignmentFlag.AlignLeft)
            badge_box.addStretch(1)

            scope_label: QLabel = QLabel(entry.scope, card)
            scope_label.setObjectName("keybindScopeLabel")
            scope_label.setFixedWidth(156)
            scope_label.setWordWrap(True)
            scope_label.setAlignment(
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )
            scope_label.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )

            action_label: QLabel = QLabel(entry.action, card)
            action_label.setObjectName("keybindActionLabel")
            action_label.setWordWrap(True)
            action_label.setSizePolicy(
                QSizePolicy.Policy.Expanding,
                QSizePolicy.Policy.Preferred,
            )
            action_label.setAlignment(
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )
            action_label.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )

            row_layout.addWidget(badge_container, 0, Qt.AlignmentFlag.AlignTop)
            row_layout.addWidget(scope_label, 0, Qt.AlignmentFlag.AlignTop)
            row_layout.addWidget(action_label, 1)
            layout.addLayout(row_layout)

        return card

    def hideEvent(self, event: QHideEvent) -> None:
        """Guarantee capture stops if the Keybinds tab is hidden."""
        self.cancel_recording()
        super().hideEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Guarantee capture stops when the Keybinds tab closes."""
        self.cancel_recording()
        super().closeEvent(event)
