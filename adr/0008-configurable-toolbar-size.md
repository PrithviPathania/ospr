# ADR 8: Configurable toolbar size and responsive clamping

**Project-local forces.** Every dimension in `FloatingToolbarWindow` (`ospr/toolbar/floating_toolbar_window.py`) is currently hardcoded as a fixed pixel constant:
- Buttons (`_create_toolbar_button()`): `setFixedSize(46, 46)`, `setIconSize(_TOOLBAR_ICON_SIZE)` (`QSize(28, 28)`), with `font-size: 18px` and `border-radius: 8px` baked into `_TOOLBAR_BUTTON_STYLESHEET`.
- Drag handle (`_initialize_user_interface()`): `self._drag_handle` (already an instance attribute rendering `dotsDragHandle.svg`) with `setFixedSize(46, 18)`, `font-size: 12px`, `border-radius: 6px`, and `padding: 2px 0px` baked into `_DRAG_HANDLE_STYLESHEET`.
- Layout (`QVBoxLayout`): `setContentsMargins(8, 8, 8, 8)` and `setSpacing(6)`.
- Separator (`QFrame.Shape.HLine`): `setFixedHeight(2)`.
- Initial screen placement (`_position_toolbar_on_screen()`): `screen_geometry.right() - 70` and `screen_geometry.top() + (screen_geometry.height() // 2) - 180` (ignoring actual widget size and `availableGeometry()` taskbar margins).

With Standby ([ADR 3](0003-toolbar-tool-deselection.md)) and Hide All ([ADR 13](0013-marking-visibility-toggles-and-hotkeys.md)) already implemented, the toolbar currently holds **9 buttons + 1 drag handle + 1 separator** (11 items / 10 gaps), measuring **`62 px` wide × `510 px` tall** at `1.0×` scale (`16 + 18 + 9×46 + 2 + 10×6`). Once the remaining planned controls are added—Section Eraser ([ADR 4](0004-partial-stroke-section-eraser.md)), Presets ([ADR 1](0001-canvas-presets-and-slots.md)), and Settings + second separator ([ADR 5](0005-settings-dialog-and-persistence.md))—the toolbar grows to **12 buttons + 1 drag handle + 2 separators** (15 items / 14 gaps), measuring **`62 px × 674 px`** at `1.0×` (`MEDIUM`). Users on compact laptop screens (e.g., 1366×768 or 1080p at 150% Windows HiDPI scaling = 1280×720 logical px) need a **smaller** toolbar so it leaves canvas space unobstructed, while users on large monitors or with accessibility needs benefit from a **larger** toolbar.

**Technological forces.**
- **Overflow risk at large scales:** Scaling the planned 12-button single-column toolbar yields `46×492 px` (`SMALL`, `0.75×`), `62×674 px` (`MEDIUM`, `1.00×`), `78×854 px` (`LARGE`, `1.25×`), and `92×996 px` (`EXTRA_LARGE`, `1.50×`) — `LARGE` and `EXTRA_LARGE` would both clip vertically on a `720 px` logical-height display (and even more once the OS taskbar/dock is subtracted via `QScreen.availableGeometry()`).
- **Do not touch Qt global scale factors:** Qt already scales logical coordinates by each monitor's `devicePixelRatio`. Setting `QT_SCALE_FACTOR` would distort `ScreenDrawingOverlayWindow` virtual-desktop geometry and `RulerTool`'s HiDPI physical-pixel calculations (`logical px × devicePixelRatio`), and would require an application restart.
- **Frameless top-level resizing & positioning:** Because `FloatingToolbarWindow` is a frameless `WA_TranslucentBackground` window, shrinking its child buttons without updating the top-level window size (`QLayout.SizeConstraint.SetFixedSize` / `adjustSize()`) can leave stale invisible window area; enlarging it without re-clamping its position can push it off the right or bottom edge of the screen. Also, `FloatingToolbarWindow` does not currently listen to `screenRemoved` or `geometryChanged` events (unlike `ScreenDrawingOverlayWindow`).
- **Composition with theming ([ADR 7](0007-dark-and-light-mode-toggle.md)):** Because `font-size`, `border-radius`, and `padding` currently live inside the same stylesheet strings as colors, size changes and theme changes must compose through one shared appearance method.

**Cost and maintenance forces.** Scaling logical pixel metrics from a small `ToolbarSize` enum and frozen `ToolbarMetrics` dataclass uses zero extra dependencies, produces crisp integer coordinates/radii, and makes sizing math straightforward to unit-test headlessly.

## Decision

We will introduce a persisted **Toolbar Size** setting with four discrete integer-aligned presets (`Small`, `Medium`, `Large`, `Extra Large`), live resizing inside `FloatingToolbarWindow`, unified theme+size stylesheet composition, and automatic viewport clamping so the toolbar can never extend off-screen.

1. **Define `ToolbarSize` and `ToolbarMetrics` in `ospr/settings/toolbar_size.py` (or `ospr/toolbar/toolbar_metrics.py`).**
   - `ToolbarSize(Enum)`: `SMALL = "small"`, `MEDIUM = "medium"`, `LARGE = "large"`, `EXTRA_LARGE = "extra_large"`, persisted in `AppSettings.toolbar_size` ([ADR 5](0005-settings-dialog-and-persistence.md)) with default `ToolbarSize.MEDIUM` (matching OSPR's exact current dimensions).
   - `ToolbarMetrics` (`@dataclass(frozen=True, slots=True)`) holding exact integer logical-pixel dimensions:
     - `scale: float`
     - `button_size: int`
     - `button_font_size: int`
     - `button_icon_size: int` (used if/when buttons carry `QIcon`/SVG assets)
     - `button_border_radius: int`
     - `handle_height: int`
     - `handle_font_size: int`
     - `handle_icon_size: int` (used if/when the drag handle renders an SVG `QPixmap`)
     - `handle_border_radius: int`
     - `margin: int`
     - `spacing: int`
     - `separator_height: int`
   - Exact preset table:
     | Preset | Scale | Button | Font / Icon | Radius | Handle (`W×H`) | Margin | Spacing | Separator |
     | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
     | `SMALL` | `0.75×` | `34×34` | `14 px` / `20 px` | `6 px` | `34×14` | `6 px` | `4 px` | `1 px` |
     | `MEDIUM` *(default)* | `1.00×` | `46×46` | `18 px` / `28 px` | `8 px` | `46×18` | `8 px` | `6 px` | `2 px` |
     | `LARGE` | `1.25×` | `58×58` | `22 px` / `34 px` | `10 px` | `58×22` | `10 px` | `8 px` | `2 px` |
     | `EXTRA_LARGE` | `1.50×` | `68×68` | `26 px` / `40 px` | `12 px` | `68×26` | `12 px` | `9 px` | `2 px` |

2. **Apply logical-pixel resizing live inside `FloatingToolbarWindow` via `_apply_appearance(palette, metrics)`.**
   - Store `self._layout: QVBoxLayout`, `self._drag_handle: QLabel`, `self._separators: list[QFrame]`, `self._current_palette: ThemePalette`, and `self._current_size: ToolbarSize` (plus `self._effective_size: ToolbarSize`) on `FloatingToolbarWindow`.
   - Set `self._layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)` so the frameless top-level window always shrinks and grows to its exact `sizeHint()` with zero leftover hit-test padding.
   - Expose `apply_size(size: ToolbarSize)` which selects the effective `ToolbarMetrics` (after viewport-height clamping below), calls `_apply_appearance(palette, metrics)` to update `button.setFixedSize(m.button_size, m.button_size)`, `button.setIconSize(QSize(m.button_icon_size, m.button_icon_size))` (when an icon is set), `self._drag_handle.setFixedSize(m.button_size, m.handle_height)` (re-rendering any SVG `QPixmap` drag handle at `m.handle_icon_size × devicePixelRatioF()`), `self._layout.setContentsMargins(m.margin, m.margin, m.margin, m.margin)`, `self._layout.setSpacing(m.spacing)`, `sep.setFixedHeight(m.separator_height)`, and regenerates/applies the combined theme+size stylesheets from [ADR 7](0007-dark-and-light-mode-toggle.md).
   - Call `self.adjustSize()` / `self.setFixedSize(self.sizeHint())`, immediately preserve the toolbar's anchor point and clamp it within the active screen, and dismiss or re-anchor any open `ToolContextPopup` ([ADR 12](0012-crosshair-opacity-slider-menu.md), [ADR 13](0013-marking-visibility-toggles-and-hotkeys.md)) so popups stay aligned with the resized button geometry.

3. **Replace hardcoded initial positioning and enforce viewport-aware clamping.**
   - Replace `- 70` and `- 180` in `_position_toolbar_on_screen()` with dynamic calculations using `primary_screen.availableGeometry()` (respecting the Windows taskbar, macOS Dock/menu bar, and Linux panels) and `self.sizeHint()`, anchored to the right edge minus a clean margin (e.g., `12 px`) and vertically centered.
   - Add a pure helper `compute_clamped_position(current_rect, new_size, available_bounds, margin=8) -> QPoint` that keeps the toolbar anchored to whichever horizontal edge it is currently closest to (so a toolbar docked on the right expands *leftward* instead of popping off-screen) and centered vertically around its prior center, then clamps both axes inside `available_bounds.adjusted(margin, margin, -margin, -margin)`.
   - Add a pure helper `resolve_effective_toolbar_size(requested: ToolbarSize, button_count: int, separator_count: int, available_height: int, margin: int = 16) -> ToolbarSize` that steps down to the largest preset whose total height fits within `available_height - margin` (keeping the user's *requested* `ToolbarSize` unchanged in `AppSettings` so moving to a taller monitor restores it, and never stepping below `SMALL`—if even `SMALL` exceeds a tiny screen, fall back to a compact 2-column wrap only as a future enhancement or clamp to `SMALL` and display a brief hint in Settings).
   - Connect `FloatingToolbarWindow` to `QApplication.screenRemoved` and each screen's `availableGeometryChanged` / `geometryChanged` (and re-check on drag release across monitors) so detaching a large monitor or dragging the toolbar onto a smaller HiDPI laptop display automatically re-clamps both effective size and position.

4. **Keep scaling strictly scoped to `FloatingToolbarWindow`.** We will **not** modify `QT_SCALE_FACTOR`, `ScreenDrawingOverlayWindow` stroke widths/coordinates, `RulerTool` physical-pixel measurements or HUD font, `EraserTool` / `SectionEraserTool` radius, or `SettingsDialog` font sizes (which follow native OS DPI scaling).

5. **Expose the control in Settings.** Inside the **Appearance** tab of `SettingsDialog` ([ADR 5](0005-settings-dialog-and-persistence.md)), we will add a discrete **Toolbar Size** selector (a 4-step segmented button group or labeled 4-tick `QSlider`: `Small`, `Medium`, `Large`, `Extra Large`, with a subtle inline note whenever `effective_size < requested_size` explaining it was stepped down to fit the current display height). Changes call `SettingsManager.update(toolbar_size=...)`, updating `FloatingToolbarWindow` live and persisting immediately.

## Rationale

- **4 discrete presets vs. continuous `QSlider` (e.g., 50%–200% in 1% increments) (rejected).** Continuous arbitrary percentages produce awkward fractional rounding (e.g., `46 × 1.13 = 51.98 px` buttons, fuzzy SVG/icon borders, inconsistent spacing) and increase the testing surface. Four curated integer-aligned presets (`0.75×`, `1.0×`, `1.25×`, `1.5×`) keep every button, border radius, icon, and gap crisp and predictable while covering the full practical range from compact laptops to 4K accessibility.
- **Logical-pixel metric scaling vs. `QT_SCALE_FACTOR` or `QGraphicsView` scaling (rejected).** `QT_SCALE_FACTOR` is process-global, requires a restart, and corrupts `RulerTool`'s `logical px × devicePixelRatio` contract. Wrapping `FloatingToolbarWindow` in a `QGraphicsView` adds unnecessary complexity and hurts text/border sharpness. Updating layout metrics directly preserves native Qt HiDPI crispness and leaves `RulerTool` completely untouched.
- **Automatic effective-size step-down vs. allowing `Extra Large` to overflow off-screen (rejected).** A 12-button toolbar at `1.5×` (`996 px` tall) or `1.25×` (`854 px` tall) cannot fit vertically on a `720 px` logical-height screen; if it overflows, the bottom `Settings` button itself could become unreachable, trapping the user. Stepping down the *effective* size while preserving the *requested* preference guarantees every button (including `Settings`) stays reachable.
- **Deferred alternative: Horizontal toolbar orientation or 2-column grid layout.** Switching the vertical `QVBoxLayout` to a horizontal bar or 2-column `QGridLayout` would let `Extra Large` fit on shorter screens, but is a separate layout feature beyond "make toolbar bigger or smaller" and can be added cleanly in a future ADR if users request it.
- **Assumptions, constraints, and requirements.**
  - Requires `MEDIUM` (`1.0×`) to preserve exact existing `46×46` button, `46×18` drag-handle, `8 px` margin, `6 px` spacing, and `2 px` separator dimensions so existing GUI expectations remain unbroken.
  - Because `toolbar_size` changes are combined with `ThemePalette` in `_apply_appearance()`, toggling Dark/Light mode ([ADR 7](0007-dark-and-light-mode-toggle.md)) must never reset button `font-size` or `border-radius`, and resizing must never reset theme colors.
  - Note: Check `mouseReleaseEvent` in `FloatingToolbarWindow` so releasing a drag onto a different monitor invokes the effective-size and clamping helper (and also ensures the user can't accidentally drag the toolbar completely off-screen beyond recovery).
  - Headless unit tests must verify: `ToolbarSize` defaults to `MEDIUM`, `MEDIUM` metrics match existing hardcoded constants, `compute_clamped_position` expands leftward near the right edge and clamps inside `available_bounds` (including negative multi-monitor coordinates), and `resolve_effective_toolbar_size` steps down `EXTRA_LARGE`/`LARGE` when `available_height` is constrained while leaving `SMALL` intact.

## Status

Implemented

## Consequences

- **Positive:**
  - Users can make `FloatingToolbarWindow` noticeably smaller (`0.75×`) or larger (`1.25×`, `1.5×`) live from Settings, persisted across restarts.
  - Eliminates fragile hardcoded `- 70` and `- 180` screen-placement offsets and respects the OS taskbar/dock via `availableGeometry()`.
  - Prevents the toolbar (especially once grown to 12 buttons across ADRs 1, 3, 4, 5, and 13) from clipping off-screen or hiding the `Settings` button on shorter displays or after monitor unplugging.
  - Leaves `ScreenDrawingOverlayWindow` and `RulerTool` physical-pixel math completely unaffected.
- **Negative / Trade-offs:**
  - Users on `720 px` logical-height screens with all 12 buttons enabled may find `LARGE` (`854 px`) and `EXTRA_LARGE` (`996 px`) automatically capped down to `MEDIUM` (`674 px`) or `SMALL` (`492 px`, once taskbar height is subtracted) until a future 2-column or horizontal-bar mode is introduced.
  - Users cannot pick arbitrary intermediate sizes (such as `110%`) with 4 discrete presets.
  - Any future test checking hardcoded `button.width() == 46` remains valid only at default `ToolbarSize.MEDIUM`.
- **Neutral / Follow-up:**
  - Coordinates directly with [ADR 7](0007-dark-and-light-mode-toggle.md) through `_apply_appearance(palette, metrics)`.
  - **Follow-up enhancement (Custom scale slider):** Added `ToolbarSize.CUSTOM = "custom"` and `custom_toolbar_scale_percent: int = 100` (`[50, 250]`) controlled by a live horizontal `QSlider` (`50%`–`250%`, `1%` steps) in **Settings → General → Appearance**. `compute_toolbar_metrics_for_percent()` returns exact preset metrics at `75`/`100`/`125`/`150` and enforces safe floors (`>= 24×24` button target per WCAG 2.2 SC 2.5.8, `>= 12 px` drag handle, icon padding preventing clipping, `1–4 px` separators) down to `50%` and crisp vector SVG scaling up to `250%`. `resolve_effective_custom_scale_percent()` smoothly clamps in `1%` steps against both available height and width without mutating the saved preference, flooring at `50%` on tiny screens.
