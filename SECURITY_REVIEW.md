# OSPR Security Review

**Scope:** Entire OSPR codebase (`ospr/` package, `tests/`, and `run.py`) and pinned runtime dependencies in `requirements.txt` (`PySide6-Essentials==6.12.0`, `pynput==1.8.2`).  
**Date:** 2026-12-28  
**Overall Result:** **PASS** — No security vulnerabilities or policy violations found in application code or dependencies.

## 1. Static & Manual Codebase Audit

A full source and Python AST audit was performed across all Python files in `ospr/` and `tests/`.

| Security Check | Status | Findings & Verification |
| :--- | :---: | :--- |
| **No `eval`, `exec`, `pickle`, `subprocess`, or `os.system`** | **PASS** | Zero imports or invocations of `eval`, built-in `exec`, `compile`, `__import__`, `pickle`, `marshal`, `yaml`, `subprocess`, or `os.system`. `os.fsync` is used exclusively inside `ospr/settings/store.py` and `ospr/presets/store.py` to flush atomic JSON writes. *(Clarification: `self._qt_application.exec()` in `ospr/app.py` invokes Qt's `QApplication.exec()` GUI event loop, not Python's built-in `exec()`.)* |
| **No network calls** | **PASS** | Strictly offline. Zero imports or usage of `socket`, `urllib`, `http`, `requests`, `httpx`, `aiohttp`, `ssl`, `QtNetwork`, `QtWebEngine`/`QWebEngineView`, or any telemetry/update mechanism. External links in **Settings → About** (`https://ospr-web.vercel.app/` and `https://github.com/PrithviPathania/ospr`) are handed to `QDesktopServices.openUrl` strictly on explicit user click. |
| **No keylogging beyond the 8 configured hotkeys** | **PASS** | `ospr/hotkeys/global_hotkey_listener.py` defines a frozen `HotkeyBindings` dataclass strictly limited to eight distinct global actions (defaulting to `F1`–`F8`: Toggle Drawing, Toggle Ruler, Clear All, Toggle Crosshair, Toggle Hide All Markings, Toggle Hide Pen, Toggle Hide Rulers, Toggle Hide Crosshairs). Per ADR 17, users may rebind those eight actions in **Settings → Keybinds** via `ospr/settings/keybind_codec.py`, restricted strictly to `F1`–`F20` or validated non-Shift modifier chords (`Ctrl`/`Alt`/`Meta` + optional `Shift` + `F1`–`F20`/`A`–`Z`/`0`–`9`), rejecting bare printable keys, Shift-only chords, `Space`/`Tab`/`Enter`/`Backspace`/`Delete`/`Escape`, OS-reserved shortcuts (`Alt+F4`, `Cmd/Meta+Q`, `Ctrl+Alt+Delete`, `Alt+Tab`, `Meta+Tab`), and `Ctrl+Z`/`Ctrl+Y`/`Meta+Z`/`Meta+Y`. Configured tokens persist under `"keybinds"` inside `settings.json`. `_handle_key_press()` performs stateless matching under `self._lock`, emits Qt signals outside the lock, tracks only active modifier flags in a bounded integer bitmask (cleared on release, `set_suspended()`, `update_bindings()`, and `stop()`), and immediately discards all other keys without storing, buffering, caching, or logging them. Keybind recording runs exclusively through local Qt `QWidget.keyPressEvent` while `GlobalHotkeyListener` is suspended. Settings and Presets have no global hotkeys; `PresetsPanelWindow` handles `1`–`9` and `0` strictly via local Qt focus. `ScreenDrawingOverlayWindow` inspects only `Shift`, `Ctrl` (plus `Meta` on macOS) in `wheelEvent`, `Alt + Right-Click` drag, and `Escape` for resize cancellation. |
| **Bounded, offline-only local file access** | **PASS** | Zero `QSettings`, `winreg` (Windows Registry), `sqlite3`, or path traversal. Local persistence is strictly bounded to UTF-8 JSON inside Qt's per-user `QStandardPaths.writableLocation(AppConfigLocation)` directory with `organizationName` unset (`<config_root>/OSPR/`): **(1)** `settings.json` (`ospr/settings/store.py`: lazy directory creation on save only, `256 KiB` cap, atomic same-directory temp file + `os.fsync` + `Path.replace()`, single `settings.json.bak` on parse failure, memory-only fallback if unavailable); and **(2)** optional preset slots (`ospr/presets/store.py`: lazy `<config_dir>/presets/` creation on first explicit save only, fixed filenames `slot_01.ospr.json`–`slot_10.ospr.json` derived from validated integer indices `1..10`, `5 MiB` regular-file cap, max `10,000` strokes and `100,000` points, strict primitive and finite-number validation via `json.loads(..., parse_constant=...)`, atomic writes, plus user-initiated `.ospr.json` export/import strictly via explicit `QFileDialog` selection). Preset thumbnails are rendered in RAM exclusively from OSPR's own vector strokes — **never** desktop screenshots. Bundled SVG icons (`ospr/assets/*.svg`, including `presets.svg`, `settings.svg`, and `OSPR LOGO.svg`) and legal texts (`ospr/assets/legal/LICENSE.txt`, `THIRD_PARTY_NOTICES.txt`) are read strictly as read-only package-internal resources via `importlib.resources`. |

### Platform Interop Scope Note
- `ospr/overlay/screen_drawing_overlay_window.py` calls `ctypes.windll.user32` (`GetWindowLongPtrW`, `SetWindowLongPtrW`, `SetWindowPos`) strictly on `win32` to toggle `WS_EX_TRANSPARENT` / `WS_EX_LAYERED` on OSPR's own overlay HWND for click-through behavior. No external binaries or shell commands are invoked.

## 2. Automated Scanner Results

### Bandit (`bandit 1.9.4`)

| Target | Lines Scanned | High | Medium | Low | Resolution / Explanation |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `bandit -c pyproject.toml -r ospr` | 14,654 | 0 | 0 | 0 | **Clean** — zero findings in application code (0 `#nosec` suppressions). |
| `bandit -r ospr tests` | 13,349 | 0 | 0 | 586 | **Explained (no fix needed)** — all 586 Low findings are `B101: assert_used` exclusively in `tests/`, which are standard `pytest` test assertions and never execute in production code. |

### pip-audit (`pip-audit 2.10.1`)

| Command | Result | Resolution / Explanation |
| :--- | :--- | :--- |
| `pip-audit -r requirements.txt` | **No known vulnerabilities found** | Both direct dependencies (`PySide6-Essentials==6.12.0`, `pynput==1.8.2`) passed with zero advisories. |
| `pip-audit` (full `.venv`) | **No known vulnerabilities found** | All resolved transitive runtime dependencies (`PySide6_Essentials==6.12.0`, `shiboken6==6.12.0`, `six==1.17.0`) passed with zero advisories. |
