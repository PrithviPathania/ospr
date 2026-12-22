"""Read-only Keybinds reference tab for SettingsDialog."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ospr.hotkeys.global_hotkey_listener import HotkeyBindings
from ospr.settings.keybinds_info import (
    KEYBINDS_READ_ONLY_NOTE,
    KeybindGroup,
    build_keybind_groups,
)


class KeybindsTab(QWidget):
    """Scrollable, read-only reference of every implemented OSPR keybind and control."""

    def __init__(
        self,
        hotkey_bindings: HotkeyBindings | None = None,
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the Keybinds reference tab.

        Args:
            hotkey_bindings: Optional ``HotkeyBindings`` used to label global hotkeys.
            parent: Optional parent widget.
        """
        super().__init__(parent)
        self._groups: tuple[KeybindGroup, ...] = build_keybind_groups(hotkey_bindings)

        outer_layout: QVBoxLayout = QVBoxLayout(self)
        outer_layout.setContentsMargins(12, 12, 12, 12)
        outer_layout.setSpacing(10)

        self._note_label: QLabel = QLabel(KEYBINDS_READ_ONLY_NOTE, self)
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

        for group in self._groups:
            content_layout.addWidget(self._build_group_card(group, content_widget))

        content_layout.addStretch(1)
        scroll_area.setWidget(content_widget)
        outer_layout.addWidget(scroll_area, 1)

    @property
    def groups(self) -> tuple[KeybindGroup, ...]:
        """Return the immutable keybind groups displayed in this tab."""
        return self._groups

    @property
    def note_label(self) -> QLabel:
        """Return the read-only informational note label at the top of the tab."""
        return self._note_label

    @staticmethod
    def _build_group_card(group: KeybindGroup, parent: QWidget) -> QFrame:
        """Render a single categorized card of keybind rows."""
        card: QFrame = QFrame(parent)
        card.setObjectName("settingsCard")

        layout: QVBoxLayout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        header: QLabel = QLabel(group.title, card)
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
