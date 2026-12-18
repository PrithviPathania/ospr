# ADR 5: Settings dialog and persistent configuration foundation

**Project-local forces.** OSPR currently has no settings UI, no configuration package, and no persistence layer. `FloatingToolbarWindow` (`ospr/toolbar/floating_toolbar_window.py`) exposes only seven buttons (four tool toggles and three history/canvas actions), and every visual and behavioral parameter is hardcoded across `floating_toolbar_window.py`, `screen_drawing_overlay_window.py`, `ruler_tool.py`, and `eraser_tool.py`. Four planned features—About/License/PIPA ([ADR 6](0006-about-license-deployment-and-pipa.md)), Dark/Light mode toggle ([ADR 7](0007-dark-and-light-mode-toggle.md)), Toolbar size ([ADR 8](0008-configurable-toolbar-size.md)), and Version/Build display ([ADR 9](0009-version-and-build-display.md))—plus optional persistence for default eraser radius ([ADR 4](0004-partial-stroke-section-eraser.md)) and the shared storage directory for preset slots ([ADR 1](0001-canvas-presets-and-slots.md)), all require a single entry point, a dialog container, and a shared persistence mechanism.

**Technological and security forces.** `OsprApplication.__init__` (`ospr/app.py`) calls `setApplicationName("OSPR")` and `setApplicationDisplayName("OSPR")`, leaving `organizationName` unset. `SECURITY_REVIEW.md` currently verifies zero file I/O, zero `QSettings`, zero `winreg` (Windows Registry) access, zero `pickle`/`eval`/`exec`, and zero network calls. On Windows, `QSettings` defaults to writing into the Windows Registry (`HKCU`), whereas on Linux it writes INI files and on macOS it writes `.plist` files—making it harder for users to inspect, back up, or completely delete their local data as expected for privacy transparency ([ADR 6](0006-about-license-deployment-and-pipa.md)). Additionally, because `ScreenDrawingOverlayWindow` covers the full virtual desktop with `WindowStaysOnTopHint` and intercepts clicks via `QColor(0, 0, 0, 1)` while in `OverlayMode.INTERACTIVE`, opening a settings dialog without returning the overlay to `OverlayMode.STANDBY` would risk blocking pointer input to the dialog.

**Cost and maintenance forces.** Defining one small `ospr/settings/` package now prevents ADRs 1, 6, 7, 8, and 9 from inventing inconsistent config files, duplicate storage paths, or ad-hoc popups. Using Python's standard library (`json`, `pathlib`, `dataclasses`) alongside `PySide6.QtCore.QStandardPaths` keeps `requirements.txt` unchanged (`PySide6==6.12.0`, `pynput==1.8.2`).

## Decision

We will create a new `ospr/settings/` package providing an immutable typed settings model, a safe JSON persistence store, a reactive `QObject` manager, and a modeless single-instance `SettingsDialog` opened from `FloatingToolbarWindow`.

1. **Standardize a single per-user config root.** We will provide a shared helper `get_user_config_dir() -> Path` in `ospr/settings/` (also reused by `ospr/presets/` in [ADR 1](0001-canvas-presets-and-slots.md)) backed by `QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppConfigLocation)`. We will keep `QApplication.organizationName` unset (matching `ospr/app.py` today) so Qt resolves directly to `<config_root>/OSPR/` instead of a redundant `<config_root>/OSPR/OSPR/` directory. All local OSPR user files will live strictly inside this single directory:
   - `settings.json` (application preferences).
   - `presets/slot_01.ospr.json` – `slot_10.ospr.json` ([ADR 1](0001-canvas-presets-and-slots.md)).

   We will create this directory **lazily** on the first explicit save (not merely when opening the app or running tests), and `SettingsStore` will accept an explicit `config_path: Path | None` override so headless and GUI tests run against `tmp_path` without touching the developer's real config directory.

2. **Define a typed, versioned `AppSettings` dataclass and atomic `SettingsStore`.** We will store preferences in an immutable `@dataclass(frozen=True, slots=True)` `AppSettings` containing:
   - `schema_version: int = 1`
   - `theme: ThemeMode = ThemeMode.DARK` ([ADR 7](0007-dark-and-light-mode-toggle.md))
   - `toolbar_size: ToolbarSize = ToolbarSize.MEDIUM` ([ADR 8](0008-configurable-toolbar-size.md))
   - *(Extensible for future fields such as `eraser_radius: float = 18.0` and `section_eraser_radius: float = 12.0` from [ADR 4](0004-partial-stroke-section-eraser.md).)*

   `SettingsStore.load()` will read UTF-8 JSON (enforcing a strict size cap, e.g., 256 KiB), ignore unknown keys for forward compatibility, validate each field's type and allowed range/enum value, and fall back gracefully to `AppSettings()` defaults for any missing or invalid field (or corrupt/unreadable file, optionally preserving a single `settings.json.bak` copy when JSON parsing fails, without crashing startup). `SettingsStore.save()` will serialize with `json.dumps(..., indent=2, sort_keys=True)` and write atomically via a temporary file in the same directory followed by `Path.replace()`. We will never use `QSettings`, `winreg`, `pickle`, `marshal`, `yaml`, `eval`, or `exec`.

3. **Coordinate live updates via `SettingsManager`.** We will add `SettingsManager(QObject)` wrapping `SettingsStore` and the current `AppSettings` instance. It will expose a read-only `settings` property, `update(**changes) -> AppSettings` (constructing a validated replacement via `dataclasses.replace`, persisting only when a value actually changed, and emitting `settings_changed = Signal(object)`), and `reset_to_defaults() -> AppSettings` (restoring `AppSettings()` defaults **without** deleting the user's 10 preset slots). `OsprApplication.__init__` will accept an optional `settings_manager: SettingsManager | None = None` (matching the existing `hotkey_listener` dependency-injection pattern) and apply initial loaded settings to `FloatingToolbarWindow`, `RulerTool`, and `SettingsDialog` during startup. Changing settings will **not** be pushed onto `UndoRedoHistory` (which exclusively tracks canvas stroke mutations).

4. **Add a Settings entry point on `FloatingToolbarWindow` and a tabbed, modeless `SettingsDialog`.**
   - On `FloatingToolbarWindow`, we will add a non-checkable `settings_button` (e.g., `⚙` or matching icon asset, tooltip `"Settings"`, exposed as a `@property`) and a `settings_requested: Signal = Signal()` placed in the bottom utility group below a second `QFrame.HLine` separator (alongside `presets_button` from [ADR 1](0001-canvas-presets-and-slots.md)). We will **not** add a global hotkey in `GlobalHotkeyListener`.
   - When `settings_requested` fires, `OsprApplication` will first call `self._floating_toolbar_window.select_tool(None)` so `ScreenDrawingOverlayWindow` transitions to `OverlayMode.STANDBY` (click-through, canceling active gestures/previews) and cannot intercept clicks meant for the dialog.
   - `SettingsDialog(QDialog)` will be lazily instantiated and reused as a **single modeless instance** (calling `show()`, `raise_()`, and `activateWindow()` if already open, instead of stacking duplicate dialogs) with `Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint` (so it stays above the overlay even while visible in Standby). It will use a `QTabWidget` with two initial tabs:
     - **Appearance** (or **General**): hosts the Dark/Light mode toggle ([ADR 7](0007-dark-and-light-mode-toggle.md)), Toolbar Size control ([ADR 8](0008-configurable-toolbar-size.md)), and a `"Reset to Defaults"` button (with space for future controls such as eraser radii).
     - **About**: hosts the About/License/Deployment/PIPA panel ([ADR 6](0006-about-license-deployment-and-pipa.md)) and Version/Build display ([ADR 9](0009-version-and-build-display.md)).
   - A compact footer at the bottom of `SettingsDialog` will display the concise version string ([ADR 9](0009-version-and-build-display.md)) on the left and a `Close` button on the right. Every preference change applies and persists immediately (instant-apply, no separate `Apply` button). `SettingsDialog` itself will subscribe to `settings_changed` to stay synchronized with theme changes and resets.
   - `OsprApplication` will close `SettingsDialog` cleanly on `aboutToQuit`. If the user reactivates a drawing tool (via the toolbar or `F1`/`F2`/`F4`) while `SettingsDialog` is open, `OsprApplication` will hide `SettingsDialog` when `ScreenDrawingOverlayWindow` transitions to `OverlayMode.INTERACTIVE` so the dialog neither overlaps the drawing canvas nor gets blocked behind the interactive overlay.
   - Export public classes from `ospr/settings/__init__.py` via `__all__`, following the convention of `ospr/history/`, `ospr/models/`, `ospr/tools/`, and `ospr/hotkeys/`.

## Rationale

- **JSON in `AppConfigLocation` vs. `QSettings` (rejected).** `QSettings` uses the Windows Registry by default (conflicting with `SECURITY_REVIEW.md`'s no-`winreg` posture) and diverges in format across OSes (registry vs. `.plist` vs. INI). A single `settings.json` file alongside `presets/` in `<config_root>/OSPR/` is cross-platform, human-readable, auditable, easy to back up, and lets users erase all local OSPR data by deleting one folder (directly supporting PIPA transparency in [ADR 6](0006-about-license-deployment-and-pipa.md)).
- **Modeless instant-apply dialog vs. modal `exec()` dialog with OK/Cancel (rejected).** A modal dialog blocks moving or inspecting `FloatingToolbarWindow` while adjusting Dark/Light mode ([ADR 7](0007-dark-and-light-mode-toggle.md)) or Toolbar Size ([ADR 8](0008-configurable-toolbar-size.md)). A modeless, instant-apply dialog lets users watch the floating toolbar update live behind/beside the dialog (with a `"Reset to Defaults"` button for instant recovery), while hiding it on `INTERACTIVE` entry prevents the overlay from shadowing it.
- **Tabbed `QDialog` vs. an inline flyout menu attached to the toolbar (rejected).** A compact flyout menu cannot comfortably display a 674-line scrollable GPLv3 license viewer, third-party notices, deployment requirements, and a PIPA privacy notice ([ADR 6](0006-about-license-deployment-and-pipa.md)). A standard `QDialog` with `QTabWidget` keeps the floating toolbar minimal while giving settings and legal notices proper readable space.
- **Rejected alternative: Writing `settings.json` next to `run.py` / the executable (portable mode).** Installed packages (e.g., under `site-packages`, `C:\Program Files`, or `/Applications`) are frequently read-only for standard users and shared across user accounts. Standard per-user `AppConfigLocation` respects OS permissions and multi-user isolation.
- **Assumptions, constraints, and requirements.**
  - Assumes no `QWebEngineView` or network calls are ever embedded inside `SettingsDialog` (preserves `SECURITY_REVIEW.md`'s offline guarantee).
  - Assumes `SECURITY_REVIEW.md` and `README.md` are updated to document `settings.json`, its exact location, and the atomic-write behavior.
  - Note on `QStandardPaths` in tests: because `OsprApplication` and `SettingsStore` support dependency-injected `Path` / `SettingsManager`, `tests/test_ospr.py` and `tests/test_headless.py` must pass an isolated temporary directory (e.g., `tempfile.TemporaryDirectory()` / `tmp_path`) so tests never mutate a user's real `settings.json`.
  - If `QStandardPaths.writableLocation(AppConfigLocation)` returns an empty string (rare headless/misconfigured container), `SettingsStore` will operate in memory-only mode with defaults and fail safely without raising an unhandled exception.

## Status

Proposed

## Consequences

- **Positive:**
  - Establishes a single, cohesive, extensible foundation for ADRs 1, 6, 7, 8, and 9 with zero new third-party dependencies.
  - Keeps all user data in one transparent, user-deletable folder without touching the Windows Registry or executing arbitrary deserialization.
  - Live instant-apply updates give immediate visual feedback for theme and toolbar-size changes without restarting OSPR.
- **Negative / Trade-offs:**
  - **Relaxation of the zero-file-I/O invariant:** Alongside [ADR 1](0001-canvas-presets-and-slots.md), OSPR now performs bounded local JSON reads/writes; `SECURITY_REVIEW.md` and the PIPA notice ([ADR 6](0006-about-license-deployment-and-pipa.md)) must reflect this accurately.
  - **Toolbar height growth:** Adding `settings_button` (plus the second horizontal separator) increases `FloatingToolbarWindow` height (mitigated by [ADR 8](0008-configurable-toolbar-size.md)).
  - **Test isolation requirement:** Existing tests in `tests/test_ospr.py` that instantiate `OsprApplication()` directly should pass an isolated `SettingsManager` (or avoid saving) so developer local `settings.json` cannot skew test defaults.
- **Neutral / Follow-up:**
  - `OsprApplication` gains `settings_manager` injection/property and lazy `SettingsDialog` management; `FloatingToolbarWindow` gains `settings_button` and `settings_requested`.
  - `ospr/settings/` cleanly absorbs future settings (such as eraser radii, pen colors/widths, or startup toolbar position) without changing the dialog architecture or storage format.
