# ADR 7: Dark and light mode theme toggle

**Project-local forces.** OSPR's user interface is currently locked to a single hardcoded dark theme scattered across five files:
1. `ospr/toolbar/floating_toolbar_window.py` defines module-level `_TOOLBAR_BUTTON_STYLESHEET` (dark translucent `rgba(30, 30, 35, 230)` background, `#d1d5db` text, `rgba(255, 255, 255, 30)` border, `#2563eb` checked fill, `rgba(20, 20, 25, 110)` disabled fill) and `_DRAG_HANDLE_STYLESHEET` (`rgba(30, 30, 35, 210)`, `rgba(209, 213, 219, 150)` text). `self._drag_handle` (rendering `dotsDragHandle.svg`) is already stored as an instance attribute, while `separator` (`QFrame.Shape.HLine`) is still a local variable inside `_initialize_user_interface()` and cannot yet be restyled dynamically.
2. `ospr/toolbar/tool_context_popup.py` ([ADR 12](0012-crosshair-opacity-slider-menu.md), [ADR 13](0013-marking-visibility-toggles-and-hotkeys.md)) already exposes `apply_theme(...)`, but defaults to hardcoded dark colors (`rgba(24, 24, 30, 242)` background, `rgba(255, 255, 255, 42)` border, `#f3f4f6` text, `#9ca3af` muted text, `#a855f7` accent, `rgba(255, 255, 255, 28)` divider).
3. `ospr/tools/ruler_tool.py` hardcodes the live measurement HUD pill colors in `render_active_preview()` (`QColor(17, 24, 39, 220)` background and `QColor(255, 255, 255)` text).
4. `ospr/tools/fullscreen_crosshair_tool.py` ([ADR 2](0002-crosshair-ctrl-scroll-zoom.md)) already exposes `set_hud_colors(bg, text, border)`, defaulting to hardcoded dark zoom-badge colors (`QColor(17, 24, 39, 225)` background, white text, `QColor(168, 85, 247, 190)` border).
5. `ospr/assets/OSPR LOGO.svg` uses a single dark-navy stroke (`#1B365D`, `fill="none"`) on a transparent background, which blends into dark dialog backgrounds ([ADR 6](0006-about-license-deployment-and-pipa.md)).

Meanwhile, `ScreenDrawingOverlayWindow` (`ospr/overlay/screen_drawing_overlay_window.py`) defines four hardcoded annotation pens (`_pen_freehand` red `rgba(239, 68, 68, 240)`, `_pen_straight` amber `rgba(245, 158, 11, 240)`, `_pen_ruler` cyan `rgba(14, 165, 233, 240)`, `_pen_crosshair` purple `rgba(168, 85, 247, 220)`) and paints `QColor(0, 0, 0, 1)` in `paintEvent()` during `OverlayMode.INTERACTIVE` solely to make Windows layered-window hit-testing capture pointer events across empty canvas space.

**Technological forces.**
- **Composition with toolbar sizing ([ADR 8](0008-configurable-toolbar-size.md)):** Currently `_TOOLBAR_BUTTON_STYLESHEET` mixes colors with geometry (`border-radius: 8px; font-size: 18px;`). If theming and toolbar sizing each called `setStyleSheet()` independently with separate strings, they would overwrite each other.
- **Frameless translucency over arbitrary backgrounds:** `FloatingToolbarWindow` sets `Qt.WidgetAttribute.WA_TranslucentBackground`. In Light mode, a pale translucent button floating over a bright white document or browser window becomes invisible unless given a crisp, sufficiently contrasting border (and avoid `QGraphicsDropShadowEffect` on top-level `WA_TranslucentBackground` widgets unless carefully padded, as it can cause clipping or artifacts on Windows/X11).
- **SVG icons require dynamic re-tinting:** `FloatingToolbarWindow` already renders all 9 buttons and `self._drag_handle` using **11 monochrome 32×32 SVG icons** under `ospr/assets/` (`pointer.svg`, `draw.svg`, `ruler.svg`, `crosshair.svg`, `eraser.svg`, `eye.svg`, `eyeClosed.svg`, `undo.svg`, `redo.svg`, `clear.svg`, `dotsDragHandle.svg`) scaled to `_TOOLBAR_ICON_SIZE = QSize(28, 28)` — there are no Unicode emoji glyphs left on the toolbar. Those SVG icons must be re-tinted dynamically when switching between Dark and Light mode.
- **Scoped styling vs. OS-native `QPalette`:** Applying explicit semantic Qt Style Sheets (QSS) generated from a typed `ThemePalette` produces predictable, consistent Dark and Light chrome across Windows, macOS, and Linux without inheriting mismatched OS widget styles or mutating `ScreenDrawingOverlayWindow`'s transparent background.

**Cost and maintenance forces.** Centralizing all chrome colors in one small `ospr/settings/theme.py` module (no external theming library, no runtime QSS files to ship) keeps existing (`ToolContextPopup`, crosshair zoom badge HUD, `RulerTool` HUD) and future (`SettingsDialog`, `PresetsPanelWindow`) UI surfaces consistent with minimal code.

## Decision

We will introduce a persisted **Dark / Light mode toggle** backed by a centralized semantic `ThemePalette` module, applying theme changes live across all OSPR UI chrome while keeping canvas annotation ink colors and overlay hit-testing untouched.

1. **Define `ThemeMode` and `ThemePalette` in `ospr/settings/theme.py`.**
   - `ThemeMode(Enum)`: `DARK = "dark"` and `LIGHT = "light"`, persisted in `AppSettings.theme` ([ADR 5](0005-settings-dialog-and-persistence.md)) with default `ThemeMode.DARK` (preserving OSPR's existing appearance for current users).
   - `ThemePalette` (`@dataclass(frozen=True, slots=True)`): semantic color tokens for both palettes, authored to satisfy **WCAG AA contrast** (`≥ 4.5:1` for primary text/icons against surface, `≥ 3:1` for interactive borders and disabled/active differentiation), with `DARK_PALETTE` and `LIGHT_PALETTE` constants plus `get_theme_palette(mode: ThemeMode) -> ThemePalette`:
     - Toolbar buttons: `button_bg`, `button_text`, `button_border`, `button_hover_bg`, `button_hover_border`, `button_checked_bg` (e.g., `#2563eb` in both or tuned `#1d4ed8` hover), `button_checked_hover_bg`, `button_checked_text` (`#ffffff`), `button_checked_border`, `button_disabled_bg`, `button_disabled_text`, `button_disabled_border`.
     - Standby/Pointer button ([ADR 3](0003-toolbar-tool-deselection.md)): `standby_checked_bg`, `standby_checked_text`, `standby_checked_border` (neutral slate accent distinct from the blue interactive-tool checked highlight).
     - Drag handle & separators: `handle_bg`, `handle_text`, `handle_border`, `separator_color`.
     - Dialogs & panels (`SettingsDialog`, `PresetsPanelWindow`, About tab): `dialog_bg`, `dialog_surface`, `dialog_text`, `dialog_text_muted`, `dialog_border`, `dialog_input_bg`, `dialog_accent`, `tooltip_bg`, `tooltip_text`, `tooltip_border`.
     - Light-mode toolbar edge definition: `LIGHT_PALETTE` will pair a soft translucent surface (e.g., `rgba(248, 250, 252, 238)`) with dark slate text (`#0f172a`) and a distinct subtle dark border (e.g., `rgba(15, 23, 42, 55)`) so the frameless toolbar remains sharply visible even over pure-white windows.
     - Overlay HUD chrome: `hud_bg`, `hud_text`, `hud_border` (used by `RulerTool`'s live measurement pill in `ospr/tools/ruler_tool.py` and `FullscreenCrosshairTool`'s existing `set_hud_colors()` zoom badge in [ADR 2](0002-crosshair-ctrl-scroll-zoom.md)).
     - Flyout popups (`ToolContextPopup` from [ADR 12](0012-crosshair-opacity-slider-menu.md) / [ADR 13](0013-marking-visibility-toggles-and-hotkeys.md)): passed directly into the existing `ToolContextPopup.apply_theme(...)` method.
     - Brand mark contrast: `logo_tint` (e.g., `#93c5fd` or `#e2e8f0` in Dark mode, `#1b365d` in Light mode) so `OSPR LOGO.svg` renders clearly in both themes inside the About tab ([ADR 6](0006-about-license-deployment-and-pipa.md)).

2. **Compose theme colors with toolbar size metrics in a single stylesheet builder.** We will provide pure builder functions:
   - `build_toolbar_button_stylesheet(palette: ThemePalette, metrics: ToolbarMetrics) -> str` (including `QPushButton:checked:hover` and a dynamic-property or object-name selector for `standby_button`).
   - `build_drag_handle_stylesheet(palette: ThemePalette, metrics: ToolbarMetrics) -> str`.
   - `build_separator_stylesheet(palette: ThemePalette) -> str`.
   - `build_dialog_stylesheet(palette: ThemePalette) -> str` (covering `QDialog`, `QTabWidget`, `QTabBar`, `QLabel`, `QPushButton`, `QPlainTextEdit`, `QSlider`, `QCheckBox`, `QFrame`, `QScrollBar`, and `QToolTip`).
   - On `FloatingToolbarWindow`, `self._drag_handle: QLabel` is already an instance attribute; we will promote `separator` into `self._separators: list[QFrame]` (plus `self._all_buttons`) and expose `apply_theme(palette: ThemePalette)` delegating into a unified `_apply_appearance(palette, metrics)` helper shared with [ADR 8](0008-configurable-toolbar-size.md). `_apply_appearance()` will re-tint all bundled monochrome SVG `QIcon` / `QPixmap` assets (including `eye.svg`, `eyeClosed.svg`, and `dotsDragHandle.svg`) using `QPainter.CompositionMode.CompositionMode_SourceIn` with the palette's icon colors (normal, checked, disabled), and forward palette colors to `ToolContextPopup.apply_theme(...)`.

3. **Explicitly exclude canvas strokes and the interactive hit-test fill from theming.** We will **not** alter `_pen_freehand`, `_pen_straight`, `_pen_ruler`, `_pen_crosshair` (including crosshair `line_width`, `opacity_percent`, and `screen_bounds`), `RulerTool._pen_ruler`, `RulerTool._pen_guide`, `FullscreenCrosshairTool._pen_passive_guide`, or `EraserTool._pen_cursor_ring` when switching between Dark and Light mode, nor will we alter `ScreenDrawingOverlayWindow.paintEvent()`'s `QColor(0, 0, 0, 1)` interactive hit-test fill (preserving Windows layered-window click capture). Only `RulerTool`'s HUD pill (via a new `set_hud_colors(bg, text, border)` method on `RulerTool`) and `FullscreenCrosshairTool`'s zoom badge HUD (via its existing `set_hud_colors(bg, text, border)`) will follow `ThemePalette`.

4. **Expose a binary Dark / Light toggle in Settings with live updates.** Inside the **Appearance** tab of `SettingsDialog` ([ADR 5](0005-settings-dialog-and-persistence.md)), we will add a clean Dark / Light toggle control (e.g., a two-option segmented button pair `"Dark"` / `"Light"` or labeled toggle checkbox, clearly announcing the active state for accessibility) wired to `SettingsManager.update(theme=...)`. `OsprApplication` will apply the loaded theme on startup and connect `SettingsManager.settings_changed` to call `apply_theme()` on `FloatingToolbarWindow` (which also updates its `ToolContextPopup` instances), `ScreenDrawingOverlayWindow` (forwarding to `RulerTool` and `FullscreenCrosshairTool.set_hud_colors()`, plus repainting any active preview if needed), `SettingsDialog` (if instantiated), and `PresetsPanelWindow` (if instantiated)—updating everything immediately without restarting or disturbing active strokes or `UndoRedoHistory`.

## Rationale

- **Binary Dark / Light toggle vs. 3-way Dark / Light / System selector (deferred).** The user specifically asked for a "dark and light mode toggle." A 2-state `ThemeMode` (`DARK`, `LIGHT`) keeps the control simple and predictable across platforms (especially Linux desktop environments where `QApplication.styleHints().colorScheme()` support varies). Because `ThemeMode` is a string-backed `Enum`, adding a `"system"` option later via `QStyleHints.colorSchemeChanged` is fully backwards-compatible.
- **Keeping canvas stroke colors invariant vs. inverting stroke colors with the theme (rejected).** OSPR draws over *other* applications (a dark IDE, a white spreadsheet, a game, or a video), so the user's chosen UI chrome theme does not tell us the brightness of the pixels underneath a stroke. Changing stroke colors when toggling the UI theme would surprise users and alter how saved presets ([ADR 1](0001-canvas-presets-and-slots.md)) look.
- **Centralized `ThemePalette` + QSS builder vs. calling `QApplication.setStyleSheet()` globally (rejected).** A global application stylesheet can inadvertently match `ScreenDrawingOverlayWindow` (interfering with `WA_TranslucentBackground` or painting an opaque background over the desktop) or native OS `QFileDialog`s. Applying scoped stylesheets strictly to `FloatingToolbarWindow`, `SettingsDialog`, and `PresetsPanelWindow` keeps `ScreenDrawingOverlayWindow` cleanly isolated.
- **Centralized `ThemePalette` + QSS builder vs. `QPalette` alone (rejected).** Qt's native Windows/macOS styles ignore several `QPalette` roles (especially button borders, checked accents, and translucent RGBA fills on `FramelessWindowHint` widgets). Generated QSS gives crisp, deterministic parity across all three desktop OSes while staying composable with [ADR 8](0008-configurable-toolbar-size.md).
- **Assumptions, constraints, and requirements.**
  - Assumes no external Qt theming library (e.g., `qdarktheme`, `qt-material`) is added.
  - Because all toolbar buttons and the drag handle already use monochrome SVG assets (`ospr/assets/`), every icon re-tints cleanly between Dark and Light mode.
  - Unit/GUI tests must verify: `ThemeMode` defaults to `DARK`, round-trips through `SettingsStore`, `build_toolbar_button_stylesheet` produces distinct, valid stylesheets for Dark and Light without dropping size metrics, `apply_theme` updates `FloatingToolbarWindow` (buttons, SVG icon tints, drag handle, separators, `ToolContextPopup`) and `RulerTool`/`FullscreenCrosshairTool` HUD colors live, and `ScreenDrawingOverlayWindow` strokes remain unchanged.

## Status

Implemented

## Consequences

- **Positive:**
  - Users can switch smoothly between Dark and Light mode at runtime with immediate visual feedback and automatic persistence across restarts.
  - Consolidates hardcoded dark colors into a single typed, contrast-checked `ThemePalette`, making `SettingsDialog`, `PresetsPanelWindow`, and future dialogs visually cohesive.
  - Composes cleanly with [ADR 8](0008-configurable-toolbar-size.md) so theme changes never clobber toolbar sizing and vice versa.
  - Solves the dark-mode legibility issue for `OSPR LOGO.svg` (`#1B365D`).
- **Negative / Trade-offs:**
  - Every new UI widget or dialog added in the future must read colors from `ThemePalette` rather than hardcoding hex/RGBA values, or it will look mismatched in one mode.
  - If `QFileDialog` is used on Windows, Qt's native dialog follows the OS theme rather than OSPR's internal `ThemeMode` toggle (acceptable native behavior, unless non-native Qt dialogs are used, which feel less familiar).
- **Neutral / Follow-up:**
  - `FloatingToolbarWindow` promotes `separator` from a local variable to `self._separators`, forwards palette tokens to `ToolContextPopup.apply_theme(...)`, and replaces `_TOOLBAR_BUTTON_STYLESHEET` / `_DRAG_HANDLE_STYLESHEET` with generated stylesheets.
  - **Follow-up adjustment:** By explicit user preference, the 13 floating-toolbar/drag-handle SVGs retain their original `#1E3A5F` blue artwork across both themes while button/handle/separator backgrounds and borders switch between Dark and Light mode; `OSPR LOGO.svg` in the About tab continues to tint `#93c5fd` (Dark) / `#1b365d` (Light).
  - A future ADR can optionally add `ThemeMode.SYSTEM` (following `QApplication.styleHints().colorScheme()`) or user-customizable stroke pen colors independently of UI chrome theme.
