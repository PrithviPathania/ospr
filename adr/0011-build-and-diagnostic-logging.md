# ADR 11: Build-time and runtime diagnostic logging

**Project-local forces.** Inspecting `ospr/` shows **zero** uses of `logging`, `print()`, `sys.stderr`, `traceback`, or `faulthandler`. During development from a terminal (`python run.py`), unhandled Python exceptions and Qt warnings appear directly in the console. However, once OSPR is packaged as a native windowed desktop app with `console=False` on Windows and macOS ([ADR 10](0010-cd-and-deployment.md)), `stdout` and `stderr` are discarded. At the same time, OSPR relies on OS-sensitive features that fail silently or vary by host environment:
- Win32 `ctypes.windll.user32` click-through (`_apply_windows_click_through()` in `ospr/overlay/screen_drawing_overlay_window.py`, where `wintypes` is now guarded behind `if sys.platform != "win32": return False`).
- `GlobalHotkeyListener` (`ospr/hotkeys/global_hotkey_listener.py`) running a `pynput` daemon thread (affected by macOS Accessibility permission, Linux Wayland, and Windows UIPI).
- Multi-monitor topology changes (`_on_screens_changed()`), `DisplayContext` resolution ([ADR 14](0014-single-screen-crosshair-bounds.md)), and `QWindow.setTransientParent()` ([ADR 3](0003-toolbar-tool-deselection.md), already implemented in `ospr/app.py`).
- Crosshair zoom-step scaling ([ADR 2](0002-crosshair-ctrl-scroll-zoom.md), implemented via line-thickness scaling with zero screen capture).
- Local JSON persistence and validation for settings ([ADR 5](0005-settings-dialog-and-persistence.md)) and presets ([ADR 1](0001-canvas-presets-and-slots.md)), plus bundled asset loading ([ADR 6](0006-about-license-deployment-and-pipa.md); the 12 SVG assets under `ospr/assets/` are already loaded via `importlib.resources`).

Without structured diagnostic logging, users hitting a crash or silent failure in a packaged build have no actionable evidence to attach to a bug report, and maintainers cannot distinguish a permission block from a code regression.

**Technological, security, and privacy forces.**
- **Strict no-keylogging contract (`SECURITY_REVIEW.md`):** `GlobalHotkeyListener._handle_key_press()` must perform a stateless comparison against `HotkeyBindings` (`F1`–`F8`) and immediately discard all other keys without storing, buffering, caching, or logging them. Even in verbose diagnostic mode, logging raw keystrokes (or emitting logs inside `_handle_key_press()`) is unacceptable.
- **PIPA & data minimization ([ADR 6](0006-about-license-deployment-and-pipa.md)):** Raw mouse coordinates, stroke points, desktop pixel data, user-chosen preset names, full file paths (which expose OS usernames), clipboard contents, hostnames, and other windows' titles are potentially sensitive personal information. Under PIPA, OSPR must minimize any data written to disk, keep it strictly local, redact personal identifiers, disclose its storage location, and let users inspect and delete it.
- **Zero network / zero telemetry & zero new dependencies:** OSPR cannot integrate remote crash-reporting SaaS (such as Sentry or Crashpad), and adding third-party logging libraries (`loguru`, `structlog`) is unnecessary when Python's standard library provides `logging`, `logging.handlers.RotatingFileHandler`, `json`, `zipfile`, and `faulthandler` alongside `PySide6.QtCore.qInstallMessageHandler`.
- **Performance & disk hygiene:** `ScreenDrawingOverlayWindow.mouseMoveEvent()` fires continuously at high frequency; unthrottled synchronous disk logging during pointer movement would degrade frame rates and burn SSD writes. Log files should also stay bounded and avoid being created at all when OSPR runs cleanly with no warnings or errors.
- **Log injection safety:** Arbitrary Qt or OS error strings can contain newlines or control characters; single-line JSON formatting prevents forged log records.

**Cost and maintenance forces.** A thin stdlib logging module (~150–200 lines) with an allowlist-based JSON formatter, a `RedactingFilter`, and a `zipfile` export helper requires negligible maintenance, adds zero runtime dependencies, stays completely offline, and dramatically lowers the time spent reproducing cross-platform user bug reports.

**Dependencies on existing ADRs.**
- **Hard prerequisites (for Settings toggle and export UI):**
  - [ADR 5](0005-settings-dialog-and-persistence.md): Persists `diagnostic_logging_enabled: bool = False` in `AppSettings`, emits updates via `SettingsManager`, and hosts the **Diagnostics** controls inside `SettingsDialog`. *(Note: ADR 5 states all local OSPR user files live inside `AppConfigLocation`; this ADR intentionally extends that layout by placing ephemeral, rotating runtime logs in each OS's standard per-user log directory rather than mixing them into synced/backed-up config directories—on Windows both resolve to `%LOCALAPPDATA%\OSPR\`, while macOS and Linux use dedicated OS log locations.)*
  - [ADR 9](0009-version-and-build-display.md): Supplies `BuildInfo.short_label()` for startup log records and `BuildInfo.detailed_text()` for `system-info.txt` inside exported support bundles.
  - [ADR 10](0010-cd-and-deployment.md): Builds on the existing `.github/workflows/ci.yml` / `test-suite.yml` / `setup-ospr` CI pipeline, archives build-time CI logs in future `release.yml`, and introduces `console=False` frozen builds that motivate runtime logging.
- **Integration dependencies:**
  - [ADR 6](0006-about-license-deployment-and-pipa.md): **About → Privacy & PIPA** must be updated to disclose the local runtime log directory (alongside `AppConfigLocation`), retention limits, redaction policy, opt-in verbose mode, and manual export/delete controls.
  - [ADR 1](0001-canvas-presets-and-slots.md): Log preset validation/I/O failures with redacted paths/names only (never stroke data or preset names), and reuse the overlay-to-`STANDBY` guarantee before opening `QFileDialog` to export logs.
  - [ADR 2](0002-crosshair-ctrl-scroll-zoom.md) *(Implemented)* & [ADR 14](0014-single-screen-crosshair-bounds.md) *(Implemented)*: Optional `DEBUG`-level logging for zoom-step transitions or display-context fallback events, never logging cursor coordinates or screen contents.
  - [ADR 3](0003-toolbar-tool-deselection.md) *(Implemented)*: Log unexpected `setTransientParent()` platform failures once if they occur, never logging individual click coordinates.

## Decision

We conclude that **lightweight, structured, strictly offline logging is warranted** for both build time and runtime—**always on** for CI builds, and **minimal-by-default (`WARNING`+, lazy file creation) with an opt-in verbose diagnostic mode (`DEBUG`)** at runtime, with zero remote telemetry.

1. **Standardize structured build-time and CI logging.**
   - Build scripts (`scripts/generate_build_info.py`) and `.github/workflows/release.yml` ([ADR 10](0010-cd-and-deployment.md)) will emit clear timestamped, structured logs to CI stdout and archive a per-platform `build-logs-<os>.zip` workflow artifact (retained e.g. 14–30 days on routine runs, 90 days on release runs; **never** attached to end-user GitHub Releases).
   - Each `build-logs-<os>.zip` will contain the exact `pip freeze` output, resolved `BuildInfo` metadata, PyInstaller's `--log-level=INFO` output and `warn-ospr.txt` (missing-module report), smoke-test transcripts, and (on macOS Phase 1) the `xcrun notarytool log` JSON output.
   - CI scripts must never print secrets, certificates, or full environment dumps, relying on GitHub Actions secret masking as defense in depth.

2. **Add a stdlib runtime logging module (`ospr/diagnostics/`) emitting single-line JSON.**
   - We will create `ospr/diagnostics/` (`logging_setup.py`, `log_exporter.py`, `__init__.py`) built strictly on Python's standard library (`logging`, `logging.handlers.RotatingFileHandler`, `json`, `re`, `zipfile`, `faulthandler`, `pathlib`, `sys`, `threading`, `secrets`) and `PySide6.QtCore.qInstallMessageHandler`.
   - We will configure exclusively the `logging.getLogger("ospr")` hierarchy (`propagate = False`) so third-party libraries do not spam the log.
   - Every log record will be formatted as a single-line UTF-8 **JSON Lines** object containing: `ts` (ISO-8601 UTC with milliseconds), `session` (short random 8-hex-char per-launch token from `secrets.token_hex(4)`—never a persistent device ID), `level`, `logger`, `event` (short snake_case machine key), `msg` (redacted string), optional `fields` (filtered against an explicit allowlist of safe metadata keys such as `mode`, `tool`, `slot`, `screen_count`, `dpr`, `scale`, `error_type`, `error_code`, `qt_category`), and optional `exc` (redacted formatted traceback, omitted or `null` when absent).
   - We will install three lightweight capture hooks during `OsprApplication` startup (and restore/flush/close them cleanly on `aboutToQuit`):
     - `sys.excepthook` and `threading.excepthook` logging unhandled exceptions (including inside `GlobalHotkeyListener`'s daemon thread) at `CRITICAL` before delegating to the prior hook.
     - `qInstallMessageHandler` mapping `QtWarningMsg` -> `WARNING`, `QtCriticalMsg` -> `ERROR`, `QtFatalMsg` -> `CRITICAL`, and `QtDebugMsg`/`QtInfoMsg` -> `DEBUG`.
     - `faulthandler` (capturing native Qt/`shiboken6`/`ctypes` fatal signals to `crash.log`) enabled **only** when opt-in diagnostic logging (`DEBUG`) is active, so default runs never open an empty `crash.log` handle.
   - **Dev stderr & resilience:** When running unfrozen (`not getattr(sys, "frozen", False)`) with `sys.stderr is not None`, or when `--debug-log` is passed, attach a `StreamHandler(sys.stderr)` (human-readable or JSON). All file-handler initialization and write operations will fail safely (`OSError` on read-only/full disks falls back to `NullHandler` and never crashes OSPR). `OsprApplication.__init__` will allow injecting `log_dir: Path | None` / `enable_file_logging: bool` so unit/GUI tests never write to the user's real log folder.
   - **Rate limiting:** Provide a small `log_once(logger, level, key, ...)` helper so repeated hot-path warnings (such as repeated Win32 click-through or display-context fallback errors) emit once per session rather than flooding rotation buffers.

3. **Define explicit runtime log levels and an opt-in verbose toggle.**
   - **`WARNING` (default persisted file level):** Recoverable errors, `ERROR`, and `CRITICAL` events only—e.g., unhandled exceptions, fatal Qt errors, `SettingsStore` / `PresetStore` `OSError` or rejected corrupt JSON, `GlobalHotkeyListener.start()` failure, Win32 `_apply_windows_click_through()` failure, missing bundled legal/SVG assets, and `ToolbarSize` automatic step-down.
   - **`INFO` (emitted only when verbose diagnostic logging is enabled):** High-level lifecycle transitions—app startup (`BuildInfo.short_label()`, `platform_summary`, `screen_count`), overlay mode changes (`STANDBY`/`INTERACTIVE`), tool changes (`ToolType` name or `none`), preset slot index saved/loaded (integer index only), settings field keys changed (keys only, no raw paths), hotkey listener started/stopped, and clean shutdown.
   - **`DEBUG` (emitted only when verbose diagnostic logging is enabled or `--debug-log` is passed):** Non-sensitive troubleshooting details—display geometry dimensions/DPRs on change (no window contents), toolbar clamp/sizing calculations, `setTransientParent` outcome, zoom-level step changes, Qt debug/info messages, and `faulthandler` activation.
   - Users enable verbose logging either via the **Enable Diagnostic Logging** toggle in Settings (`AppSettings.diagnostic_logging_enabled`, default `False`, persisted so startup bugs can be captured across a restart, with a clear UI hint to turn it off afterward) or via a one-shot `--debug-log` CLI flag (which enables `DEBUG` for the current session without modifying `settings.json`).

4. **Store runtime logs in OS-standard per-user directories.** We will provide a `get_user_log_dir() -> Path` helper (with `QStandardPaths` `organizationName` left unset, matching [ADR 5](0005-settings-dialog-and-persistence.md)):
   - **Windows:** `Path(QStandardPaths.writableLocation(AppLocalDataLocation)) / "logs"` -> `%LOCALAPPDATA%\OSPR\logs\` (e.g., `ospr.log`, `ospr.log.1`–`.3`, optional `crash.log`).
   - **macOS:** `Path.home() / "Library" / "Logs" / "OSPR"` (Apple's standard per-user log directory, visible in Console.app and kept separate from `Application Support` / `Preferences`).
   - **Linux:** `$XDG_STATE_HOME/OSPR/logs` if `XDG_STATE_HOME` is set and absolute (read via `PySide6.QtCore.qEnvironmentVariable("XDG_STATE_HOME")` to avoid unnecessary `os` imports), otherwise `Path.home() / ".local" / "state" / "OSPR" / "logs"` (following the XDG Base Directory specification, keeping `~/.config` free of logs).
   - If the resolved directory is empty or unwritable, fall back to memory-only/`NullHandler`. On POSIX systems, create the `logs/` directory with mode `0o700` and log files with mode `0o600` (owner-only).

5. **Enforce strict rotation, retention, and lazy file creation.**
   - Use `RotatingFileHandler(log_dir / "ospr.log", maxBytes=1_048_576, backupCount=3, encoding="utf-8", delay=True)`. With `delay=True`, **no log directory or file is created** during normal warning-free runs at the default `WARNING` threshold. Maximum steady-state size is **4 MiB** (`1 MiB × 4` files).
   - Cap `crash.log` to `256 KiB` (truncating/archiving old entries on startup if exceeded).
   - On startup, **only if** `get_user_log_dir()` already exists, delete any `ospr.log.*` rotated backup or `crash.log` older than **14 days** (never failing startup if deletion raises `OSError`).

6. **Enforce strict privacy-by-design and automated redaction.**
   - **Zero logging in the hotkey hot path:** `GlobalHotkeyListener._handle_key_press()` will contain **zero** logging calls (never log any key, key code, modifier, or hotkey trigger).
   - **Never logged (even at `DEBUG`):** Keystrokes, raw cursor/mouse coordinates, stroke geometry/points, desktop pixel data/`QPixmap` bytes, titles/processes/HWNDs of other applications' windows, user-defined preset names, custom export/import filenames, full filesystem paths, OS usernames, hostnames, IP addresses, environment variables, or clipboard contents.
   - **Defense-in-depth `RedactingFilter(logging.Filter)`:** Attached to every handler and re-applied during log export:
     - Replaces `str(Path.home())` (both `/` and `\` forms, case-insensitively on Windows/macOS) with `<HOME>`, and replaces standard OS home-path prefixes (`[A-Za-z]:\\Users\\[^\\/\s]+`, `/Users/[^/\s]+`, `/home/[^/\s]+`) with `<USER_PATH>`.
     - Replaces the current OS username when appearing inside path segments with `<USER>`.
     - Masks accidental email-like tokens (`<REDACTED_EMAIL>`), URI credentials (`scheme://user:pass@` -> `scheme://<REDACTED>@`), and bearer/token patterns (`<REDACTED_TOKEN>`).
     - Truncates `msg` and `exc` to at most `4,096` characters per record and strips any `extra` key not on the explicit allowlist.

7. **Provide simple, transparent, manual log export and clearing in Settings.** Inside `SettingsDialog` ([ADR 5](0005-settings-dialog-and-persistence.md)), we will add a **Diagnostics** sub-tab (or compact section) inside the **About** tab (keeping the top-level dialog to two clean tabs: **Appearance** and **About**) containing:
   - **Enable Diagnostic Logging (Verbose)** checkbox/toggle bound to `AppSettings.diagnostic_logging_enabled`, with a short privacy caption (*"Records detailed technical events locally for troubleshooting. Keystrokes, drawings, and screen contents are never logged."*).
   - Resolved log folder path shown as selectable read-only text with a **Copy Path** button (no `subprocess` or `os.startfile` call).
   - **Export Support Logs…** button (always enabled, even when no errors were logged yet, because `system-info.txt` is still useful). Because `SettingsDialog` already transitions `ScreenDrawingOverlayWindow` to `OverlayMode.STANDBY` (and the exporter defensively verifies `select_tool(None)` before opening the modal dialog), `QFileDialog.getSaveFileName` opens cleanly suggesting `ospr-support-logs-YYYYMMDD-HHMMSS.zip`. `log_exporter.py` flushes the active file handler, runs the redaction pass over every copied line, and atomically writes (`Path.replace()`) a `ZIP_DEFLATED` archive containing:
     - `system-info.txt`: `BuildInfo.detailed_text()` ([ADR 9](0009-version-and-build-display.md)), non-identifying monitor count + logical dimensions/DPRs, and non-sensitive `AppSettings` (`schema_version`, `theme`, `toolbar_size`, `diagnostic_logging_enabled`—no preset data or names).
     - `ospr.log`, any rotated `ospr.log.1`–`.3`, and `crash.log` (if present), all re-redacted.
     - `README.txt`: brief plain-language note explaining that all files in the archive are human-readable UTF-8 text/JSON and encouraging users to inspect them before sharing publicly.
   - **Clear Logs** button that flushes and closes the active file handler, deletes all files inside `get_user_log_dir()`, resets the lazy handler (`delay=True`), and displays an inline `"Logs cleared"` confirmation.

## Rationale

- **Minimal default (`WARNING`+) + opt-in `DEBUG` vs. no runtime logging at all (rejected).** Frozen `console=False` desktop binaries ([ADR 10](0010-cd-and-deployment.md)) discard `stdout`/`stderr`. Without runtime logging, diagnosing first-time crashes, macOS permission failures, Win32 click-through issues, or Wayland quirks across remote users becomes guesswork.
- **Minimal default (`WARNING`+) + opt-in `DEBUG` vs. always-on `INFO`/`DEBUG` logging (rejected).** Always-on verbose logging writes files on every healthy session, increases disk churn, and exposes unnecessary usage timelines under PIPA. `WARNING`+ with `delay=True` keeps clean sessions completely file-free while still capturing real failures immediately, and users can flip on verbose mode only when actively reproducing a bug.
- **Local manual ZIP export vs. remote crash reporting / Sentry / Crashpad (rejected).** Remote telemetry violates `SECURITY_REVIEW.md`'s strictly offline invariant, requires third-party backend infrastructure and data-processing agreements under PIPA, and introduces extra dependencies. Manual ZIP export puts the user 100% in control of inspecting and deciding whether to share diagnostics.
- **Stdlib `logging` + JSON Lines vs. `structlog`/`loguru` or plain unstructured text (rejected).** Third-party logging packages add dependencies to audit in `pip-audit` without offering capabilities OSPR needs. Single-line JSON Lines prevents CRLF log injection, parses cleanly during triage, and stays easy for non-technical users to open and inspect before emailing or uploading to GitHub Issues.
- **OS-standard log directories vs. storing logs inside `AppConfigLocation` (rejected).** Placing rotating logs inside `AppConfigLocation` mixes ephemeral troubleshooting files into user configuration directories (which users often back up or sync, e.g., `~/.config/OSPR` on Linux or `~/Library/Preferences/OSPR` on macOS). Using native OS log locations respects platform conventions and Console.app on macOS while keeping Windows consolidated under `%LOCALAPPDATA%\OSPR\logs\`.
- **Assumptions, constraints, and requirements.**
  - Requires updating `SECURITY_REVIEW.md` to document bounded local log files (`RotatingFileHandler`), `qInstallMessageHandler`, optional `faulthandler`, and the explicit guarantee of zero logging inside `GlobalHotkeyListener._handle_key_press()`.
  - Requires updating [ADR 6](0006-about-license-deployment-and-pipa.md)'s Privacy & PIPA text (and `README.md`) to disclose the per-OS log directory alongside `AppConfigLocation` and the 4 MiB / 14-day retention caps.
  - Headless unit tests (`pytest -m "not gui"`) must cover: `delay=True` (no file created when only `INFO`/`DEBUG` runs at default `WARNING` level), single-line JSON formatting and newline escaping, `extra` field allowlist stripping, `RedactingFilter` masking of `<HOME>`, Windows/macOS/Linux user paths, emails, and bearer tokens, `RotatingFileHandler` rotation cap and 14-day cleanup, `log_once` deduplication, `log_exporter` ZIP contents (`system-info.txt`, `README.txt`, re-redacted logs) and atomic write, `Clear Logs`, and AST/source verification that `GlobalHotkeyListener._handle_key_press()` invokes no logging calls.

## Status

Implemented

## Consequences

- **Positive:**
  - Captures build/packaging diagnostics in CI and real runtime warnings/errors/crashes in `console=False` packaged desktop apps without compromising OSPR's strictly offline, zero-telemetry design.
  - Zero new runtime dependencies, zero disk files written during clean warning-free sessions (`delay=True`), and strict 4 MiB / 14-day bounds.
  - Strong defense-in-depth privacy posture aligned with PIPA and `SECURITY_REVIEW.md`: zero keystroke/coordinate/pixel logging, automated path/PII redaction, owner-only POSIX file permissions, user-inspectable ZIP export, and one-click **Clear Logs**.
- **Negative / Trade-offs:**
  - **Additional local file location on macOS and Linux:** Extends [ADR 5](0005-settings-dialog-and-persistence.md)'s single-folder layout so users on macOS and Linux have a second directory to delete if manually wiping all traces (mitigated by the **Copy Path** and **Clear Logs** controls in Settings and explicit disclosure in **About → Privacy & PIPA**; Windows remains under `%LOCALAPPDATA%\OSPR\`).
  - **Native C++ crash gap in default mode:** Because `faulthandler` is only enabled in opt-in verbose mode (to avoid creating an empty `crash.log` on clean runs), a hard Qt/C++ segfault during default mode will require reproducing once with diagnostic logging enabled.
  - **Regex redaction is not infallible:** `RedactingFilter` is defense in depth; if a future contributor logs arbitrary free-form OS error text containing an unusual secret, regexes may miss it—so discipline around "never log user content" and code review remain essential.
  - **Manual friction for bug reports:** Users must manually export and attach `ospr-support-logs-*.zip` rather than clicking a one-button automatic upload.
- **Neutral / Follow-up:**
  - Adds `ospr/diagnostics/` and the `diagnostic_logging_enabled` field to `AppSettings` ([ADR 5](0005-settings-dialog-and-persistence.md)).
  - Revisit `README.md`, `SECURITY_REVIEW.md`, and [ADR 6](0006-about-license-deployment-and-pipa.md)'s PIPA notice when implementing, and add a small note to [ADR 5](0005-settings-dialog-and-persistence.md) if implemented together.
