# OSPR Security Review

**Scope:** Entire OSPR codebase (`ospr/` package, `tests/`, and legacy prototype `screen_pen_pro.py`) and pinned runtime dependencies in `requirements.txt` (`PySide6==6.12.0`, `pynput==1.8.2`).  
**Date:** 2026-12-12  
**Overall Result:** **PASS** — No security vulnerabilities or policy violations found in application code or dependencies.

## 1. Static & Manual Codebase Audit

A full source and Python AST audit was performed across all 27 Python files in the workspace.

| Security Check | Status | Findings & Verification |
| :--- | :---: | :--- |
| **No `eval`, `exec`, `pickle`, `subprocess`, or `os.system`** | **PASS** | Zero imports or invocations of `eval`, built-in `exec`, `compile`, `__import__`, `pickle`, `marshal`, `subprocess`, `os`, or `os.system`. *(Clarification: `self._qt_application.exec()` in `ospr/app.py` and `app.exec()` in `screen_pen_pro.py` invoke Qt's `QApplication.exec()` GUI event loop, not Python's built-in `exec()`.)* |
| **No network calls** | **PASS** | Strictly offline. Zero imports or usage of `socket`, `urllib`, `http`, `requests`, `httpx`, `aiohttp`, `ssl`, `QtNetwork`, `QtWebEngine`, or any telemetry/update mechanism. |
| **No keylogging beyond the 4 configured hotkeys** | **PASS** | `ospr/hotkeys/global_hotkey_listener.py` defines a frozen `HotkeyBindings` dataclass restricted to four distinct keys (`F1` Toggle Drawing, `F2` Toggle Ruler, `F3` Clear All, `F4` Toggle Crosshair). `_handle_key_press()` performs a stateless comparison against those four bindings, emits typed Qt signals, and immediately discards all other keys without storing, buffering, caching, or logging them. `ScreenDrawingOverlayWindow` inspects only `Shift` (for Draw 45° snapping and Ruler vertical mode) and `Ctrl` (plus `Meta` for physical `Ctrl` on macOS) locally inside `wheelEvent` exclusively while `ToolType.CROSSHAIR` is active (`Ctrl+Z` and `Ctrl+Y` remain strictly unbound). Legacy `screen_pen_pro.py` matches only `F1`–`F3`. |
| **Transient RAM-only screen capture (Crosshair zoom)** | **PASS** | `ScreenDrawingOverlayWindow` calls `QScreen.grabWindow()` strictly when `OverlayMode.INTERACTIVE` and `ToolType.CROSSHAIR` are active with `zoom_factor > 1.0` (zero calls at `1.0×` or in any other tool/mode), capturing only a small local patch (`≤ 81×81` logical px) into volatile RAM on `CrosshairMagnifier`. The transient `QPixmap` is discarded immediately on `leaveEvent`, zoom reset to `1.0×`, tool switch, `STANDBY`, hide, or close, and is never written to disk, logged, serialized, or transmitted. |
| **No hidden file access** | **PASS** | Zero file I/O, persistence, or registry access (`open`, `pathlib`, `os.open`, `shutil`, `tempfile`, `sqlite3`, `winreg`, `QFile`, `QSettings`). All strokes exist solely in memory for the current session. |

### Platform Interop Scope Note
- `ospr/overlay/screen_drawing_overlay_window.py` calls `ctypes.windll.user32` (`GetWindowLongPtrW`, `SetWindowLongPtrW`, `SetWindowPos`) strictly on `win32` to toggle `WS_EX_TRANSPARENT` / `WS_EX_LAYERED` on OSPR's own overlay HWND for click-through behavior. No external binaries or shell commands are invoked.

## 2. Automated Scanner Results

### Bandit (`bandit 1.9.4`)

| Target | Lines Scanned | High | Medium | Low | Resolution / Explanation |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `bandit -r ospr screen_pen_pro.py` | 3,099 | 0 | 0 | 0 | **Clean** — zero findings in application code (0 `#nosec` suppressions). |
| `bandit -r ospr screen_pen_pro.py tests` | 3,898 | 0 | 0 | 118 | **Explained (no fix needed)** — all 118 Low findings are `B101: assert_used` exclusively in `tests/test_headless.py`, which are standard `pytest` test assertions and never execute in production code. |

### pip-audit (`pip-audit 2.10.1`)

| Command | Result | Resolution / Explanation |
| :--- | :--- | :--- |
| `pip-audit -r requirements.txt` | **No known vulnerabilities found** | Both direct dependencies (`PySide6==6.12.0`, `pynput==1.8.2`) passed with zero advisories. |
| `pip-audit` (full `.venv`) | **No known vulnerabilities found** | All resolved transitive runtime dependencies (`PySide6_Essentials==6.12.0`, `PySide6_Addons==6.12.0`, `PySide6_Pdf==6.12.0.140`, `PySide6_WebEngine==6.12.0.140`, `shiboken6==6.12.0`, `six==1.17.0`) passed with zero advisories. |
