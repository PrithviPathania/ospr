# OSPR Security Review

**Scope:** Entire OSPR codebase (`ospr/` package, `tests/`, and `run.py`) and pinned runtime dependencies in `requirements.txt` (`PySide6-Essentials==6.12.0`, `pynput==1.8.2`).  
**Date:** 2026-12-22  
**Overall Result:** **PASS** — No security vulnerabilities or policy violations found in application code or dependencies.

## 1. Static & Manual Codebase Audit

A full source and Python AST audit was performed across all Python files in `ospr/` and `tests/`.

| Security Check | Status | Findings & Verification |
| :--- | :---: | :--- |
| **No `eval`, `exec`, `pickle`, `subprocess`, or `os.system`** | **PASS** | Zero imports or invocations of `eval`, built-in `exec`, `compile`, `__import__`, `pickle`, `marshal`, `yaml`, `subprocess`, or `os.system`. `os.fsync` is used exclusively inside `ospr/settings/store.py` to flush atomic JSON writes. *(Clarification: `self._qt_application.exec()` in `ospr/app.py` invokes Qt's `QApplication.exec()` GUI event loop, not Python's built-in `exec()`.)* |
| **No network calls** | **PASS** | Strictly offline. Zero imports or usage of `socket`, `urllib`, `http`, `requests`, `httpx`, `aiohttp`, `ssl`, `QtNetwork`, `QtWebEngine`/`QWebEngineView`, or any telemetry/update mechanism. External links in **Settings → About** (`https://ospr-web.vercel.app/` and `https://github.com/PrithviPathania/ospr`) are handed to `QDesktopServices.openUrl` strictly on explicit user click. |
| **No keylogging beyond the 8 configured hotkeys** | **PASS** | `ospr/hotkeys/global_hotkey_listener.py` defines a frozen `HotkeyBindings` dataclass restricted to eight distinct function keys (`F1`–`F8`: Toggle Drawing, Toggle Ruler, Clear All, Toggle Crosshair, Toggle Hide All Markings, Toggle Hide Pen, Toggle Hide Rulers, Toggle Hide Crosshairs). Settings intentionally has no global hotkey. `_handle_key_press()` performs a stateless comparison against those eight bindings, emits typed Qt signals, and immediately discards all other keys without storing, buffering, caching, or logging them. `ScreenDrawingOverlayWindow` inspects only `Shift` (Draw 45° snapping and Ruler vertical mode), `Ctrl` (plus `Meta` for physical `Ctrl` on macOS) inside `wheelEvent` for Crosshair zoom, `Alt + Right-Click` drag + `Escape` for live Draw/Ruler/Section Eraser resizing (`Ctrl+Z` and `Ctrl+Y` remain strictly unbound). `ToolContextPopup` / `SectionEraserPopup` handle only `Escape` locally to dismiss when open. |
| **Bounded, transparent local file access** | **PASS** | Zero `QSettings`, `winreg` (Windows Registry), `sqlite3`, or arbitrary file traversal. Local persistence is strictly bounded to UTF-8 JSON (`settings.json`) inside Qt's per-user `QStandardPaths.writableLocation(AppConfigLocation)` directory with `organizationName` unset (`<config_root>/OSPR/`), implemented in `ospr/settings/store.py`: lazy directory creation on explicit save only, strict `256 KiB` read cap, atomic writes via same-directory `tempfile.NamedTemporaryFile` + `os.fsync` + `Path.replace()`, single `settings.json.bak` preservation on JSON parse failure, and safe memory-only fallback when `AppConfigLocation` is empty. All strokes, live crosshair opacity, tool sizes, and visibility toggles exist solely in volatile session memory. Bundled SVG icons (`ospr/assets/*.svg`, including `settings.svg` and `OSPR LOGO.svg`) and bundled legal texts (`ospr/assets/legal/LICENSE.txt`, `ospr/assets/legal/THIRD_PARTY_NOTICES.txt`) are read strictly as read-only package-internal resources via `importlib.resources`. |

### Platform Interop Scope Note
- `ospr/overlay/screen_drawing_overlay_window.py` calls `ctypes.windll.user32` (`GetWindowLongPtrW`, `SetWindowLongPtrW`, `SetWindowPos`) strictly on `win32` to toggle `WS_EX_TRANSPARENT` / `WS_EX_LAYERED` on OSPR's own overlay HWND for click-through behavior. No external binaries or shell commands are invoked.

## 2. Automated Scanner Results

### Bandit (`bandit 1.9.4`)

| Target | Lines Scanned | High | Medium | Low | Resolution / Explanation |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `bandit -c pyproject.toml -r ospr` | 9,271 | 0 | 0 | 0 | **Clean** — zero findings in application code (0 `#nosec` suppressions). |
| `bandit -r ospr tests` | 13,349 | 0 | 0 | 586 | **Explained (no fix needed)** — all 586 Low findings are `B101: assert_used` exclusively in `tests/`, which are standard `pytest` test assertions and never execute in production code. |

### pip-audit (`pip-audit 2.10.1`)

| Command | Result | Resolution / Explanation |
| :--- | :--- | :--- |
| `pip-audit -r requirements.txt` | **No known vulnerabilities found** | Both direct dependencies (`PySide6-Essentials==6.12.0`, `pynput==1.8.2`) passed with zero advisories. |
| `pip-audit` (full `.venv`) | **No known vulnerabilities found** | All resolved transitive runtime dependencies (`PySide6_Essentials==6.12.0`, `shiboken6==6.12.0`, `six==1.17.0`) passed with zero advisories. |
