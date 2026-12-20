# ADR 15: Architecture and standalone spin-off for `ospr-lite` Firefox extension

## Status

**Proposed** *(evaluated against `ospr` `main` at `ead85e0`, v0.1.0; no `ospr-lite` repository or extension source code has been created by this ADR).*

## Context

**Project-local forces.** Desktop **OSPR (On Screen Pen Ruler)** (`v0.1.0`, `GPL-3.0-only`) is a strictly offline Python application built on `PySide6-Essentials==6.12.0`, `pynput==1.8.2`, and `hatchling>=1.27.0` (`pyproject.toml`, `requirements.txt`). As documented in `README.md` and `SECURITY_REVIEW.md`, it provides:

- A frameless, always-on-top, click-through virtual-desktop overlay (`ospr/overlay/screen_drawing_overlay_window.py`) toggling between `OverlayMode.STANDBY` (`WA_TransparentForMouseEvents` + Win32 `WS_EX_TRANSPARENT`) and `OverlayMode.INTERACTIVE` (`QColor(0, 0, 0, 1)` hit-test fill).
- A draggable 9-button `FloatingToolbarWindow` (`62 × 510 px` at `1.0×` scale) backed by 12 bundled SVG assets under `ospr/assets/` (`OSPR LOGO.svg` plus 11 toolbar/UI icons loaded via `importlib.resources`).
- Four immutable vector stroke models (`ospr/models/`): `FreehandStroke` (midpoint quadratic Bezier), `StraightLineStroke` (45° snapping), `AxisAlignedRulerStroke` (horizontal/vertical with dashed edge guides and physical-pixel HUD), and `FullscreenCrosshairStroke` (21 discrete `Ctrl + Scroll` zoom widths from `2 px` to `3600 px`, `screen_bounds` single-monitor clipping, live `0–100%` opacity).
- `EraserTool` (`18.0 px` radius, segment interpolation, skips hidden strokes, batch undo), non-destructive `MarkingVisibilityState` toggles (`hide_all` independent master mask + per-category flags, auto-unhide on new stroke commit), shared left-anchored `ToolContextPopup` flyout menus, and Command-pattern `UndoRedoHistory` (with **Undo** / **Redo** strictly button-only — `Ctrl+Z` and `Ctrl+Y` remain unbound).
- Eight stateless global hotkeys (`F1`–`F8`) via `pynput`, with zero network calls, zero file I/O, zero screen capture, and zero keylogging beyond those eight keys.

Nine additional roadmap capabilities exist as `Proposed` desktop ADRs: canvas presets/slots ([ADR 1](0001-canvas-presets-and-slots.md)), partial-stroke section eraser ([ADR 4](0004-partial-stroke-section-eraser.md)), Settings & persistence ([ADR 5](0005-settings-dialog-and-persistence.md)), About / GPLv3 / PIPA notice ([ADR 6](0006-about-license-deployment-and-pipa.md)), Dark/Light theme ([ADR 7](0007-dark-and-light-mode-toggle.md)), configurable toolbar size ([ADR 8](0008-configurable-toolbar-size.md)), version/build display ([ADR 9](0009-version-and-build-display.md)), CD/deployment ([ADR 10](0010-cd-and-deployment.md)), and diagnostic logging ([ADR 11](0011-build-and-diagnostic-logging.md)).

While desktop OSPR works across Windows, macOS, and Linux X11, adoption faces real friction: users must install Python 3.11+ (until [ADR 10](0010-cd-and-deployment.md) ships signed native binaries), grant macOS Accessibility permission, and cannot use global hotkeys under Linux **Wayland** (`pynput` relies on X11 `XRecord`) or on locked-down Chromebooks/managed workstations where native executables are blocked.

**Why `ospr-lite` and who it serves.** `ospr-lite` is a free, open-source **Firefox WebExtension** port aiming for near-parity with desktop OSPR inside browser tabs, distributed through **Firefox Add-ons (AMO)**. Primary target users are:

1. **Web developers, UI/UX designers, and QA engineers** measuring layout gaps, inspecting alignment axes, and sketching quick bug-report annotations directly over live pages.
2. **Linux Wayland and locked-down/managed-device users** who cannot run `pynput` or unsigned desktop installers, but can install a reviewed extension from AMO.
3. **Presenters, educators, and reviewers** sharing browser tabs who want zero-install, offline-only annotation and crosshair guides without sending screenshots to third-party web tools.

**Technological and platform forces.** A browser extension runs inside Gecko's WebExtension sandbox rather than an OS window manager. It gains zero-install cross-platform delivery (including Wayland and Firefox updates), automatic signature verification via AMO, and isolated DOM styling via Shadow DOM — but loses OS-wide virtual-desktop overlays, system-wide keyboard hooks, access to privileged browser pages (`about:*`, `addons.mozilla.org`, built-in PDF viewer), and exact knowledge of physical monitor boundaries or OS-level DPI separate from browser page zoom.

**Cost and maintenance forces — why a separate repository (`ospr-lite`).** Mixing a Node.js / TypeScript / `web-ext` / Playwright toolchain into `ospr`'s Python / `PySide6-Essentials` / `pytest` repository would bloat CI, muddy GitHub Actions branch-protection gates (`CI Gate` in `.github/workflows/ci.yml`), complicate Python `sdist`/wheel packaging and GPLv3 Corresponding Source archives, and force AMO source-code submissions to bundle unrelated Python desktop code. Hosting `ospr-lite` in its **own standalone repository** (`PrithviPathania/ospr-lite`) keeps both repositories lean, independently versioned, and trivially auditable by AMO reviewers, while this ADR formally records the spin-off decision inside `ospr`.

## Decision Drivers

1. **Free & open-source parity (`GPL-3.0-only`):** Preserve copyleft licensing, zero paywalls, zero ads, and shared brand identity with `ospr`.
2. **Zero-friction AMO distribution:** One-click install, automatic signed updates, and full compliance with Mozilla Manifest V3 and AMO source-code review policies.
3. **Near-parity UX & visual fidelity:** Reuse OSPR's exact stroke colors, tool semantics, right-click flyout UX, non-destructive visibility masks, and button-only Undo/Redo discipline where the browser sandbox allows.
4. **Least-privilege privacy & security:** Strictly offline, zero telemetry, zero remote code, `activeTab` + `scripting` instead of broad host permissions, and explicit `data_collection_permissions: { required: ["none"] }`.
5. **Clean toolchain & review separation:** Keep `ospr` purely Python (`hatchling`, Ruff, `mypy`, Bandit, `pip-audit`, `pytest`) and `ospr-lite` purely Web/TS (`esbuild`, TypeScript, ESLint, Vitest, Playwright, `web-ext`).
6. **Low ongoing maintenance & bounded drift:** Lightweight sync conventions (no git submodules, no shared runtime monorepo, clear upstream spec pin) suited for a small/solo maintainer team.

## Feature Parity Matrix

### 1. Implemented Desktop OSPR Baseline (`v0.1.0`, ADRs 2, 3, 12, 13, 14)

| Desktop OSPR Feature | Parity | Desktop Implementation | `ospr-lite` WebExtension Approach & Limitations |
| :--- | :---: | :--- | :--- |
| **Click-through Standby / Interactive overlay** | **Partial** | Full virtual-desktop `QWidget`; `WA_TransparentForMouseEvents` + Win32 `WS_EX_TRANSPARENT` vs. `QColor(0, 0, 0, 1)` fill | Shadow DOM root spanning the **current browser tab viewport** (`position: fixed; inset: 0`). Standby sets `pointer-events: none` (toolbar/popups keep `pointer-events: auto`); Interactive sets `pointer-events: auto`. Does **not** cover other OS apps, desktop, browser tabs/chrome, or browser sidebars. |
| **Privileged / restricted pages** | **Out of Scope** | Draws over any OS window (except elevated Win32 UIPI hotkey caveat) | Blocked by Gecko on `about:*`, `chrome:*`, `moz-extension:*`, `addons.mozilla.org`, built-in PDF viewer (`pdf.js`), and quarantined domains (`extensions.webextensions.restrictedDomains`). Quarantined sites may be user-enabled in Firefox 116+ via `about:addons` (*"Run on sites with restrictions"*); `file://` URLs require user opt-in (*"Allow access to file URLs"*). Extension sets a zero-permission action badge (`!`) + tooltip explaining why injection failed. |
| **HTML5 Fullscreen elements (`<video>`, presentations)** | **Partial** | Always-on-top overlay sits above fullscreen windows (OS-dependent) | Standard `z-index: 2147483647` is occluded by elements in the CSS **top layer** (`document.fullscreenElement`). Mitigation: attempt Popover API (`popover="manual"`) top-layer promotion where safe, or document fullscreen video occlusion as a browser limit. |
| **Cross-origin `<iframe>` coverage** | **Partial** | OS-level overlay sits uniformly above all window contents | Overlay mounts in the top frame only (avoids needing `all_frames: true`). Standby passes clicks through to iframes normally; Interactive captures pointer events across iframes cleanly. Keyboard modifiers (`Shift`) may miss events while focus sits inside a cross-origin iframe until the user interacts with the top frame. |
| **Draggable Floating Toolbar (9 buttons + drag handle)** | **Full** | `FloatingToolbarWindow` (`62 × 510 px` at `1.0×`, 11 SVG icons, `#2563eb` active / slate Standby / purple Hide All) | Shadow DOM vertical palette docked to the right viewport edge, using inlined copies of OSPR's SVGs (`pointer`, `draw`, `ruler`, `crosshair`, `eraser`, `eye`, `eyeClosed`, `undo`, `redo`, `clear`, `dotsDragHandle`). Clamped to `visualViewport` / `innerWidth × innerHeight` on drag and window resize. |
| **Pointer / Standby button & click-again-to-deselect (ADR 3)** | **Full** | Dedicated checkable Standby button outside `ToolType`; clicking active tool returns to Standby | Identical state machine (`activeTool: ToolType \| null`). Toolbar and flyout popups always stay above the canvas layers within the same Shadow DOM stacking context (eliminating desktop peer-window z-order occlusion). |
| **Freehand Pen (quadratic Bezier)** | **Full** | `FreehandStroke`, `rgba(239, 68, 68, 240)`, `3 px`, round cap/join, midpoint `quadTo` | Identical midpoint quadratic-Bezier math rendered on `<canvas>` 2D context with `lineWidth = 3`, `lineCap = "round"`, `lineJoin = "round"`. |
| **45°-snapped Straight Lines (`Shift` mid-drag)** | **Full** | `StraightLineStroke`, `rgba(245, 158, 11, 240)`, `3 px`, round cap, `snap_angle_45` | Identical `Math.atan2` 45° snap, tracking `event.shiftKey` on pointer events plus top-window `keydown`/`keyup` while in Interactive mode (supports mid-drag toggling). |
| **Axis-Aligned Ruler + edge guides + live HUD** | **Partial** | `AxisAlignedRulerStroke`, `rgba(14, 165, 233, 240)`, `3 px`, square cap; `1 px` dashed guides `rgba(14, 165, 233, 120)`; physical px (`logical × devicePixelRatio`) to **monitor edges** | Geometry, `Shift` vertical mid-drag toggle, dashed guides, and clamped HUD pill (`rgba(17, 24, 39, 220)`) match desktop OSPR. **Two caveats:** (1) guides measure to the **browser viewport edges**, not physical monitor edges; (2) on desktop Firefox, page zoom alters `window.devicePixelRatio` alongside OS display scaling (and pinch-zoom alters `visualViewport.scale`), so fractional scaling can drift by `±1 px`. See Open Question #2 on displaying **CSS px** vs. **Physical px** (or both). |
| **Full-Screen Crosshair + `Ctrl + Scroll` zoom (ADR 2)** | **Partial** | 21 discrete levels `1.0×`–`1800.0×` (`2–3600 px`), `rgba(168, 85, 247, alpha)`, wheel step `120`, zoom HUD pill, resets to `1.0×` on exit | Identical 21 zoom levels, preview band, dotted `1 px` guide, zoom HUD pill (`rgba(17, 24, 39, 225)`, border `rgba(168, 85, 247, 190)`), and reset-on-exit. **Caveat:** `Ctrl + Scroll` triggers **browser page zoom** in Firefox, so the listener must register `{ passive: false }` and call `event.preventDefault()` exclusively while Interactive Crosshair mode is active (plus `metaKey` support on macOS and trackpad pinch-zoom synthetic `ctrlKey` guarding). |
| **Right-click flyout menus & live crosshair opacity (ADR 12)** | **Full** | `ToolContextPopup`: left-anchored (`gap = 8`, `margin = 8`), auto-flip right, `0–100%` slider (default `86%`), `Escape` / outside-click dismiss | Identical Shadow DOM popover listening to `contextmenu` (`preventDefault()` so the browser menu does not overlap) on Draw, Ruler, and Crosshair toolbar buttons. Updates committed crosshairs and active preview immediately (HUD badge stays opaque at `0%`) without mutating Undo/Redo history. |
| **Non-destructive visibility toggles (ADR 13)** | **Full** | `MarkingVisibilityState` (`hide_all` independent mask + `hide_pen`, `hide_rulers`, `hide_crosshairs`), Eye/Closed-Eye button, auto-unhide on commit, Eraser skips hidden | Identical immutable state model and toolbar/popup UI (`"All markings hidden"` muted note). Hotkey access differs (see Hotkeys row below). |
| **Single-monitor crosshair bounds (ADR 14)** | **Partial** | Clipped via `QPainter.setClipRect(screen_bounds)` using `QScreen.geometry()` | Clipped cleanly to the active tab's viewport rect (both rendering and `hit_test`), preventing bleed on single-monitor windows. If a user spans **one Firefox window across multiple monitors**, WebExtensions cannot query individual monitor rects, so crosshairs clip to the spanned window rather than one physical display. |
| **Radius-based whole-stroke Eraser** | **Full** | `EraserTool`, `18.0 px` radius, dashed red ring `rgba(239, 68, 68, 170)`, fill `rgba(239, 68, 68, 28)`, `step_size = max(1, r * 0.5)`, batch undo | Identical pure-math hit-testing (`extra_half_width` for thick crosshairs, skips hidden strokes), segment interpolation, preview ring, and single-batch undoable commit. |
| **Command-pattern Undo / Redo & Clear All** | **Full** | `UndoRedoHistory` (`AddStrokeCommand`, `EraseStrokesCommand`, `ClearAllStrokesCommand`); Undo/Redo **button-only** (`Ctrl+Z`/`Ctrl+Y` unbound) | Identical pure-TS Command stack; Undo/Redo remain strictly button-only so page text inputs and web apps keep `Ctrl+Z` / `Ctrl+Y` undisturbed. History lives in volatile tab memory and resets on full page reload/navigation. |
| **Page scrolling & navigation persistence** | **Partial** | Desktop screen is static (no scroll concept) | Default mode is **viewport-fixed** (`position: fixed`), matching desktop screen-overlay semantics and staying decoupled from document height. Document-anchored scrolling (`position: absolute` or scroll-offset transform) is deferred as a v0.2 option (see Open Question #3). Full page reloads clear tab memory; SPA `history.pushState` keeps the overlay intact. |
| **Global hotkeys (`F1`–`F8`)** | **Partial** | System-wide `pynput` daemon thread matching `F1`–`F8` across all OS apps; works even when unfocused | WebExtensions `commands` API fires **only when Firefox has focus**, and **Firefox built-in shortcuts override extension `commands` silently**: `F1` (Help), `F3` (Find Next), `F5` (Reload), `F6` (Switch Frame / Address Bar), and `F7` (Caret Browsing) will **not** reliably trigger extension handlers, while `F2`, `F4`, and `F8` are typically unreserved on desktop Firefox. Strategy: propose conflict-free `Alt+Shift+*` defaults for core toggles, allow optional remapping to any supported key (`F1`–`F12`, or `F13`–`F19` via user remap) through `about:addons` / `browser.commands.openShortcutSettings()`. **No keylogging** — content script never records non-modifier keys. |
| **Cross-monitor / OS-level overlay** | **Out of Scope** | Spans all connected monitors and desktop applications | Fundamentally impossible inside a browser WebExtension sandbox. Users needing OS-wide overlays continue to use desktop `ospr`. |

### 2. Proposed Desktop Roadmap ADRs (Future Parity Reference)

| Desktop ADR | Feature | `ospr-lite` Parity | Notes |
| :--- | :--- | :---: | :--- |
| [ADR 1](0001-canvas-presets-and-slots.md) | Canvas presets, 10 slots, `.ospr.json` export/import | **Full** *(v0.2+)* | `browser.storage.local` (never `storage.sync`) + Blob download / `<input type="file">`. Same JSON schema with optional `coordinate_space: "css_px" \| "physical_px"`. |
| [ADR 4](0004-partial-stroke-section-eraser.md) | Partial-stroke section eraser | **Full** *(v0.2+)* | Pure TS swept-capsule subtraction mirrors desktop math directly. |
| [ADR 5](0005-settings-dialog-and-persistence.md) | Settings UI & persistence | **Full** *(v0.2+)* | Extension `options_ui` page (`open_in_tab: false` or dedicated tab) backed by `browser.storage.local` (adds `"storage"` permission only when shipped). |
| [ADR 6](0006-about-license-deployment-and-pipa.md) | About, GPLv3 notices & PIPA notice | **Full** *(v0.1+)* | Offline HTML section inside `options_ui` / About modal displaying GPLv3, `THIRD_PARTY_NOTICES`, privacy/data-collection disclosure (`"none"`), and Corresponding Source URL. |
| [ADR 7](0007-dark-and-light-mode-toggle.md) | Dark / Light theme toggle | **Full** *(v0.2+)* | CSS custom properties inside Shadow DOM (`:host([data-theme="light"])`), respecting `prefers-color-scheme` optionally. |
| [ADR 8](0008-configurable-toolbar-size.md) | Configurable toolbar size | **Full** *(v0.2+)* | CSS scale token presets (`SMALL`–`EXTRA_LARGE`) with viewport clamping and popup re-anchoring. |
| [ADR 9](0009-version-and-build-display.md) | Version & build info display | **Full** *(v0.1+)* | Reads `browser.runtime.getManifest().version` plus build-time-injected git SHA/channel constants (`esbuild --define`). |
| [ADR 10](0010-cd-and-deployment.md) | CD, signing & deployment pipeline | **Full** *(independent)* | Replaced by GitHub Actions + `web-ext lint/build/sign` + AMO release pipeline (see below). |
| [ADR 11](0011-build-and-diagnostic-logging.md) | Build & diagnostic logging | **Partial** *(v0.2+)* | Build logs retained as CI artifacts. Runtime logs stay in volatile DevTools console / optional ring buffer (no silent disk file rotation in extensions). |

## Decision & Proposed Architecture

We will build **`ospr-lite`** as a **standalone, GPL-3.0-only, Manifest V3 Firefox extension** authored in **strict TypeScript**, bundled unminified with **`esbuild`**, rendered via **Shadow DOM + dual-layer `<canvas>`**, injected on-demand under **`activeTab` + `scripting`**, and hosted in a separate repository (`PrithviPathania/ospr-lite`).

```mermaid
flowchart LR
    User["User Action (Toolbar Click or Shortcut)"]
    BG["Background Event Page (background.scripts)"]
    Gate{"Restricted URL? (about:, AMO, pdf.js, file:)"}
    Badge["Action Badge (!) + Tooltip Fallback"]
    CS["Content Script (Isolated World, Idempotent)"]
    Core["Pure TS Core (Models, History, Geometry, Visibility)"]
    Shadow["Shadow DOM Host (adoptedStyleSheets, Inlined SVGs)"]
    Committed["Canvas Layer 1 (Committed Strokes)"]
    Preview["Canvas Layer 2 (Active Tool Preview)"]
    UI["Floating Toolbar, ToolContextPopup, HUD Pills"]

    User --> BG
    BG --> Gate
    Gate -- "Blocked" --> Badge
    Gate -- "Allowed (activeTab)" --> CS
    CS --> Core
    CS --> Shadow
    Shadow --> Committed
    Shadow --> Preview
    Shadow --> UI
```

### 1. Manifest V3 Structure

- **`manifest_version: 3`** targeting Firefox Desktop `>= 140.0` (required for native `data_collection_permissions` UI support; Firefox for Android is out of initial scope, though `gecko_android.strict_min_version: "142.0"` can be evaluated later).
- **Background context (`background.scripts`):** Firefox MV3 does **not** support background service workers (`background.service_worker`, tracked in Mozilla Bug 1573659); it uses non-persistent event pages via `"background": { "scripts": ["dist/background.js"] }`. State must never rely on long-lived background globals — per-tab overlay state lives strictly inside each tab's injected content script. *(If a Chromium port is ever pursued later, `background.service_worker` can be added alongside `scripts` in a build target.)*
- **On-demand injection (no persistent content scripts):** Clicking the toolbar icon (`browser.action.onClicked`, with **no** `default_popup`) or invoking a mapped shortcut (`browser.commands.onCommand`) preserves the user gesture required by `activeTab`. The background script calls `browser.scripting.executeScript({ target: { tabId }, files: ["dist/content.js"] })`.
- **Idempotency & toggle semantics:** Inside the content script's isolated Xray world, a `globalThis.__osprLiteController` guard ensures subsequent toolbar clicks send a `{ type: "toggle-toolbar" }` message (or invoke the existing instance) rather than double-injecting.
- **No `web_accessible_resources`:** Toolbar and logo SVGs are imported as raw strings at build time and mounted inside Shadow DOM, avoiding `moz-extension://<uuid>/...` exposure that websites can probe to fingerprint installed extensions.
- **Action icon & restricted-page fallback:** Catch `executeScript` rejections on `about:*`, `addons.mozilla.org`, `moz-extension:*`, `pdf.js`, quarantined domains, and non-opted-in `file://` URLs. Call `browser.action.setBadgeText({ tabId, text: "!" })`, `setBadgeBackgroundColor`, and `setTitle({ tabId, title: "OSPR Lite cannot run on this restricted Firefox page." })` — zero extra permissions required.

Illustrative minimal `manifest.json` sketch (final `gecko.id` pending Open Question #1):

```json
{
  "manifest_version": 3,
  "name": "OSPR Lite",
  "version": "0.1.0",
  "description": "Minimal, offline screen-drawing, pixel ruler, and crosshair overlay for Firefox tabs.",
  "permissions": ["activeTab", "scripting"],
  "background": {
    "scripts": ["dist/background.js"]
  },
  "action": {
    "default_title": "Toggle OSPR Lite",
    "default_icon": {
      "16": "assets/icons/icon-16.png",
      "32": "assets/icons/icon-32.png",
      "48": "assets/icons/icon-48.png",
      "96": "assets/icons/icon-96.png",
      "128": "assets/icons/icon-128.png"
    }
  },
  "commands": {
    "toggle-toolbar": {
      "suggested_key": { "default": "Alt+Shift+O" },
      "description": "Toggle OSPR Lite toolbar on active tab"
    },
    "toggle-draw": {
      "suggested_key": { "default": "F2" },
      "description": "Toggle Draw tool (freehand / Shift 45° line)"
    },
    "toggle-crosshair": {
      "suggested_key": { "default": "F4" },
      "description": "Toggle Crosshair tool"
    },
    "toggle-ruler": {
      "suggested_key": { "default": "Alt+Shift+R" },
      "description": "Toggle Ruler tool"
    },
    "clear-canvas": {
      "suggested_key": { "default": "Alt+Shift+C" },
      "description": "Clear all strokes (undoable)"
    },
    "toggle-hide-all": {
      "suggested_key": { "default": "F8" },
      "description": "Toggle Hide All Markings"
    }
  },
  "browser_specific_settings": {
    "gecko": {
      "id": "ospr-lite@prithvipathania.github.io",
      "strict_min_version": "140.0",
      "data_collection_permissions": {
        "required": ["none"]
      }
    }
  },
  "icons": {
    "48": "assets/icons/icon-48.png",
    "96": "assets/icons/icon-96.png",
    "128": "assets/icons/icon-128.png"
  }
}
```

### 2. Overlay Rendering Architecture

- **Shadow DOM isolation:** Create a single custom host element (`<ospr-lite-root>`) appended to `document.documentElement` with `position: fixed; inset: 0; z-index: 2147483647; pointer-events: none; contain: strict;` and attach a **Shadow Root**. `mode: "closed"` shields overlay nodes from host-page scripts, whereas `mode: "open"` provides identical CSS isolation while letting Playwright E2E tests inspect controls directly without introducing test-only build divergence (see Open Question #4 for final sign-off).
- **CSP-safe styling:** Use Constructable Stylesheets (`new CSSStyleSheet()`, `replaceSync()`, `shadowRoot.adoptedStyleSheets = [sheet]`, supported in Firefox 101+) with a `:host { all: initial; }` reset so host-page CSS never leaks into toolbar buttons, sliders, or HUD pills. Avoid external fonts, remote URLs, or inline `style="..."` attributes where practical.
- **Dual-layer HiDPI `<canvas>`:**
  - **Layer 1 (`committedCanvas`):** Renders visible committed strokes from `UndoRedoHistory` (`FreehandStroke`, `StraightLineStroke`, `AxisAlignedRulerStroke`, `FullscreenCrosshairStroke` clipped to viewport bounds). Redrawn only on commit, erase, undo/redo, clear, crosshair opacity change, visibility toggle, resize, or DPR/zoom change.
  - **Layer 2 (`previewCanvas`):** Renders active tool feedback (in-progress freehand/straight line, ruler line + dashed edge guides, crosshair dotted guide + scaled preview band, eraser `18 px` dashed red ring). Cleared and redrawn on pointer move / `requestAnimationFrame` without touching Layer 1 — giving smooth 60 FPS even with thousands of committed strokes.
  - **DPR & zoom synchronization:** Size both canvases' backing stores to `Math.round(viewportWidth * dpr)` × `Math.round(viewportHeight * dpr)` while keeping CSS dimensions at `viewportWidth × viewportHeight` and calling `ctx.setTransform(dpr, 0, 0, dpr, 0, 0)`. Re-sync on `window` `resize`, `visualViewport` `resize`/`scroll`, and recursive `window.matchMedia(\`(resolution: ${window.devicePixelRatio}dppx)\`)` `change` listeners.
- **Pointer-event pass-through & wheel capture:**
  - In `STANDBY`: overlay wrapper and both canvases have `pointer-events: none`; toolbar and open `ToolContextPopup` have `pointer-events: auto`.
  - In `INTERACTIVE`: overlay interaction capture layer sets `pointer-events: auto`, calls `setPointerCapture(pointerId)` during drags (preventing lost `pointerup` events when dragging outside the viewport), and uses tool-appropriate cursors (`crosshair`, `none` for eraser ring, `default`).
  - During `ToolType.CROSSHAIR`: register a `{ passive: false }` `wheel` listener that intercepts `ctrlKey` (plus `metaKey` on macOS) to step the 21 discrete zoom widths while calling `preventDefault()` and `stopPropagation()` so Firefox does not zoom the underlying page.
- **Vector-retained core (`src/core/`):** Keep all stroke models, `hit_test`, midpoint quadratic-Bezier path builders, `snap_angle_45`, `MarkingVisibilityState`, `opacity_percent_to_alpha`, and `UndoRedoHistory` as pure, DOM-free TypeScript modules mirroring `ospr/models/`, `ospr/history/`, and `ospr/tools/`. This keeps unit tests fast in Node (Vitest) and prepares `ospr-lite` cleanly for [ADR 4](0004-partial-stroke-section-eraser.md) (`SectionEraserTool`) and [ADR 1](0001-canvas-presets-and-slots.md) (JSON presets).
- **Accessible DOM UI & HUD pills:** Render the floating toolbar, `ToolContextPopup` (`<input type="range" min="0" max="100">`, `<input type="checkbox">`), Ruler HUD pill, and Crosshair zoom badge as crisp Shadow DOM HTML elements with `aria-label`, `aria-pressed`, keyboard `Escape` dismissal, and `font-family: system-ui, -apple-system, sans-serif` (zero external font loads).

### 3. Tech Stack & Build Pipeline

| Layer | Selection | Rationale |
| :--- | :--- | :--- |
| **Language** | TypeScript (`strict: true`, `noUncheckedIndexedAccess: true`) | Mirrors desktop OSPR's strict `mypy --disallow-untyped-defs` hygiene; catches MV3 message/type bugs at compile time. |
| **UI Framework** | **None** (vanilla DOM + Shadow DOM) | Only ~10 controls total; eliminates React/Vue runtime weight, reduces `npm audit` exposure, and simplifies AMO code review. |
| **Bundler** | **`esbuild`** (pinned exact version, **unminified** output) | Fast, minimal dependency tree, deterministic single-file bundles (`dist/background.js`, `dist/content.js`), human-readable output that speeds up AMO review (local extensions load from disk so minification gives negligible runtime gain). |
| **Lint & Format** | ESLint (flat config, `@typescript-eslint`) + Prettier | Mirrors Ruff linting/formatting parity with `ospr`. |
| **Unit Testing** | Vitest (pure Node, no browser required) | Mirrors `pytest -m "not gui"` (`tests/test_headless.py`) covering geometry, Bezier math, hit-testing, visibility masks, opacity clamping, popup flip math, and Undo/Redo commands. |
| **E2E Testing** | Playwright (Firefox channel) | Verifies Shadow DOM injection, Standby click-through, drawing/ruler/crosshair/eraser canvas interactions, `Ctrl+Scroll` zoom interception, popup clamping, and restricted-page error handling. |
| **Extension Tooling** | Mozilla `web-ext` (`lint`, `build`, `sign`) + `addons-linter` | Official Mozilla validation and signing toolchain; catches manifest, CSP, and AMO policy issues in CI before submission. |
| **Build Metadata** | `esbuild --define` injecting version/SHA/channel | Mirrors [ADR 9](0009-version-and-build-display.md) zero-runtime-git metadata pattern; honors `SOURCE_DATE_EPOCH` for reproducible outputs. |

### 4. Standalone `ospr-lite` Repository Design

**Target repository:** `PrithviPathania/ospr-lite` *(separate repository — not created in this task)*.

#### Proposed Directory Structure

```text
ospr-lite/
├── .github/
│   └── workflows/
│       ├── ci.yml                 # Lint, tsc, Vitest, Playwright Firefox, npm audit, build, web-ext lint
│       └── release.yml            # Protected tag release: reproducible zip, source archive, SHA256SUMS, optional AMO sign
├── assets/
│   ├── icons/                     # Rasterized PNG icons (16, 32, 48, 96, 128) + source OSPR LOGO.svg
│   ├── svg/                       # Synced toolbar SVGs copied from ospr/assets/
│   └── legal/
│       ├── LICENSE.txt            # Verbatim GPL-3.0-only copy (verified byte-equal to root LICENSE)
│       └── THIRD_PARTY_NOTICES.txt
├── scripts/
│   ├── build.mjs                  # Deterministic unminified esbuild driver + SVG string loader
│   ├── package-source.mjs         # Builds clean AMO source-code archive (no node_modules/dist/secrets)
│   └── verify-upstream-assets.mjs # Verifies SVG + LICENSE SHA-256 hashes recorded in UPSTREAM_SYNC.md
├── src/
│   ├── background/
│   │   └── index.ts               # MV3 event page: action.onClicked, commands, restricted-page badge fallback
│   ├── content/
│   │   ├── index.ts               # Idempotent entry point, message wiring, cleanup
│   │   ├── overlay-controller.ts  # Dual-layer canvas, DPR/zoom watch, pointer/wheel/shift handlers
│   │   ├── toolbar.ts             # Shadow DOM floating palette, drag clamping
│   │   ├── context-popup.ts       # Left-anchored opacity slider & visibility checkboxes (auto-flip)
│   │   └── styles.ts              # CSSStyleSheet (adoptedStyleSheets) chrome tokens
│   ├── core/                      # Pure DOM-free TS mirroring desktop ospr/
│   │   ├── models/                # Stroke types, Freehand/Straight/Ruler/Crosshair, constants
│   │   ├── history/               # Command pattern UndoRedoHistory
│   │   ├── tools/                 # Eraser sweep, Ruler math, Crosshair zoom/HUD, visibility mask
│   │   └── geometry.ts            # snapAngle45, segment distance, popup anchor/clamp math
│   └── shared/
│       └── constants.ts           # Exact RGBA colors, widths, zoom levels, opacity defaults matching ospr
├── tests/
│   ├── unit/                      # Vitest suites (mirrors ospr/tests/test_headless.py)
│   └── e2e/                       # Playwright Firefox specs (mirrors ospr/tests/test_ospr.py)
├── manifest.json
├── package.json                   # Pinned engines.node + scripts
├── package-lock.json              # Committed lockfile for reproducible AMO builds
├── .nvmrc                         # Exact Node LTS version used by CI and AMO build instructions
├── tsconfig.json
├── eslint.config.mjs
├── LICENSE                        # GNU GPL v3.0 (GPL-3.0-only), matching ospr
├── UPSTREAM_SYNC.md               # Pinned ospr commit SHA, ADR parity status, SVG SHA-256 manifest
├── AMO_REVIEWER_NOTES.md          # Exact Ubuntu/Node reproduction steps for AMO human reviewers
├── SECURITY_REVIEW.md             # Offline/privacy audit, CSP check, npm audit results
└── README.md
```

#### Independent CI/CD & AMO Release Pipeline

- **`ci.yml`** (on `push` to `main`, `pull_request`, weekly `schedule` audit):
  1. `npm ci` (strict lockfile).
  2. `eslint`, `prettier --check`, and `tsc --noEmit`.
  3. `npm audit --audit-level=high` (runtime + dev check; zero unaddressed high/critical advisories).
  4. `vitest run` (unit tests).
  5. `playwright test --project=firefox` (E2E suite on Linux runner).
  6. Deterministic `node scripts/build.mjs` + `npx web-ext lint --source-dir dist` (zero errors).
  7. Verify `assets/legal/LICENSE.txt` matches root `LICENSE` byte-for-byte, and verify `node scripts/package-source.mjs` rebuilds byte-identically inside a clean temp directory outside the repo root.
  8. Aggregate `CI Gate` job for `main` branch protection (mirroring `ospr`'s pattern).
- **`release.yml`** (triggered on `vMAJOR.MINOR.PATCH` tag push, using a protected GitHub Actions **`release`** environment so AMO API credentials are never exposed to PRs or forks):
  1. Confirm git tag matches `manifest.json` and `package.json` `version`.
  2. Run full CI gates, build `dist/` and `web-ext build` `.zip` / `.xpi`, build clean source archive (`ospr-lite-source-vX.Y.Z.zip`), and generate `SHA256SUMS.txt` + SLSA build provenance (`actions/attest-build-provenance`).
  3. Create a **draft** GitHub Release attaching both the built extension archive and the Corresponding Source archive (satisfying GPLv3 §6).
  4. Submit to AMO using `web-ext sign --channel=listed` (or AMO Add-on Submission API v5 with `--upload-source-code` / source archive upload), storing `AMO_JWT_ISSUER` and `AMO_JWT_SECRET` exclusively in the protected `release` environment. For initial beta/testing before public listing, maintainers may optionally sign `--channel=unlisted` for self-hosted testing.

#### Cross-Repo Coordination & Anti-Drift Strategy (Without a Monorepo)

1. **Single spec origin (`ospr` ADRs):** UX semantics, stroke constants (colors, widths, 21 zoom steps, `86%` default opacity, `18 px` eraser radius), and new tool designs originate in `ospr/adr/`. `ospr-lite` implements them and tracks status per ADR in `UPSTREAM_SYNC.md`.
2. **Pinned parity marker:** `ospr-lite/UPSTREAM_SYNC.md` records `source_ospr_commit` (e.g., `ead85e0`), last-synced ADR number, and SHA-256 digests for all copied SVG assets and `LICENSE`.
3. **Lightweight PR note in `ospr`:** Add an optional one-line PR checklist item in `ospr` (`.github/pull_request_template.md`, future follow-up): *"If this changes tool behavior, stroke constants, SVGs, or `LICENSE`, note whether `ospr-lite` needs a follow-up issue."* No brittle cross-repo blocking CI.
4. **Copy-on-release asset sync:** Static SVGs (`12` small files) are copied manually/scripted when updated in `ospr`, verified locally by `scripts/verify-upstream-assets.mjs` — zero build-time network fetches.
5. **Licensing, branding & independent SemVer:** Both repos use `GPL-3.0-only` with consistent maintainer copyright notices. `ospr-lite` uses distinct naming (*"OSPR Lite"*) and a dedicated AMO ID, while retaining the core `OSPR LOGO.svg` mark (optionally paired with a subtle `"LITE"` badge on the AMO store icon only). Versions (`0.x.y`) release independently, with `README.md` noting which desktop `ospr` milestone it tracks.

## AMO Publishing, Privacy & Security Strategy

### 1. Least-Privilege Permission Model

| Permission | Status in v0.1 | Justification |
| :--- | :---: | :--- |
| `activeTab` | **Required** | Grants temporary access solely to the active tab after an explicit user gesture (toolbar click or shortcut). Eliminates install-time *"Access your data for all websites"* warning. |
| `scripting` | **Required** | Enables on-demand `browser.scripting.executeScript()` injection into the active tab only. |
| `storage` | **Deferred (v0.2+)** | Added only when Settings / Theme / Presets ([ADR 1](0001-canvas-presets-and-slots.md), [ADR 5](0005-settings-dialog-and-persistence.md), [ADR 7](0007-dark-and-light-mode-toggle.md), [ADR 8](0008-configurable-toolbar-size.md)) ship. Strictly `browser.storage.local` — **never** `storage.sync` so annotations/settings never leave the device. |
| `<all_urls>` / `host_permissions` | **Forbidden** | Unnecessary with `activeTab`; broadens attack surface and AMO scrutiny. |
| `tabs`, `history`, `cookies`, `webRequest`, `clipboardRead`, `notifications` | **Forbidden** | Not needed for core functionality. Restricted-page feedback uses `action.setBadgeText` / `setTitle`. |

### 2. Data, Privacy & Security Posture

- **Offline-first & zero telemetry:** Zero `fetch`, `XMLHttpRequest`, `WebSocket`, analytics, crash reporting, remote fonts, or update pings. Mirrors `ospr/SECURITY_REVIEW.md`.
- **Mandatory AMO declaration:** Declare `browser_specific_settings.gecko.data_collection_permissions: { required: ["none"] }` with `strict_min_version: "140.0"` (enforced by AMO for all new submissions since November 3, 2025). Displayed transparently on the AMO listing, install prompt, and `about:addons`.
- **No keylogging:** Only `Shift` (45° snap / vertical ruler), `Ctrl`/`Meta` (crosshair wheel zoom), and `Escape` (dismiss popup) are inspected locally while Interactive mode or a popup is open. No keystrokes are buffered, stored, logged, or transmitted.
- **No screen capture:** Never calls `tabs.captureVisibleTab()` or reads underlying page pixels, DOM text, form inputs, cookies, or URLs. (Note: even `activeTab` grants temporary URL access in the background, which `ospr-lite` must never read or log.)
- **Content Security Policy (CSP) & DOM safety:** Rely on Firefox MV3's strict default CSP (`script-src 'self'`; no `eval`, no `new Function`, no inline `<script>`, no remote code). Construct all Shadow DOM UI using safe DOM APIs (`createElement`, `textContent`, and `DOMParser` with `"image/svg+xml"` + `importNode` exclusively for static build-bundled SVGs — zero `innerHTML`).
- **GPL-3.0-only & AMO compatibility:** GPLv3 is fully compatible with AMO distribution. Ship verbatim `LICENSE`, `THIRD_PARTY_NOTICES.txt`, an in-extension About section (copyright, no-warranty notice, Corresponding Source link per GPLv3 §§0/4/5(d)/6), and link the public GitHub repository on the AMO listing.

### 3. Packaging, Signing & AMO Source-Code Review Readiness

- **Bundled/transpiled code rule:** Because `ospr-lite` uses TypeScript + `esbuild`, AMO **requires** uploading a separate, reviewable source-code archive alongside the built `.zip`/`.xpi` even when output is unminified.
- **Zero obfuscation:** Strictly prohibit string encryption, control-flow flattening, or opaque identifier mangling. Ship **unminified** `esbuild` output so reviewers can inspect built files directly against source.
- **Reproducible source archive checklist** (`AMO_REVIEWER_NOTES.md`):
  - Exact Ubuntu/Node/npm versions matching `.nvmrc` and `engines.node` in `package.json`.
  - Committed `package-lock.json` and zero post-install network fetches outside `npm ci`.
  - Deterministic build (`scripts/build.mjs`) with no timestamps, absolute paths, or random chunk hashes.
  - Automated CI verification rebuilding inside a clean temp directory from the generated source archive and confirming SHA-256 parity with `dist/`.
- **Signing workflow:** Package via `web-ext build --source-dir dist`; lint with `web-ext lint --source-dir dist`; sign via `web-ext sign` (or AMO Submission API v5) with source archive attached (`--upload-source-code` / Developer Hub upload). Note: Firefox requires all distributed XPIs to be AMO-signed (listed on AMO or unlisted self-distributed).

## Options Considered & Trade-Offs

| Decision Fork | Chosen Option | Alternatives Rejected & Why |
| :--- | :--- | :--- |
| **Repository topology** | **Separate repo (`ospr-lite`)** — clean Python vs. Node toolchains, focused AMO source archives, independent SemVer and CI gates, simpler GPLv3 §6 source tarball. | **Monorepo inside `ospr`:** Shared PRs and single issue tracker are convenient, *but* it pollutes `ospr`'s Python CI/branch protection (`CI Gate`), mixes `node_modules`/Playwright with `hatchling`/PySide6, complicates AMO source archives (must exclude Python code), and couples desktop/extension release tags. *(Git submodule inside `ospr` also rejected for maintenance friction.)* |
| **Overlay rendering engine** | **Dual-layer `<canvas>` (committed + preview)** inside Shadow DOM with pure vector models in RAM — mirrors desktop `UndoRedoHistory` + `QPainter`, handles 10,000+ freehand points at 60 FPS with 2 DOM nodes, clean DPR scaling. | **Pure SVG:** Crisp at any zoom and instant CSS-variable crosshair opacity updates without redraw, *but* thousands of complex freehand paths bloat the DOM tree and degrade Firefox compositing/hit-test speed, and SVG `stroke-dasharray` scaling differs subtly from Qt `QPen`. **Single `<canvas>`:** Simpler markup, *but* forces redrawing every committed stroke on every mouse move while hovering crosshair/ruler. |
| **Language & build pipeline** | **TypeScript + unminified `esbuild`** — strict typing matching `mypy`, clean Vitest unit tests, tiny dependency tree, readable output, deterministic builds. | **Vanilla JS (ES modules, no build step):** Zero bundler and **no AMO source archive required** (fastest review turnaround!), *but* loses compile-time type safety across complex geometry/state/MV3 APIs and complicates SVG inlining & test imports. *(Viable fallback if AMO turnaround ever outweighs TypeScript ergonomics; JSDoc `checkJs` partially mitigates.)* **Vite / WXT + React/Preact:** Much larger dependency/audit tree and heavier reviewer reproduction for a 10-button overlay. |
| **Toolbar action UX** | **`action.onClicked` direct toggle** (no `default_popup`) — matches desktop instant activation in 1 click, immediately grants `activeTab`. | **`default_popup` launcher menu:** Adds an extra click before drawing every time (worse UX), though it offers a cleaner UI for restricted-page messages or quick settings links. *(Can revisit if restricted-page UX needs richer guidance.)* |
| **Content injection model** | **On-demand `activeTab` + `scripting.executeScript`** — least privilege, zero install warning, zero memory overhead on tabs where OSPR Lite is never used. | **Persistent `content_scripts` on `<all_urls>`:** Allows instant drawing without clicking toolbar icon, *but* triggers scary AMO install warnings, consumes memory on every tab, and raises review scrutiny. |
| **Keyboard shortcut defaults** | **Conflict-free `commands` defaults** (`Alt+Shift+O/R/C`, `F2`, `F4`, `F8`) + `openShortcutSettings()` link — respects Firefox reserved keys (`F1/F3/F5/F6/F7`). | **Force `F1`–`F8` defaults:** Exact desktop muscle memory, *but* silently fails on 5 of 8 keys (`F1`, `F3`, `F5`, `F6`, `F7`) because Firefox built-in shortcuts take priority. |
| **Data persistence & presets (future)** | **`browser.storage.local`** (deferred to v0.2) — strictly on-device, easy deletion, zero cloud sync. | **`browser.storage.sync`:** Syncs via Mozilla Account servers, breaking OSPR's strictly offline/zero-network promise and changing `data_collection_permissions` considerations. |

## Consequences, Risks & Mitigations

### Positive

- Expands OSPR reach to Web developers, QA engineers, Wayland users, and locked-down/managed machines with zero install friction via AMO.
- Preserves OSPR's core visual identity, vector-model architecture, privacy-first/offline posture, and `GPL-3.0-only` licensing.
- Keeps `ospr`'s Python CI, packaging, and `SECURITY_REVIEW.md` audit boundary completely clean.
- Unminified deterministic `esbuild` output + `data_collection_permissions: { required: ["none"] }` + `activeTab`-only permissions maximize AMO approval odds and trust.

### Risks & Mitigations

| Risk | Severity | Mitigation |
| :--- | :---: | :--- |
| **Cross-repo drift** (desktop `ospr` updates constants/SVGs/behavior while `ospr-lite` lags) | Medium | Track `source_ospr_commit` and SVG SHA-256 digests in `ospr-lite/UPSTREAM_SYNC.md`; add lightweight PR checklist note in `ospr`; run parity checks on each `ospr-lite` release. |
| **AMO review rejection / delay** (source rebuild mismatch or manifest lint issues) | Medium | Ship unminified deterministic `esbuild` output; commit `package-lock.json` + `.nvmrc`; test clean-room rebuild from source archive in CI; keep `AMO_REVIEWER_NOTES.md` current; run `web-ext lint` on every PR. |
| **`Ctrl + Scroll` zoom interception quirks** (Firefox zooming page or macOS pinch-zoom sending `ctrlKey: true`) | Medium | Register `{ passive: false }` wheel handler strictly inside Interactive Crosshair mode; call `preventDefault()` + `stopPropagation()`; test explicitly on Windows, macOS trackpad, and Linux Firefox in Playwright/manual smoke checks; consider offering toolbar `+`/`−` step buttons as fallback (Open Question #5). |
| **Ruler unit confusion** (physical px vs. CSS px under browser zoom / fractional OS DPI) | Medium | Document DPR/zoom behavior clearly in tooltip/README; decide default unit (CSS px vs. Physical px vs. dual readout) in Open Question #2 before v0.1 implementation. |
| **Host-page interference** (aggressive CSS resets, `pointer-events` capture, fullscreen top-layer video, strict CSP) | Low–Medium | Shadow DOM + `all: initial` + `adoptedStyleSheets`; max `z-index` + optional `popover="manual"` evaluation for fullscreen; verify against strict-CSP test page in Playwright E2E suite. |
| **Solo-maintainer load** (two repos, two ecosystems, dependency/browser updates) | Medium | Keep `ospr-lite` dependency surface tiny (no UI framework, few runtime deps); decouple release schedules; schedule weekly `npm audit` instead of mandatory synchronized releases; prioritize implemented baseline (`v0.1`) before Proposed ADRs (`v0.2+`). |
| **Restricted pages surprising users** (`about:*`, AMO, `pdf.js`, `file://`) | Low | Zero-permission badge (`!`) + descriptive tooltip immediately on blocked click; concise compatibility list on AMO listing and `README.md`. |
| **Firefox API evolution** (future `background.service_worker` support, AMO policy updates) | Low | Isolate WebExtension API calls inside `src/background/` and thin adapters; avoid non-standard APIs; keep `strict_min_version` explicit. |

### Neutral / Follow-up

- Update `adr/README.md` to index ADR 15 and note its relationship to desktop ADRs.
- No existing Python source files, tests, dependencies, or CI workflows in `ospr` are modified by this ADR.

## Open Questions & Bootstrap Next Steps

### Open Questions (for maintainer sign-off before creating `ospr-lite`)

1. **Extension Gecko ID & AMO Publisher Account:** Confirm permanent `browser_specific_settings.gecko.id` (e.g., `ospr-lite@prithvipathania.github.io` — immutable once published on AMO) and confirm copyright holder / privacy contact strings (shared with [ADR 6](0006-about-license-deployment-and-pipa.md)).
2. **Ruler default unit (`CSS px` vs. `Physical px` vs. Dual):** Desktop OSPR reports physical pixels (`logical × devicePixelRatio`). Web devs inspecting pages often expect **CSS pixels** (matching DevTools). Should `ospr-lite` display `Physical px` (strict desktop parity), `CSS px` (web-native), or dual readout (e.g., `120px CSS (180px dev)` when `dpr !== 1`)?
3. **Viewport-fixed vs. document-anchored scroll mode:** Confirm `v0.1` ships strictly **viewport-fixed** (`position: fixed`, matching desktop screen behavior) and whether an optional *"Anchor to Page"* toggle should be scoped for `v0.2`.
4. **Shadow DOM mode (`"open"` vs. `"closed"`):** `"closed"` shields overlay DOM from hostile page scripts; `"open"` simplifies Playwright E2E selectors without test-only build divergence. Confirm preference.
5. **Crosshair zoom fallback buttons & `F2`/`F4`/`F8` defaults:** Confirm proposed non-conflicting shortcuts (`Alt+Shift+O/R/C`, `F2`, `F4`, `F8`) and whether compact `+`/`−` buttons should appear inside the Crosshair right-click flyout for trackpad/touch users whose `Ctrl+Scroll` behaves unexpectedly.
6. **AMO submission automation vs. manual source upload:** Confirm whether `release.yml` will automate signing/source upload via AMO Submission API v5 from day one or start with `web-ext build` + manual Developer Hub submission for the first release (`v0.1.0`) to validate the reviewer checklist.
7. **Target Chromium parity later?** Confirm `ospr-lite` stays **Firefox-only** initially (with `src/core/` kept browser-agnostic so a future Chrome Web Store port remains inexpensive).

### Bootstrap Next Steps (after ADR 15 is Accepted)

1. Resolve Open Questions #1–#7 and record maintainer copyright/privacy contact details (aligning with [ADR 6](0006-about-license-deployment-and-pipa.md)).
2. Create the standalone `PrithviPathania/ospr-lite` repository (`GPL-3.0-only`, root `LICENSE`, `UPSTREAM_SYNC.md`, `README.md`, `SECURITY_REVIEW.md`, `AMO_REVIEWER_NOTES.md`).
3. Scaffold TypeScript + `esbuild` (unminified) + ESLint/Prettier + Vitest + Playwright (Firefox) + `web-ext` + `ci.yml` / `release.yml`, and copy/hash the 12 SVG assets from `ospr/assets/` (plus rasterized PNG action icons).
4. Implement `v0.1.0` core parity (Background toggle + restricted-page badge, Shadow DOM dual-layer canvas, Standby/Interactive toolbar, Freehand/45° line, Ruler, Crosshair + `Ctrl+Scroll` zoom + live opacity, Eraser, Visibility toggles, button-only Undo/Redo, offline About/GPLv3 panel).
5. Run clean-room source-archive rebuild verification and `web-ext lint` with zero errors; execute manual smoke tests on Windows, macOS (trackpad + `⌘`/`Ctrl`), and Linux Wayland Firefox (including strict-CSP page, cross-origin iframe, zoomed page, `file://`, and `about:addons`).
6. Submit `v0.1.0` to AMO (`data_collection_permissions: { required: ["none"] }`) with source archive and `AMO_REVIEWER_NOTES.md`, then update ADR 15 status / link `ospr-lite` from `ospr/README.md`.
