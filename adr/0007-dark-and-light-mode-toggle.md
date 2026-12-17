# ADR 7: Dark and light mode theme toggle

**Project-local forces.** OSPR's user interface is currently locked to a single hardcoded dark theme scattered across three files:
1. `ospr/toolbar/floating_toolbar_window.py` defines module-level `_TOOLBAR_BUTTON_STYLESHEET` (dark translucent `rgba(30, 30, 35, 230)` background, `#d1d5db` text, `rgba(255, 255, 255, 30)` border, `#2563eb` checked fill, `rgba(20, 20, 25, 110)` disabled fill) and `_DRAG_HANDLE_STYLESHEET` (`rgba(30, 30, 35, 210)`, `rgba(209, 213, 219, 150)` text). Both `drag_handle` (`QLabel("⋮⋮")`) and `separator` (`QFrame.HLine`, inline `"background-color: rgba(255, 255, 255, 30); border: none;"`) are currently local variables inside `_initialize_user_interface()` rather than stored instance attributes, so they cannot be restyled dynamically.
2. `ospr/tools/ruler_tool.py` hardcodes the live measurement HUD pill colors in `render_active_preview()` (`QColor(17, 24, 39, 220)` background and `QColor(255, 255, 255)` text).
3. `ospr/assets/OSPR LOGO.svg` uses a single dark-navy stroke (`#1B365D`, `fill="none"`) on a transparent background, which blends into dark dialog backgrounds ([ADR 6](0006-about-license-deployment-and-pipa.md)).

Meanwhile, `ScreenDrawingOverlayWindow` (`ospr/overlay/screen_drawing_overlay_window.py`) defines four hardcoded annotation pens (`_pen_freehand` red `rgba(239, 68, 68, 240)`, `_pen_straight` amber `rgba(245, 158, 11, 240)`, `_pen_ruler` cyan `rgba(14, 165, 233, 240)`, `_pen_crosshair` purple `rgba(168, 85, 247, 220)`) and paints `QColor(0, 0, 0, 1)` in `paintEvent()` during `OverlayMode.INTERACTIVE` solely to make Windows layered-window hit-testing capture pointer events across empty canvas space.

**Technological forces.**
- **Composition with toolbar sizing ([ADR 8](0008-configurable-toolbar-size.md)):** Currently `_TOOLBAR_BUTTON_STYLESHEET` mixes colors with geometry (`border-radius: 8px; font-size: 18px;`). If theming and toolbar sizing each called `setStyleSheet()` independently with separate strings, they would overwrite each other.
- **Frameless translucency over arbitrary backgrounds:** `FloatingToolbarWindow` sets `Qt.WidgetAttribute.WA_TranslucentBackground`. In Light mode, a pale translucent button floating over a bright white document or browser window becomes invisible unless given a crisp, sufficiently contrasting border (and avoid `QGraphicsDropShadowEffect` on top-level `WA_TranslucentBackground` widgets unless carefully padded, as it can cause clipping or artifacts on Windows/X11).
- **Unicode emoji glyphs vs. SVG icons:** Currently `FloatingToolbarWindow` uses Unicode text glyphs (`✎`, `📏`, `✛`, `⌫`, `↶`, `↷`, `🗑`, `⋮⋮`). Color emoji glyphs (such as `📏` and `🗑` on Windows/macOS) ignore QSS `color:` rules, whereas monochrome text glyphs obey `color:`. If toolbar icons are later rendered as monochrome `QIcon`/SVG assets, those icons must also be re-tinted dynamically when the theme changes.
- **Scoped styling vs. OS-native `QPalette`:** Applying explicit semantic Qt Style Sheets (QSS) generated from a typed `ThemePalette` produces predictable, consistent Dark and Light chrome across Windows, macOS, and Linux without inheriting mismatched OS widget styles or mutating `ScreenDrawingOverlayWindow`'s transparent background.

**Cost and maintenance forces.** Centralizing all chrome colors in one small `ospr/settings/theme.py` module (no external theming library, no runtime QSS files to ship) keeps future UI surfaces (`SettingsDialog`, `PresetsPanelWindow`, crosshair magnifier loupe) consistent with minimal code.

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
     - Overlay HUD chrome: `hud_bg`, `hud_text`, `hud_border` (used by `RulerTool`'s live measurement pill in `ospr/tools/ruler_tool.py`), and `loupe_border`, `loupe_badge_bg`, `loupe_badge_text` (used by the crosshair magnifier in [ADR 2](0002-crosshair-ctrl-scroll-zoom.md)).
     - Brand mark contrast: `logo_tint` (e.g., `#93c5fd` or `#e2e8f0` in Dark mode, `#1b365d` in Light mode) so `OSPR LOGO.svg` renders clearly in both themes inside the About tab ([ADR 6](0006-about-license-deployment-and-pipa.md)).

2. **Compose theme colors with toolbar size metrics in a single stylesheet builder.** We will provide pure builder functions:
   - `build_toolbar_button_stylesheet(palette: ThemePalette, metrics: ToolbarMetrics) -> str` (including `QPushButton:checked:hover` and a dynamic-property or object-name selector for `standby_button`).
   - `build_drag_handle_stylesheet(palette: ThemePalette, metrics: ToolbarMetrics) -> str`.
   - `build_separator_stylesheet(palette: ThemePalette) -> str`.
   - `build_dialog_stylesheet(palette: ThemePalette) -> str` (covering `QDialog`, `QTabWidget`, `QTabBar`, `QLabel`, `QPushButton`, `QPlainTextEdit`, `QSlider`, `QCheckBox`, `QFrame`, `QScrollBar`, and `QToolTip`).
   - On `FloatingToolbarWindow`, we will store `self._drag_handle: QLabel` and `self._separators: list[QFrame]` as instance attributes (plus `self._all_buttons`) and expose `apply_theme(palette: ThemePalette)` delegating into a unified `_apply_appearance(palette, metrics)` helper shared with [ADR 8](0008-configurable-toolbar-size.md). If monochrome SVG `QIcon` / `QPixmap` assets are present on buttons or the drag handle, `_apply_appearance()` will also re-tint them using `QPainter.CompositionMode.CompositionMode_SourceIn` with the palette's icon colors (normal, checked, disabled).

3. **Explicitly exclude canvas strokes and the interactive hit-test fill from theming.** We will **not** alter `_pen_freehand`, `_pen_straight`, `_pen_ruler`, `_pen_crosshair`, `RulerTool._pen_ruler`, `RulerTool._pen_guide`, `FullscreenCrosshairTool._pen_passive_guide`, or `EraserTool._pen_cursor_ring` when switching between Dark and Light mode, nor will we alter `ScreenDrawingOverlayWindow.paintEvent()`'s `QColor(0, 0, 0, 1)` interactive hit-test fill (preserving Windows layered-window click capture). Only `RulerTool`'s HUD pill (via a new `set_hud_colors(bg, text, border)` method on `RulerTool`) and the crosshair magnifier chrome will follow `ThemePalette`.

4. **Expose a binary Dark / Light toggle in Settings with live updates.** Inside the **Appearance** tab of `SettingsDialog` ([ADR 5](0005-settings-dialog-and-persistence.md)), we will add a clean Dark / Light toggle control (e.g., a two-option segmented button pair `"Dark"` / `"Light"` or labeled toggle checkbox, clearly announcing the active state for accessibility) wired to `SettingsManager.update(theme=...)`. `OsprApplication` will apply the loaded theme on startup and connect `SettingsManager.settings_changed` to call `apply_theme()` on `FloatingToolbarWindow`, `ScreenDrawingOverlayWindow` (forwarding to `RulerTool` and crosshair magnifier, plus repainting any active preview if needed), `SettingsDialog` (if instantiated), and `PresetsPanelWindow` (if instantiated)—updating everything immediately without restarting or disturbing active strokes or `UndoRedoHistory`.

## Rationale

- **Binary Dark / Light toggle vs. 3-way Dark / Light / System selector (deferred).** The user specifically asked for a "dark and light mode toggle." A 2-state `ThemeMode` (`DARK`, `LIGHT`) keeps the control simple and predictable across platforms (especially Linux desktop environments where `QApplication.styleHints().colorScheme()` support varies). Because `ThemeMode` is a string-backed `Enum`, adding a `"system"` option later via `QStyleHints.colorSchemeChanged` is fully backwards-compatible.
- **Keeping canvas stroke colors invariant vs. inverting stroke colors with the theme (rejected).** OSPR draws over *other* applications (a dark IDE, a white spreadsheet, a game, or a video), so the user's chosen UI chrome theme does not tell us the brightness of the pixels underneath a stroke. Changing stroke colors when toggling the UI theme would surprise users and alter how saved presets ([ADR 1](0001-canvas-presets-and-slots.md)) look.
- **Centralized `ThemePalette` + QSS builder vs. calling `QApplication.setStyleSheet()` globally (rejected).** A global application stylesheet can inadvertently match `ScreenDrawingOverlayWindow` (interfering with `WA_TranslucentBackground` or painting an opaque background over the desktop) or native OS `QFileDialog`s. Applying scoped stylesheets strictly to `FloatingToolbarWindow`, `SettingsDialog`, and `PresetsPanelWindow` keeps `ScreenDrawingOverlayWindow` cleanly isolated.
- **Centralized `ThemePalette` + QSS builder vs. `QPalette` alone (rejected).** Qt's native Windows/macOS styles ignore several `QPalette` roles (especially button borders, checked accents, and translucent RGBA fills on `FramelessWindowHint` widgets). Generated QSS gives crisp, deterministic parity across all three desktop OSes while staying composable with [ADR 8](0008-configurable-toolbar-size.md).
- **Assumptions, constraints, and requirements.**
  - Assumes no external Qt theming library (e.g., `qdarktheme`, `qt-material`) is added.
  - Because `📏` and `🗑` are currently color emoji on some OSes, their glyph appearance will remain unchanged under Light/Dark mode until/unless replaced by monochrome SVG icons (note that `LIGHT_PALETTE` and `DARK_PALETTE` surfaces both leave those emoji legible).
  - Unit/GUI tests must verify: `ThemeMode` defaults to `DARK`, round-trips through `SettingsStore`, `build_toolbar_button_stylesheet` produces distinct, valid stylesheets for Dark and Light without dropping size metrics, `apply_theme` updates `FloatingToolbarWindow` (buttons, drag handle, separators) and `RulerTool` HUD colors live, and `ScreenDrawingOverlayWindow` strokes remain unchanged.

## Status

Proposed

## Consequences

- **Positive:**
  - Users can switch smoothly between Dark and Light mode at runtime with immediate visual feedback and automatic persistence across restarts.
  - Consolidates hardcoded dark colors into a single typed, contrast-checked `ThemePalette`, making `SettingsDialog`, `PresetsPanelWindow`, and future dialogs visually cohesive.
  - Composes cleanly with [ADR 8](0008-configurable-toolbar-size.md) so theme changes never clobber toolbar sizing and vice versa.
  - Solves the dark-mode legibility issue for `OSPR LOGO.svg` (`#1B365D`).
- **Negative / Trade-offs:**
  - Every new UI widget or dialog added in the future must read colors from `ThemePalette` rather than hardcoding hex/RGBA values, or it will look mismatched in one mode.
  - While Unicode emoji glyphs (`📏`, `🗑`) remain on the toolbar, they will not dynamically recolor between themes (unlike monochrome glyphs or tinted SVGs).
  - If `QFileDialog` is used on Windows, Qt's native dialog follows the OS theme rather than OSPR's internal `ThemeMode` toggle (acceptable native behavior, unless non-native Qt dialogs are used, which feel less familiar).
- **Neutral / Follow-up:**
  - `FloatingToolbarWindow` promotes `drag_handle` and `separator` from local variables to tracked instance attributes and replaces `_TOOLBAR_BUTTON_STYLESHEET` / `_DRAG_HANDLE_STYLESHEET` with generated stylesheets.
  - A future ADR can optionally add `ThemeMode.SYSTEM` (following `QApplication.styleHints().colorScheme()`) or user-customizable stroke pen colors independently of UI chrome theme.
