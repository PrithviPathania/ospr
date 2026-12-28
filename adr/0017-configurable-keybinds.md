# ADR 17: User-configurable global hotkeys and tool keybinds

**Project-local forces.** `GlobalHotkeyListener` (`ospr/hotkeys/global_hotkey_listener.py`) already accepts an immutable `HotkeyBindings` dataclass defining the eight global actions (`toggle_drawing=F1`, `toggle_ruler=F2`, `clear_all=F3`, `toggle_crosshair=F4`, `toggle_hide_all=F5`, `toggle_hide_pen=F6`, `toggle_hide_ruler=F7`, `toggle_hide_crosshair=F8`) and validates uniqueness in `__post_init__`. Meanwhile, `SettingsDialog` ([ADR 5](0005-settings-dialog-and-persistence.md)) now provides a persisted `settings.json` store and a dedicated **Keybinds** tab (`ospr/settings/keybinds_tab.py`) that displays a read-only reference of every global hotkey, canvas modifier, and mouse/wheel control. However, end users cannot customize any binding through the UI: `F1`–`F8` frequently collide with IDE debugging shortcuts (`F5` Run, `F8` Step Over), browser developer tools, game overlays, or macOS media/brightness function rows.

**Technological and security forces.**
1. **Strict anti-keylogging boundary (`SECURITY_REVIEW.md` & [ADR 6](0006-about-license-deployment-and-pipa.md)):** OSPR's privacy posture guarantees that `GlobalHotkeyListener` compares OS key events strictly against a small, bounded set of configured bindings and discards all other keystrokes immediately without storing, buffering, caching, or logging them. Allowing arbitrary bare printable keys (e.g., `a`, `space`, `enter`) as global hotkeys would both break normal typing in every underlying app and broaden OS key inspection unnecessarily.
2. **Thread safety and live rebinding:** `GlobalHotkeyListener._handle_key_press()` executes on a background daemon thread managed by `pynput`, while `SettingsDialog` runs on the Qt main thread. Rebinding a hotkey at runtime must swap bindings atomically without race conditions, crashes, or requiring a full application restart.
3. **Self-triggering during recording:** If a user clicks a keybind field inside `SettingsDialog` to record `F2` while `GlobalHotkeyListener` is active, pressing `F2` would immediately toggle Ruler mode, transition `ScreenDrawingOverlayWindow` to `OverlayMode.INTERACTIVE`, and auto-hide `SettingsDialog` ([ADR 5](0005-settings-dialog-and-persistence.md)) before the recorder receives the key!
4. **Cross-platform serialization:** `pynput.keyboard.Key` enum values and Qt `Qt.Key` codes differ across platforms (e.g., macOS `⌘`/`Ctrl` mapping, X11 vs. Win32 virtual keys). Persisting portable string identifiers (such as `"f1"`–`"f12"`, `"ctrl+alt+d"`) in `settings.json` requires a strict, deterministic allowlist mapper between Qt capture events, JSON strings, and `pynput` key tokens.
5. **Non-interference invariant:** Undo and Redo (`Ctrl+Z` / `Ctrl+Y`) remain intentionally unbound globally so OSPR never hijacks undo stacks in underlying applications.

**Cost and maintenance forces.** Extending `AppSettings` (`ospr/settings/models.py`) and upgrading the existing `KeybindsTab` (`ospr/settings/keybinds_tab.py`) reuses the atomic `SettingsStore`, `SettingsManager`, and `HotkeyBindings` infrastructure with zero new third-party dependencies (`PySide6-Essentials==6.12.0`, `pynput==1.8.2`).

## Decision

We will extend `ospr/settings/` and `GlobalHotkeyListener` to allow users to customize OSPR's eight global hotkeys directly inside the **Settings → Keybinds** tab, with atomic persistence in `settings.json`, strict allowlist and conflict validation, live thread-safe rebinding, and one-click reset to defaults.

1. **Persist portable keybind mappings inside `settings.json` (`AppSettings`).**
   - Add an immutable `KeybindSettings` dataclass (or frozen mapping field `hotkeys: HotkeyConfig`) to `AppSettings` (`ospr/settings/models.py`), serialized under a nested `"keybinds"` JSON object in `settings.json` (remaining well within the existing `256 KiB` UTF-8 cap):
     ```json
     {
       "keybinds": {
         "clear_all": "f3",
         "toggle_crosshair": "f4",
         "toggle_drawing": "f1",
         "toggle_hide_all": "f5",
         "toggle_hide_crosshair": "f8",
         "toggle_hide_pen": "f6",
         "toggle_hide_ruler": "f7",
         "toggle_ruler": "f2"
       },
       "schema_version": 1,
       "theme": "dark",
       "toolbar_size": "medium"
     }
     ```
   - Provide a pure, platform-neutral allowlist serializer/deserializer (`ospr/settings/keybind_codec.py`) mapping canonical portable tokens (initially function keys `"f1"`–`"f20"` and optionally validated modifier+key chords such as `"ctrl+shift+f1"` or `"alt+shift+d"` if chord matching is enabled in `GlobalHotkeyListener`) to `HotkeyBindings` values.
   - Maintain forward compatibility: unknown keys under `"keybinds"` are ignored, and any missing, malformed, disallowed, or colliding value falls back cleanly to its default `F1`–`F8` binding (falling back to the complete default set if partial fallback still produces a duplicate).

2. **Enforce strict validation and conflict detection before applying.**
   - **Allowlist enforcement:** Allow safe function keys (`F1`–`F20`) and (if multi-key chords are added) only chords containing at least one non-Shift modifier (`Ctrl`/`Alt`/`Meta`) paired with a supported key. Strictly reject bare printable keys (`A`–`Z`, `0`–`9`, punctuation), bare `Space`, `Tab`, `Enter`, `Backspace`, `Delete`, `Escape` (reserved for cancel/dismiss), OS-reserved shortcuts (e.g., `Alt+F4`, `Cmd+Q`, `Ctrl+Alt+Delete`), and `Ctrl+Z` / `Ctrl+Y` (preserving the button-only Undo/Redo contract).
   - **Uniqueness & conflict detection:** Validate that all eight global actions hold distinct bindings before persisting (matching `HotkeyBindings.__post_init__`). When a user attempts to bind a key already assigned to another OSPR action, reject the save and display an inline conflict message naming the conflicting action (optionally offering an explicit `"Swap"` confirmation in a follow-up, never silently stealing another binding).
   - **Tooltips & flyout label synchronization:** Keep `FloatingToolbarWindow` tooltips and `ToolContextPopup` labels (e.g., `"Hide Pen (F6)"`, `"All markings hidden (F5)"`) dynamically synchronized with active `HotkeyBindings` whenever bindings change.

3. **Support recording-safe UI capture and live rebinding in `GlobalHotkeyListener`.**
   - **Global listener pause during capture:** Add `set_suspended(suspended: bool)` (guarded by `self._lock`) on `GlobalHotkeyListener`. While a key-recorder button in `KeybindsTab` is actively listening for a new key press, `SettingsDialog` temporarily suspends global hotkey dispatch so pressing `F1`–`F8` is captured by the focused Qt widget (`keyPressEvent`) rather than activating an overlay tool or closing Settings. Always resume dispatch on capture completion, `Escape` cancel, focus loss, or dialog hide/close.
   - **Live atomic rebinding:** Add `update_bindings(bindings: HotkeyBindings) -> None` to `GlobalHotkeyListener` that atomically swaps `self._bindings` under `self._lock` (and clears any modifier state if chords are supported) without needing to tear down and recreate the background `pynput` daemon thread.
   - **Instant-apply & reset controls:** Changing a valid keybind persists immediately via `SettingsManager.update(...)`, emits `settings_changed`, updates `GlobalHotkeyListener` live, and refreshes `KeybindsTab` and toolbar labels without touching `UndoRedoHistory`. Add per-action reset buttons plus a `"Reset Keybinds to Defaults"` button in `KeybindsTab`; global `"Reset to Defaults"` in the **General** tab also resets keybinds to `F1`–`F8` without deleting saved preset slots ([ADR 1](0001-canvas-presets-and-slots.md)).
   - Keep canvas/tool local modifiers (`Shift`, `Ctrl + Scroll`, `Alt + Right-Drag`, `Escape`) clearly separated in a read-only section below customizable Global Hotkeys unless a subsequent ADR explicitly extends customization to local canvas modifiers.

4. **Maintain security, privacy, and PIPA compliance.**
   - **Zero keylogging expansion:** `GlobalHotkeyListener._handle_key_press()` must continue performing strictly stateless membership checks against the eight configured bindings (never logging, buffering, or transmitting unmatched keys). If modifier chords are introduced, track only active modifier flags (`Ctrl`/`Alt`/`Shift`/`Meta`) in a tiny bounded set cleared on key release and listener stop—never storing character sequences or typing history.
   - **Local focused capture only:** Keybind recording uses Qt's local `QWidget.keyPressEvent` exclusively while the user explicitly activates a recorder control inside `SettingsDialog`, storing only canonical key names (e.g., `"f9"`) in local `settings.json`.
   - **Documentation updates on implementation:** Update `SECURITY_REVIEW.md` and `ospr/settings/about_info.py`'s **Privacy & PIPA** text in the same PR that implements this ADR so both accurately describe user-configurable `F1`–`F20` / chord bindings stored in `settings.json`.

## Rationale

- **Persisting in `settings.json` vs. a separate `keybinds.json` file (rejected).** Keeping keybinds inside `settings.json` preserves [ADR 5](0005-settings-dialog-and-persistence.md)'s single-file preference model, atomic writes, 256 KiB cap, and unified `SettingsManager` reactive updates without introducing cross-file synchronization edge cases.
- **Allowlisting function keys / modified chords vs. allowing any key (rejected).** Binding a bare letter or `Space` globally would intercept normal typing across other desktop applications and create an unnecessary footgun. Restricting global bindings to safe function keys (or explicit modifier chords) protects usability and keeps OS input matching tightly bounded.
- **Live atomic swap (`update_bindings`) vs. requiring an app restart (rejected).** Instant-apply matches [ADR 5](0005-settings-dialog-and-persistence.md)'s modeless UX and lets users immediately verify their new hotkeys without closing annotations on screen.
- **Keeping Undo/Redo strictly unbound vs. allowing `Ctrl+Z`/`Ctrl+Y` rebinding (rejected).** Intercepting `Ctrl+Z` or `Ctrl+Y` globally would break undo in editors, browsers, and design tools whenever OSPR is running in Standby mode.
- **Assumptions, constraints, and requirements.**
  - Requires zero new third-party dependencies (`PySide6-Essentials`, `pynput`, Python stdlib only).
  - Headless unit tests must verify keybind codec round-tripping, allowlist rejection of bare printable keys and `Ctrl+Z`/`Ctrl+Y`, duplicate conflict detection, partial corrupt-JSON fallback, and `GlobalHotkeyListener.update_bindings()` / `set_suspended()` thread safety.
  - GUI tests must verify recorder capture without triggering overlay `INTERACTIVE` mode, Escape canceling capture, live toolbar tooltip/popup label updates, `"Reset Keybinds to Defaults"` preserving presets and `UndoRedoHistory`, and `SettingsDialog` remaining open while recording.

## Status

Implemented

## Consequences

- **Positive:**
  - Resolves real-world function-key collisions with IDEs, browsers, games, and macOS function keys while preserving OSPR's zero-network, zero-keylogging posture.
  - Builds directly on `HotkeyBindings`, `SettingsStore`, `SettingsManager`, and `KeybindsTab` with instant-apply UX and one-click recovery to defaults.
- **Negative / Trade-offs:**
  - Adds cross-platform Qt-to-`pynput` key-code mapping complexity (especially if multi-key modifier chords are included alongside `F1`–`F20`).
  - Dynamic tooltips and `ToolContextPopup` checkbox labels must subscribe to binding updates instead of hardcoding `"(F6)"` / `"(F7)"` / `"(F8)"` strings.
- **Neutral / Follow-up:**
  - Update `SECURITY_REVIEW.md`, `README.md`, and `ospr/settings/about_info.py` (Privacy & PIPA notice) in the PR that implements this ADR.
  - Consider a future phase for optional customizable canvas modifiers (e.g., remapping `Shift` snap or `Alt + Right-Drag`) if users request it.
