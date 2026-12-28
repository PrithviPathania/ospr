<p align="center">
  <img src="ospr/assets/OSPR%20LOGO.svg" alt="OSPR Logo" width="128" height="128" />
</p>

# OSPR (On Screen Pen Ruler)

[![CI](https://github.com/PrithviPathania/ospr/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/PrithviPathania/ospr/actions/workflows/ci.yml)

OSPR (**On Screen Pen Ruler**) is a minimal, offline desktop screen-drawing and pixel-measurement overlay built with **PySide6** and **pynput**. It provides a click-through full-virtual-desktop transparent canvas paired with a draggable floating toolbar for quick annotations, 45° straight lines, HiDPI physical-pixel ruler measurements, and full-screen crosshair guides.

## Features

- **Transparent Click-Through Overlay**: Covers the full virtual desktop across single or multi-monitor setups and passes mouse events straight through to underlying applications while in Standby mode.
- **Freehand & 45°-Snapped Straight Lines (`Draw`)**: Smooth quadratic-Bezier freehand strokes, or hold `Shift` to snap straight lines to 45° increments. Adjust stroke width (`1 px`–`100 px`, default `3 px`) per stroke via the right-click **Pen Size** slider, mouse wheel scroll *(without `Ctrl`)*, or `Alt + Right-Click` drag (outward enlarges, inward shrinks).
- **Axis-Aligned Physical-Pixel Ruler (`Ruler`)**: Click-drag to draw a horizontal ruler (or hold `Shift` for vertical) with dashed edge guides and a live clamped HUD displaying line length and distances to screen edges in **physical pixels** (`logical px × devicePixelRatio`). Adjust ruler width (`1 px`–`100 px`, default `3 px`) per stroke via the right-click **Ruler Size** slider, mouse wheel scroll *(without `Ctrl`)*, or `Alt + Right-Click` drag; the HUD offset scales automatically to stay clear of wide bars.
- **Full-Screen Crosshair (`Crosshair`)**: Passive dotted cursor guide confined strictly to the clicked display monitor on multi-monitor setups, committing persistent horizontal and vertical alignment lines on click with **`Ctrl + Scroll`** (`1×`–`1800×`, `2 px`–`3600 px` up to full-screen coverage) line-size scaling, a live width preview badge, and a right-click **`0`–`100%` live opacity slider** (updates already-placed crosshairs immediately).
- **Non-Destructive Visibility Toggles (`F5`–`F8`)**: Temporarily hide or show all markings via the toolbar Eye button (`F5`) or hide **Pen** (`F6`), **Rulers** (`F7`), and **Crosshairs** (`F8`) individually via left-anchored right-click menus—without mutating Undo/Redo history; hidden strokes are skipped by the Eraser.
- **Whole-Stroke Eraser (`Eraser`)**: Click or drag to sweep away any visible stroke—including committed crosshairs on the active display—with segment interpolation.
- **Partial-Stroke Section Eraser (`Section Eraser`)**: Drag a swept capsule across any visible stroke to split and erase only the portion inside the radius (materializing crosshairs into bounded segments as needed), committing each drag as a single undoable action. Resize the radius (`2 px`–`200 px`, default `12 px`) via the right-click slider flyout, mouse wheel scroll (without `Ctrl`), or `Alt + Right-Click` drag (outward enlarges, inward shrinks).
- **Command-Pattern Undo / Redo**: Reversible history for drawing, batch erasing, and Clear All.
- **Dark / Light Mode & Configurable Toolbar Size (`Settings → General`)**: Switch live between WCAG-AA **Dark** (default) and **Light** UI chrome across the floating toolbar backgrounds/borders, right-click flyout popups, Ruler/Crosshair HUD pills, and Settings/About dialogs (preserving the original `#1E3A5F` blue toolbar SVG icons, annotation ink colors, and overlay hit-testing). Scale the floating toolbar across four crisp integer-aligned presets—**Small (`0.75×`)**, **Medium (`1.0×`, default)**, **Large (`1.25×`)**, and **Extra Large (`1.5×`)**—or dial any **Custom (`50%`–`250%`)** scale live with the horizontal slider, backed by automatic height/width clamping so every button stays reachable on screen.
- **User-Configurable Global Keybinds (`Settings → Keybinds`, ADR 17)**: Rebind any of OSPR's eight global actions (defaults `F1`–`F8`) live to `F1`–`F20` or validated non-Shift modifier chords (`Ctrl`/`Alt`/`Meta` + optional `Shift` + `F1`–`F20`/`A`–`Z`/`0`–`9`), persisted inside `settings.json` with strict allowlist enforcement (rejects bare printable keys, Shift-only chords, `Space`/`Tab`/`Enter`/`Backspace`/`Delete`/`Escape`, OS-reserved shortcuts, and `Ctrl+Z`/`Ctrl+Y`), duplicate conflict detection, automatic listener suspension during capture, live tooltip/popup label sync, per-action resets, and one-click `"Reset Keybinds to Defaults"`.
- **Canvas Presets, 10 Quick-Load Slots & `.ospr.json` Export/Import (ADR 1)**: Save, rename, overwrite (with inline confirmation), export, clear, and zero-latency hot-load up to 10 local presets via the **Presets** panel (`2×5` grid with vector-only RAM thumbnails — **never** desktop screenshots). Loading any slot or imported `.ospr.json` file is fully undoable via `ReplaceStrokesCommand` and applies saved `tool_config` parameters (`eraser_radius`, `crosshair_opacity`, `section_eraser_radius`, `pen_line_width`, `ruler_line_width`). Supports local focus-only keys `1`–`9` and `0` without adding global hotkeys.
- **Modeless Settings, Keybinds, Build Display, Offline About & Diagnostics (`Settings`, ADRs 5, 6, 9 & 11)**: Click the bottom **Settings** gear button to open a single-instance modeless `SettingsDialog` (automatically transitioning the overlay to click-through Standby and hiding when an interactive tool activates). Includes atomic per-user JSON persistence (`settings.json`, zero Windows Registry / `QSettings`), live **Theme** and **Toolbar Size** controls, interactive **Keybinds** customization + read-only local modifier reference, build/runtime metadata (`short_label()` in the footer, full version/build/runtime lines + **Copy Build Info** in **About**, and `distribution`/`BUILD_CHANNEL` in **Deployment & Platform**), a strictly offline **About** tab with bundled GPLv3 `LICENSE.txt`, `THIRD_PARTY_NOTICES.txt`, and **Privacy & PIPA** disclosure, plus an **About → Diagnostics** sub-tab with opt-in verbose logging, redacted manual ZIP support export, and one-click **Clear Logs**.

## Installation

### Native Desktop Packages (GitHub Releases — ADR 10)

Self-contained native bundles (built with PyInstaller `--onedir` and pruned unused Qt modules) are published on [GitHub Releases](https://github.com/PrithviPathania/ospr/releases):

- **Windows (`x86_64`):** Portable `.zip` or per-user Inno Setup installer (`ospr-<version>-windows-x86_64-setup.exe`, installing to `%LOCALAPPDATA%\Programs\OSPR` without UAC elevation and preserving `%LOCALAPPDATA%\OSPR\` across upgrades).
- **macOS (`arm64`):** `.dmg` / `.zip` containing `OSPR.app` (requires granting Accessibility permission under **System Settings → Privacy & Security → Accessibility** for global hotkeys; no Screen Recording permission needed).
- **Linux (`x86_64`, X11):** `.tar.gz` archive containing `OSPR/`, an `ospr.desktop` launcher, and `ospr.svg` icon (X11 required for global hotkeys).
- **Python packages:** Standard `wheel` (`.whl`) and `sdist` (`.tar.gz`) are also attached to each release alongside the tagged GPLv3 Section 6 Source Code archive.

#### Verifying Downloads & Phase 0 Unsigned-Binary Guidance

Every release publishes a unified `SHA256SUMS.txt` and GitHub Actions SLSA build-provenance attestations (`actions/attest-build-provenance`):

```bash
# Linux / macOS SHA-256 verification
sha256sum -c SHA256SUMS.txt   # or: shasum -a 256 -c SHA256SUMS.txt

# Windows (PowerShell) SHA-256 verification
Get-FileHash .\ospr-<version>-windows-x86_64-setup.exe -Algorithm SHA256

# Optional SLSA build provenance check via GitHub CLI
gh attestation verify <downloaded-file> --repo PrithviPathania/ospr
```

- **Phase 0 unsigned builds:** Until Phase 1 commercial Windows code-signing and Apple Developer notarization credentials are provisioned, native binaries are unsigned. Windows SmartScreen ("Windows protected your PC" → *More info* → *Run anyway*) and macOS Gatekeeper may display an unrecognized-developer warning on first launch, and macOS may require re-authorizing Accessibility permission after an upgrade. Always verify `SHA256SUMS.txt` before running.
- **Strictly offline manual updates:** OSPR has zero background network checks and no auto-updater. Compare your running build in **Settings → About** (or `ospr --version`) against GitHub Releases and install the newer version over your existing installation; your local `settings.json` and `presets/` are preserved automatically.

### Running from Source

#### Prerequisites

- **Python 3.11+**
- Runtime dependencies in `requirements.txt` (`PySide6-Essentials==6.12.0`, `pynput==1.8.2`)

#### Setup

Clone the repository and install dependencies inside a virtual environment:

```bash
# Windows (PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

```bash
# macOS / Linux
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Running OSPR & CLI Flags

**Running the app:** `python run.py` (or `python -m ospr`, or `ospr` when installed from a wheel)

```bash
python run.py
```

**Supported CLI flags (ADRs 9, 10 & 11):**

| Flag | Behavior |
| :--- | :--- |
| `--version` / `-V` | Prints privacy-safe OSPR version, build metadata (`commit`, `channel`, `date`, `mode`), runtime versions (`Python`, `PySide6`, `Qt`, `pynput`), and OS/architecture summary and exits `0` immediately—even in headless environments without a display server or Accessibility permissions. |
| `--version-output <FILE>` | Writes the same version and build metadata to `<FILE>` (UTF-8) and exits `0` (useful for windowed `console=False` frozen builds where `stdout` is detached). |
| `--debug-log` | Enables verbose `DEBUG` diagnostic logging (plus `stderr` output and `crash.log` native signal capture) for the **current session only**, without modifying `settings.json`. |

### Running Tests

Headless tests require no GUI or display server:

```bash
pip install pytest
pytest tests/test_headless.py -v
```

To run the full test suite (including Qt widget/integration tests):

```bash
pytest -v
```

## Hotkeys

OSPR listens globally for **only eight user-configurable actions** (defaulting to `F1`–`F8`) on a background daemon thread via `pynput`. All other keystrokes are ignored immediately and are never stored or logged. Rebind any action live in **Settings → Keybinds** to **`F1`–`F20`** or a validated non-Shift modifier chord (`Ctrl`/`Alt`/`Meta` + optional `Shift` + `F1`–`F20`/`A`–`Z`/`0`–`9`). Bare printable keys, Shift-only chords, `Space`/`Tab`/`Enter`/`Backspace`/`Delete`/`Escape`, OS-reserved shortcuts (`Alt+F4`, `Cmd/Meta+Q`, `Ctrl+Alt+Delete`, `Alt+Tab`, `Meta+Tab`), and `Ctrl+Z`/`Ctrl+Y`/`Meta+Z`/`Meta+Y` are strictly rejected.

| Hotkey / Modifier | Scope | Action |
| :--- | :--- | :--- |
| **`F1`** | Global | Toggle **Draw** mode (press again to return to Standby / click-through) |
| **`F2`** | Global | Toggle **Ruler** mode (press again to return to Standby / click-through) |
| **`F3`** | Global | **Clear All** strokes on the canvas (undoable via the toolbar Undo button) |
| **`F4`** | Global | Toggle **Full-Screen Crosshair** mode (press again to return to Standby) |
| **`F5`** | Global | Toggle **Hide All Markings** (non-destructive; preserves per-category visibility and Undo/Redo history) |
| **`F6`** | Global | Toggle **Hide Pen** (hides/shows freehand and straight-line strokes) |
| **`F7`** | Global | Toggle **Hide Rulers** (hides/shows axis-aligned ruler strokes) |
| **`F8`** | Global | Toggle **Hide Crosshairs** (hides/shows committed crosshair strokes) |
| **`Shift`** *(held)* | While dragging in **Draw** | Snap straight line to the nearest **45°** angle |
| **`Shift`** *(held)* | While dragging in **Ruler** | Switch ruler orientation from **horizontal** to **vertical** (supports mid-drag toggling) |
| **`Scroll`** *(without `Ctrl`)* | While in **Draw** | Adjust **Pen Size** in `±1 px` steps (`1 px`–`100 px`, default `3 px`) and update the brush preview ring and slider live |
| **`Alt + Right-Click Drag`** | While in **Draw** | Resize **Pen Size** live without drawing a stroke (drag outward to enlarge, inward to shrink; press `Esc` to cancel) |
| **`Scroll`** *(without `Ctrl`)* | While in **Ruler** | Adjust **Ruler Size** in `±1 px` steps (`1 px`–`100 px`, default `3 px`) and update the slider live |
| **`Alt + Right-Click Drag`** | While in **Ruler** | Resize **Ruler Size** live without placing a ruler (drag outward to enlarge, inward to shrink; press `Esc` to cancel) |
| **`Ctrl + Scroll`** *(or `⌘ / Ctrl + Scroll` on macOS)* | While in **Crosshair** | Scale committed crosshair line size up/down (`1×`–`1800×`, `2 px`–`3600 px` up to full-screen coverage); resets to `1×` (`2 px`) when leaving Crosshair mode |
| **`Scroll`** *(without `Ctrl`)* | While in **Section Eraser** | Adjust section-eraser radius in `±2 px` steps (`2 px`–`200 px`, default `12 px`) and update the preview ring and slider live |
| **`Alt + Right-Click Drag`** | While in **Section Eraser** | Resize section-eraser radius live without erasing strokes (drag outward to enlarge, inward to shrink; press `Esc` to cancel) |

| **`1`–`9` / `0`** | **Presets Panel** *(focused only)* | Quick-load Slot `1`–`9` (or Slot `10` with `0`) locally from RAM cache without global hooks |

> **Note on Undo / Redo:** By design, **Undo** and **Redo** have no keyboard shortcuts (`Ctrl+Z` / `Ctrl+Y` are intentionally unbound) and are triggered exclusively by clicking the **Undo** and **Redo** buttons on the floating toolbar. This avoids conflicting with shortcuts in underlying applications.

## Toolbar Usage

When OSPR launches, a frameless, always-on-top **Floating Toolbar** appears along the right edge of your primary screen.

- **Move the toolbar**: Click and drag anywhere on the toolbar background or top drag handle.
- **Standby vs. Interactive mode**:
  - When **Pointer / Standby** is active (checked with a neutral slate highlight and no drawing tool selected), the overlay is in **Standby** mode and completely click-through so you can interact normally with other windows while annotations remain visible.
  - Clicking any tool button (or pressing `F1`, `F2`, or `F4`) activates that tool and switches the overlay into **Interactive** mode. To return to Standby from the toolbar, either click the **Pointer / Standby** button or click the currently active tool button again.

| Button | Tool / Action | Description |
| :---: | :--- | :--- |
| <img src="ospr/assets/dotsDragHandle.svg" alt="Drag Handle" width="20" height="20" /> | Drag Handle | Drag to reposition the floating toolbar anywhere on screen. |
| <img src="ospr/assets/pointer.svg" alt="Pointer / Standby" width="20" height="20" /> | **Pointer / Standby** | Deselects any active tool and returns the overlay to click-through Standby mode. Highlighted in neutral slate whenever Standby is active. |
| <img src="ospr/assets/draw.svg" alt="Draw" width="20" height="20" /> | **Draw** (`F1`) | Click-drag for smooth freehand drawing; hold `Shift` for 45°-snapped straight lines. Adjust width (`1 px`–`100 px`, default `3 px`) via the **right-click Pen Size slider**, **scroll** *(without `Ctrl`)*, or **`Alt + Right-Click` drag**. **Right-click** also opens **Hide Pen (`F6`)**. |
| <img src="ospr/assets/ruler.svg" alt="Ruler" width="20" height="20" /> | **Ruler** (`F2`) | Click-drag a horizontal ruler; hold `Shift` for vertical. Live HUD reports `Length`, `Left`/`Right` (or `Top`/`Bottom`) distances in physical pixels. Adjust width (`1 px`–`100 px`, default `3 px`) via the **right-click Ruler Size slider**, **scroll** *(without `Ctrl`)*, or **`Alt + Right-Click` drag**. **Right-click** also opens **Hide Rulers (`F7`)**. |
| <img src="ospr/assets/crosshair.svg" alt="Crosshair" width="20" height="20" /> | **Crosshair** (`F4`) | Displays a passive dotted crosshair confined strictly to the hovered/clicked display; hold `Ctrl + Scroll` to scale stamped line thickness (`2 px`–`3600 px`) and click to stamp. **Right-click** for the **`0`–`100%` live opacity slider** (updates already-placed crosshairs immediately) and **Hide Crosshairs (`F8`)** checkbox. |
| <img src="ospr/assets/eraserFull.svg" alt="Whole-Stroke Eraser" width="20" height="20" /> | **Eraser (Whole Stroke)** | Click or drag over any visible stroke (freehand, straight line, ruler, or crosshair on the active display) to delete the entire stroke as a single undoable action. Distinguished by three stars near the tip. Hidden markings are never erased. |
| <img src="ospr/assets/eraser.svg" alt="Section Eraser" width="20" height="20" /> | **Section Eraser** | Drag across visible strokes to erase only the sections inside the circular radius (`2 px`–`200 px`, default `12 px`) using continuous capsule sweeping. **Right-click** for the **Section Eraser Radius** slider, **scroll** (without `Ctrl`), or hold **`Alt + Right-Click` and drag** outward/inward to resize live. Each drag is a single undoable action; hidden markings are never erased. |
| <img src="ospr/assets/eye.svg" alt="Hide All Markings" width="20" height="20" /> | **Hide All Markings** (`F5`) | Non-destructively hides or restores all markings on screen (switches between open-eye and closed-eye icons) without affecting active tool selection, per-category hide flags, or Undo/Redo history. |
| <img src="ospr/assets/undo.svg" alt="Undo" width="20" height="20" /> | **Undo** | Reverts the last draw, erase batch, or Clear All action. Dimmed when unavailable. |
| <img src="ospr/assets/redo.svg" alt="Redo" width="20" height="20" /> | **Redo** | Reapplies the last undone action. Automatically cleared when any new action starts. |
| <img src="ospr/assets/clear.svg" alt="Clear All" width="20" height="20" /> | **Clear All** (`F3`) | Clears all strokes on the canvas as a single undoable command. |
| <img src="ospr/assets/presets.svg" alt="Presets" width="20" height="20" /> | **Presets** | Opens the always-on-top **Presets & Quick-Load Slots** (`2×5` grid) panel in Standby mode. Supports vector-only previews, local `1`–`9`/`0` hot-loading, and `.ospr.json` export/import. Intentionally has no global hotkey. |
| <img src="ospr/assets/settings.svg" alt="Settings" width="20" height="20" /> | **Settings** | Opens the modeless **Settings** dialog (**General**, **Keybinds**, and **About**) and transitions the overlay to click-through Standby mode. Intentionally has no global hotkey. |

## App Guide

Every feature below is shown rendered directly with OSPR's overlay, floating toolbar, and right-click flyout popups over a synthetic calibration grid.

### 1. Floating Toolbar & Click-Through Standby

Drag the top handle (or toolbar background) to place the palette anywhere on screen. When **Pointer / Standby** is highlighted in slate, the canvas is completely click-through while your annotations stay visible; clicking any tool (or pressing `F1`, `F2`, or `F4`) switches into Interactive mode, and clicking the active tool again (or clicking **Pointer / Standby**) returns to Standby. **Undo** and **Redo** remain dimmed whenever their respective history stacks are empty.

![OSPR Floating Toolbar overview showing Standby mode, 12-button layout with bottom Presets and Settings buttons, Interactive mode with enabled Undo/Redo, and Hide All active state](docs/images/guide/01-floating-toolbar-overview.png)

### 2. Freehand Pen & 45°-Snapped Straight Lines (`F1`)

Select **Draw** (`F1`) and click-drag to sketch smooth quadratic-Bezier freehand strokes. Hold **`Shift`** while dragging—including mid-drag toggling—to snap crisp straight lines to the nearest 45° angle (`0°`, `±45°`, `±90°`, `±135°`, `180°`).

![OSPR Draw tool demonstrating smooth red quadratic-Bezier freehand strokes alongside amber Shift-snapped 45-degree straight lines](docs/images/guide/02-draw-freehand-and-straight-lines.png)

### 3. Axis-Aligned Physical-Pixel Ruler (`F2`)

Select **Ruler** (`F2`) and click-drag to measure horizontal spans, or hold **`Shift`** (even mid-drag) to switch to vertical orientation. Dashed guide lines extend to the active monitor's edges while the clamped HUD reports **`Length`** and **`Left`/`Right`** (or **`Top`/`Bottom`**) distances in **physical pixels** (`logical px × devicePixelRatio`).

![OSPR Axis-Aligned Ruler showing horizontal drag with Left/Right guides and Shift vertical drag with Top/Bottom guides and physical-pixel HUD pills](docs/images/guide/03-ruler-horizontal-and-vertical.png)

### 4. Full-Screen Crosshair & `Ctrl + Scroll` Zoom (`F4`)

Select **Crosshair** (`F4`) for a passive dotted cursor guide that stamps persistent alignment lines on left-click. Hold **`Ctrl + Scroll`** (`⌘ / Ctrl + Scroll` on macOS) to step line thickness across 21 discrete levels from **`1×` (`2 px`)** through **`25×` (`50 px`)** up to **`1800×` (`3600 px` full-screen coverage)** with a live scaled preview and clamped zoom HUD pill. Leaving Crosshair mode or returning to Standby automatically resets zoom to `1×` (`2 px`).

![OSPR Full-Screen Crosshair comparing standard 1x (2 px) guide on the left with Ctrl+Scroll zoomed 25x (50 px) lines and zoom HUD badge on the right](docs/images/guide/04-crosshair-standard-and-zoom.png)

### 5. Right-Click Flyout Menus & Live Crosshair Opacity

Right-click **Crosshair**, **Draw**, or **Ruler** on the toolbar to open a frameless, left-anchored flyout menu (which automatically flips to the right near the left screen edge) without changing your active tool or Standby mode; press `Esc` or click outside to dismiss.

- **Crosshair right-click menu**: Adjust the **`0`–`100%` Crosshair Opacity** slider (default `86%`) to dim or brighten **both already-placed crosshairs and the live cursor preview in real time** without mutating Undo/Redo history, or toggle **Hide Crosshairs (`F8`)**.
- **Draw & Ruler right-click menus**: Adjust **`1 px`–`100 px` Pen Size** / **Ruler Size** (default `3 px`) for subsequent strokes without mutating Undo/Redo history, or toggle **Hide Pen (`F6`)** and **Hide Rulers (`F7`)** independently.

![OSPR right-click flyout menus comparing 30% live crosshair opacity over the grid versus 100% opaque, alongside Crosshair opacity and Draw/Ruler size slider flyout popups](docs/images/guide/05-right-click-flyout-and-opacity.png)

### 6. Non-Destructive Marking Visibility Toggles (`F5`–`F8`)

Temporarily declutter your screen without losing any annotations or history:

- **Selective category hiding (`F6` / `F7` / `F8` or right-click checkboxes)**: Hide **Pen**, **Rulers**, or **Crosshairs** individually while keeping other categories visible.
- **Hide All Markings (`F5` or toolbar Eye button)**: Switches between the open-eye and purple closed-eye icons to hide every marking at once while preserving your active tool, individual category flags, and Undo/Redo stacks. While Hide All is active, right-click menus display a muted *"All markings hidden (F5)"* note.
- **Smart safety**: The Eraser skips hidden strokes so you never delete invisible markings by accident, and committing a new stroke in a hidden category automatically unhides that category (and Hide All) so your new stroke is immediately visible.

![OSPR non-destructive visibility toggles progression: All Markings Visible, Selective Hide (F8) hiding crosshairs only, and Hide All (F5) with purple closed-eye button and preserved Undo history](docs/images/guide/06-visibility-toggles-hide-all-and-selective.png)

### 7. Multi-Monitor Single-Screen Crosshair Bounds

On multi-monitor setups, passive crosshair previews, stamped crosshairs (from `2 px` standard lines up to `3600 px` full-screen bands), and Eraser hit-testing are strictly confined to the display where the crosshair was placed—leaving adjacent monitors completely untouched with zero pixel bleed across monitor seams.

![OSPR dual-monitor synthetic grid showing 2 px, 50 px, and 3600 px crosshairs stamped on Monitor 1 clipped cleanly at the Monitor 1 / Monitor 2 seam with zero bleed](docs/images/guide/07-single-screen-crosshair-bounds.png)

### 8. Whole-Stroke Eraser & Undo / Redo History (`F3`)

Select **Eraser (Whole Stroke)** (distinguished by the three-star eraser icon) to display a dashed red `18 px` hit-radius ring around the pointer. Click or drag across any visible stroke—freehand curves, straight lines, rulers, or crosshairs on the active monitor—to sweep them away as a **single undoable batch**. Click **Undo** or **Redo** on the toolbar (intentionally button-only so `Ctrl+Z`/`Ctrl+Y` stay free for underlying apps), or press **`F3`** / **Clear All** to clear the canvas as one reversible command.

![OSPR Whole-Stroke Eraser workflow with the three-star eraser icon active, 18 px dashed red cursor ring sweeping across mixed strokes on the left, and deleted whole strokes ready for single-click Undo on the right](docs/images/guide/08-eraser-and-undo-redo.png)

### 9. Partial-Stroke Section Eraser & Radius Controls

Select **Section Eraser** (the original eraser icon, directly below the three-star **Whole-Stroke Eraser** button) to display a dual amber/white preview ring (default `12 px`). Dragging sweeps a continuous capsule across visible freehand curves, straight lines, axis-aligned rulers, and crosshairs—materializing crosshairs into bounded `CrosshairSegmentStroke` segments while preserving monitor bounds, live opacity, and visibility toggles—with zero scalloped remnants, committing every split in a drag as a single undoable `ReplaceStrokesCommand`. Resize the radius smoothly between **`2 px` and `200 px`** using any of three synced controls:

- **Right-click UI slider:** Right-click **Section Eraser** on the toolbar to open the left-anchored **Section Eraser Radius** slider flyout without toggling the active tool (`Esc` dismisses).
- **Mouse-wheel scroll:** While **Section Eraser** is active, scroll the mouse wheel *(without `Ctrl`)* to adjust the radius in `±2 px` steps.
- **`Alt + Right-Click` drag:** While **Section Eraser** is active, hold `Alt` + Right-Click and drag **outward** to enlarge or **inward** to shrink the preview ring live without erasing strokes (`Esc` cancels and restores the starting radius).

![OSPR Section Eraser workflow comparing the default 12 px dual amber/white ring and sweep path on the left with clean partial vector cuts, materialized crosshair segments, resized 34 px ring, and open Section Eraser Radius slider next to both distinct eraser icons on the right](docs/images/guide/09-section-eraser-and-radius-controls.png)

### 10. Pen & Ruler Sizing Controls (ADR 16)

Both **Draw** (`F1`, freehand curves and `Shift`-snapped straight lines) and **Ruler** (`F2`, horizontal and vertical) support independent per-stroke sizing from **`1 px` to `100 px`** (default `3 px`). Resizing applies only to new strokes, preserves existing annotations and Undo/Redo fidelity, keeps wide strokes fully erasable by both whole-stroke and section erasers, and automatically scales the ruler HUD offset so labels never collide with thick bars. Adjust size with any of three synchronized controls:

- **Right-click UI slider:** Right-click **Draw** or **Ruler** on the toolbar to open the left-anchored **Pen Size** or **Ruler Size** slider flyout without toggling the active tool (`Esc` dismisses).
- **Mouse-wheel scroll:** While **Draw** or **Ruler** is active, scroll the mouse wheel *(without `Ctrl`)* to adjust stroke width in `±1 px` steps.
- **`Alt + Right-Click` drag:** While **Draw** or **Ruler** is active, hold `Alt` + Right-Click and drag **outward** to enlarge or **inward** to shrink the live diameter-matched preview ring without committing a stroke (`Esc` cancels and restores the starting width).

![OSPR Pen and Ruler Sizing showcase showing 1 px to 24 px freehand and straight-line strokes with a 24 px brush preview ring, 1 px to 22 px rulers with scaled HUD offset clearing the bar, and right-click Pen Size and Ruler Size sliders beside the floating toolbar](docs/images/guide/10-pen-and-ruler-sizing.png)

### 11. Settings Dialog & Persistent Configuration (ADR 5)

Click the bottom **Settings** gear button on the floating toolbar (below the second horizontal separator) to open OSPR's single-instance, modeless **Settings** dialog. Opening Settings automatically returns the overlay to click-through **Standby** mode so pointer input is never blocked; activating any interactive drawing tool (via the toolbar or `F1`/`F2`/`F4`) automatically hides Settings, while visibility hotkeys (`F5`–`F8`) keep it open.

- **Local JSON persistence (`settings.json`):** Preferences are stored strictly as bounded UTF-8 JSON (`≤ 256 KiB`, written atomically via same-directory temp file + `Path.replace()`) inside Qt's standard per-user configuration directory (`<config_root>/OSPR/`, e.g., `%LOCALAPPDATA%\OSPR` on Windows, `~/Library/Application Support/OSPR` on macOS, `~/.config/OSPR` on Linux). The folder is created lazily only when a preference is saved, and OSPR never uses `QSettings` or the Windows Registry (`winreg`).
- **Instant-apply & Reset to Defaults:** Changes take effect immediately without restarting OSPR and never mutate `UndoRedoHistory`. Clicking **Reset to Defaults** restores default preferences (`Dark` theme and `Medium` toolbar size) in `settings.json` while preserving canvas annotations and saved preset slots.

![OSPR Settings dialog open on the General tab showing live Dark and Light theme toggle, 4-step Toolbar Size selector, local settings.json path, Reset to Defaults button, and compact version/Close footer](docs/images/guide/11-settings-general.png)

### 12. Customizable Global Keybinds & Local Controls Reference (ADR 17)

Open **Settings → Keybinds** to customize any of OSPR's eight global hotkeys (`F1`–`F20` or validated non-Shift `Ctrl`/`Alt`/`Meta` chords) with live thread-safe rebinding, instant persistence in `settings.json`, and zero app restart required:

- **Recording-safe capture:** Clicking any recorder button temporarily suspends `GlobalHotkeyListener` so pressing `F1`–`F8` captures inside the button rather than toggling overlay tools or hiding Settings. Press `Escape` to cancel without closing Settings; focus loss, tab switching, or closing Settings always resumes listening.
- **Strict allowlist & conflict detection:** Bare printable keys, Shift-only chords, `Space`/`Tab`/`Enter`/`Backspace`/`Delete`/`Escape`, OS-reserved shortcuts (`Alt+F4`, `Cmd/Meta+Q`, `Ctrl+Alt+Delete`, `Alt+Tab`, `Meta+Tab`), and `Ctrl+Z`/`Ctrl+Y`/`Meta+Z`/`Meta+Y` are rejected with inline messages. Colliding bindings show which action already owns the key without silently stealing it.
- **Dynamic UI sync & resets:** Toolbar tooltips and right-click flyout labels (e.g., *"Hide Pen (F10)"*, *"All markings hidden (F11)"*) update immediately. Use per-action **Reset** buttons or **Reset Keybinds to Defaults** to restore `F1`–`F8` without affecting saved presets or `UndoRedoHistory`. Canvas/tool local modifiers (`Shift`, `Ctrl + Scroll`, `Alt + Right-Drag`, `Escape`) and **Presets Panel** `1`–`9` / `0` keys remain clearly separated below in read-only sections.

![OSPR Settings Keybinds tab showing customizable Global Hotkeys with live chord binding and conflict warning alongside separated read-only Canvas, Tool, and Presets controls](docs/images/guide/12-settings-keybinds.png)

### 13. Offline About, Build Display, License, Deployment & Privacy / PIPA Notice (ADRs 6, 9 & 10)

Open **Settings → About** for a strictly offline native Qt summary (zero `QWebEngineView`, zero background network requests) featuring:

- **Header, Build Metadata & Project Links (ADR 9):** High-contrast 64×64 OSPR logo, concise `short_label()` version pill (also displayed in `SettingsDialog`'s bottom-left footer), selectable Build/Runtime/Platform metadata lines (`commit`, `channel`, `date`, `mode`, Python/PySide6/Qt/pynput versions, and privacy-minimal OS/architecture summary), **Copy Build Info** button (writes `detailed_text()` to clipboard with `"Copied"` feedback), **Home Page** ([https://ospr-web.vercel.app/](https://ospr-web.vercel.app/)), and **Source Code** ([https://github.com/PrithviPathania/ospr](https://github.com/PrithviPathania/ospr)) rendered as selectable plain text and explicit user-click links.
- **License & Third-Party Notices:** GPLv3 Appropriate Legal Notices (copyright, *ABSOLUTELY NO WARRANTY* per GPLv3 Sections 15–16, redistribution terms, Source Code) above the full bundled verbatim `LICENSE.txt`, plus curated `THIRD_PARTY_NOTICES.txt` (`PySide6-Essentials`, `shiboken6`, `pynput`, and `six` MIT notice) loaded via `importlib.resources`.
- **Deployment & Platform (ADR 10):** Displays the active `Distribution Mode` (`frozen` vs `source/package`) and `Build Channel` (`dev`, `nightly`, `rc`, `release`) above runtime prerequisites, Windows UIPI & per-user installer notes, macOS Accessibility notes, Linux X11/Wayland notes, offline update verification guidance, and the GPLv3 Section 6 binary redistribution checklist.
- **Privacy & PIPA:** Displays the resolved local configuration directory with a **Copy Path** button, honest disclosure of OS input scope, local JSON persistence, and OS-standard rotating diagnostic log storage/retention/redaction rules, full user deletion control, maintainer privacy contact, and a non-legal-advice disclaimer.

![OSPR Settings About tab on the License sub-tab showing the high-contrast 64x64 logo, Build and Runtime header lines, Copy Build Info button, 5 sub-tabs, GPLv3 Appropriate Legal Notices, and bundled LICENSE.txt](docs/images/guide/13-settings-about-license.png)

![OSPR Settings About tab on the Deployment and Platform sub-tab showing packaged build metadata, Distribution Mode, Build Channel, and platform notes](docs/images/guide/20-settings-about-deployment-build-info.png)

![OSPR Settings About tab on the Privacy and PIPA sub-tab showing the local configuration folder, Copy Path button, and local config and diagnostic log disclosures](docs/images/guide/14-settings-about-privacy.png)

### 14. Dark / Light Mode Toggle (ADR 7)

Switch between **Dark** (default) and **Light** UI chrome live from **Settings → General → Theme**. Colors are authored in a centralized WCAG-AA `ThemePalette` (`ospr/settings/theme.py`) and applied strictly to OSPR UI chrome—never globally via `QApplication.setStyleSheet()`—so annotation ink colors (`Draw`, `Straight Line`, `Ruler`, `Crosshair`), passive guides, eraser rings, and the overlay's `QColor(0, 0, 0, 1)` click-capture fill stay completely invariant.

- **Original blue toolbar icons preserved:** All 14 toolbar and drag-handle SVGs (including `eye.svg`, `eyeClosed.svg`, `dotsDragHandle.svg`, `presets.svg`, and `settings.svg`) keep their original `#1E3A5F` blue artwork while button, handle, and separator backgrounds/borders switch between Dark and Light mode.
- **Frameless Light-mode visibility:** Light mode pairs a soft translucent slate-white surface with crisp dark-slate borders so the floating toolbar, right-click flyout popups, and Ruler/Crosshair HUD pills remain sharply visible even over pure-white windows.
- **About tab contrast:** `OSPR LOGO.svg` re-tints from high-contrast `#93c5fd` in Dark mode to brand navy `#1b365d` in Light mode, and rich-text links shift to `#1d4ed8` in Light mode for WCAG AA readability.

![Side-by-side comparison of OSPR Dark mode over a dark grid and Light mode over a pure-white backdrop showing original blue SVG icons, crisp Light-mode borders, Draw/Crosshair/Section Eraser flyout popups, and Ruler/Crosshair HUD pills](docs/images/guide/15-dark-vs-light-mode-chrome.png)

![Side-by-side Light-mode Settings dialog showing the General tab with live Theme/Size controls and automatic screen-height step-down notice alongside the About License sub-tab with dark-navy logo and WCAG-contrast links](docs/images/guide/16-settings-light-and-about-themes.png)

### 15. Configurable Toolbar Size & Responsive Clamping (ADR 8)

Adjust the floating toolbar live from **Settings → General → Toolbar Size** across four integer-aligned logical-pixel presets—or choose **Custom** and drag the **`50%`–`250%` Custom Scale slider** (`1%` steps, `PageUp`/`PageDown` `5%` steps)—without touching `QT_SCALE_FACTOR`, overlay geometry, `RulerTool` physical-pixel math, eraser radii, or `SettingsDialog` DPI scaling:

| Preset / Range | Scale | Button / Icon | Drag Handle | Margin / Spacing / Separator | 12-Button Size |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Custom Min** | `50%` (`0.50×`) | `24×24` / `14 px` | `24×12` | `4` / `3` / `1 px` | `32×352 px` |
| **Small** | `75%` (`0.75×`) | `34×34` / `20 px` | `34×14` | `6` / `4` / `1 px` | `46×492 px` |
| **Medium** *(default)* | `100%` (`1.00×`) | `46×46` / `28 px` | `46×18` | `8` / `6` / `2 px` | `62×674 px` |
| **Large** | `125%` (`1.25×`) | `58×58` / `34 px` | `58×22` | `10` / `8` / `2 px` | `78×854 px` |
| **Extra Large** | `150%` (`1.50×`) | `68×68` / `40 px` | `68×26` | `12` / `9` / `2 px` | `92×996 px` |
| **Custom Max** | `250%` (`2.50×`) | `115×115` / `70 px` | `115×45` | `20` / `15` / `4 px` | `155×1683 px` |

- **Edge-case guardrails:** The **`50%` floor** preserves a `24×24 px` minimum clickable target (WCAG 2.2 SC 2.5.8), keeps the drag handle `>= 12 px` tall, and prevents icon clipping inside buttons or handles. The **`250%` ceiling** renders crisp vector SVGs at up to `115×115 px` on large/4K monitors while smooth `1%` viewport height/width clamping keeps every button—including **Settings**—reachable on shorter displays without overwriting your saved preference.
- **Unified theme + size composition:** Switching themes never resets button dimensions or border radii, and resizing never overwrites theme colors. Open right-click flyout popups dismiss cleanly on resize so they never drift off misaligned buttons.
- **Viewport-aware placement & automatic step-down:** Initial placement uses `QScreen.availableGeometry()` (respecting taskbars and docks). Growing a right-docked toolbar expands **leftward** instead of clipping off-screen, dragging across monitors re-clamps on release, and unplugging or shrinking a display automatically clamps the *effective* size (stepping presets down to **Small** or custom percentages smoothly down to **50%**) while keeping your *requested* setting saved in `settings.json`—displaying an inline notice in Settings until you return to a taller screen.

![OSPR Floating Toolbar rendered side-by-side from Custom 50% (32x325) through Small, Medium, Large, Extra Large, and Custom 200% (124x1244) logical pixel sizes with crisp scaled original blue SVG icons](docs/images/guide/17-toolbar-size-presets.png)

### 16. Canvas Presets, 10 Quick-Load Slots & `.ospr.json` Export/Import (ADR 1)

Click the **Presets** button in the floating toolbar's bottom utility group (directly above **Settings**) to open the always-on-top `2×5` **Presets & Quick-Load Slots** panel. Opening the panel or launching a modal export/import file dialog automatically switches the overlay to click-through **Standby** mode so clicks are never blocked.

- **Local storage & strict schema (`presets/`):** Slots are stored strictly inside `<config_dir>/presets/` using fixed filenames `slot_01.ospr.json`–`slot_10.ospr.json` (created lazily on first explicit save only; never path-traversal-prone). Files use versioned UTF-8 JSON (`schema_version = 1`, `5 MiB` cap, max `10,000` strokes and `100,000` points, exact primitive and finite-number validation) covering all six stroke models (`freehand`, `straight_line`, `axis_aligned_ruler`, `fullscreen_crosshair`, `crosshair_segment`, and `carved`) plus extensible `tool_config` (`eraser_radius`, `crosshair_opacity`, `section_eraser_radius`, `pen_line_width`, `ruler_line_width`).
- **Vector-only RAM thumbnails (zero screenshots):** Every occupied slot displays a cached `160×90` preview rendered strictly from OSPR's own vector stroke models — **never** a desktop screenshot.
- **Instant undoable hot-loading & local `1`–`9` / `0` keys:** Click **Load** — or press `1`–`9` (Slots `1`–`9`) or `0` (Slot `10`) while the Presets panel has local Qt focus — to swap slots instantaneously from RAM cache with zero disk reads and zero new global `pynput` hotkeys. Each load commits through `ReplaceStrokesCommand`, so clicking toolbar **Undo** immediately restores your previous canvas. Saving over an occupied slot displays an inline **Overwrite?** confirmation; loading a preset created at a different canvas resolution displays a non-blocking notice while loading coordinates `1:1`.
- **Per-slot actions:** Each slot card supports **Load**, **Save** (with inline overwrite confirmation when occupied), **Import** (imports a `.ospr.json` file strictly into that slot—updating its card and vector thumbnail immediately without auto-loading onto the canvas, with inline overwrite confirmation when occupied), **Export** (exports that slot to `.ospr.json`), inline **Rename** (`≤ 64` chars), and **Clear**.

![OSPR Presets panel in Dark mode displaying the 2x5 slot grid with vector-only stroke thumbnails, inline overwrite confirmation on Slot 2, and non-blocking 4K resolution mismatch banner](docs/images/guide/18-presets-panel-dark.png)

![OSPR Presets panel in Light mode showing high-contrast cards, vector-only stroke previews including carved OddEvenFill geometry, dimmed empty-slot buttons, and synthetic config path](docs/images/guide/19-presets-panel-light.png)

### 17. Offline Diagnostic Logging & Support Bundle Export (`Settings → About → Diagnostics`, ADR 11)

Open **Settings → About → Diagnostics** to manage OSPR's strictly offline, bounded diagnostic logging without leaving the app or touching remote servers:

- **Minimal by default (`WARNING`+, lazy file creation):** Clean sessions with no warnings create **zero** log directories or files (`delay=True`). Logs are formatted as single-line UTF-8 JSON Lines (preventing CRLF injection), capped at **4 MiB total** (`1 MiB × 4` rotating files: `ospr.log` and `ospr.log.1`–`.3`) with **14-day** automatic startup cleanup and owner-only POSIX permissions (`0700` folder, `0600` files).
- **Per-OS standard log directories:**
  - **Windows:** `%LOCALAPPDATA%\OSPR\logs\`
  - **macOS:** `~/Library/Logs/OSPR/`
  - **Linux:** `$XDG_STATE_HOME/OSPR/logs/` (when set and absolute) or `~/.local/state/OSPR/logs/`
- **Opt-in Verbose Mode & `--debug-log`:** Toggle **Enable Diagnostic Logging (Verbose)** (persisted in `settings.json` so startup bugs can be captured across a restart, and reset to off by **Reset to Defaults** without touching `UndoRedoHistory`) or pass `--debug-log` for a one-shot verbose session without editing `settings.json`. Verbose mode records `INFO`/`DEBUG` lifecycle events and activates `faulthandler` → `crash.log` (capped at `256 KiB`).
- **Strict privacy & automated redaction:** `GlobalHotkeyListener._handle_key_press()` invokes **zero** logging calls. OSPR never logs keystrokes, raw cursor coordinates, stroke points, desktop pixels, preset names, or other windows' titles. Every record passes through `RedactingFilter`, masking home directories (`<HOME>`), OS user paths (`<USER_PATH>`), usernames (`<USER>`), emails (`<REDACTED_EMAIL>`), URI credentials, and bearer/API tokens (`<REDACTED_TOKEN>`).
- **Manual Export Support Logs & Clear Logs:** Click **Copy Path** to copy the log folder path, **Export Support Logs…** (always enabled, defensively switches the overlay to Standby before opening the save dialog, re-redacts all log lines, and atomically writes a human-inspectable `ZIP_DEFLATED` archive containing `system-info.txt`, `README.txt`, and any present logs), or **Clear Logs** to flush/close handlers, delete all local log files, and reset the lazy handler.

![OSPR Settings About Diagnostics sub-tab in Dark mode with verbose logging enabled and Light mode in default minimal state showing Log Folder, Copy Path, Export Support Logs, and Clear Logs](docs/images/guide/21-settings-about-diagnostics-dark-and-light.png)

## Platform Caveats

### macOS
- **Accessibility Permission Required**: `pynput` requires macOS Accessibility permission to listen for global hotkeys (`F1`–`F8`). Grant permission under **System Settings → Privacy & Security → Accessibility** for the terminal application or Python binary running OSPR, then restart OSPR. Without this permission, global hotkeys will not trigger (toolbar buttons remain usable).
- **Crosshair Zoom Modifier**: Both `⌘ + Scroll` (Qt's default `ControlModifier` on macOS) and physical `Ctrl + Scroll` (`MetaModifier`) scale crosshair line size.

### Linux (Wayland & X11)
- **Wayland Is Not Supported by `pynput`**: `pynput` relies on X11 (`Xlib` / `XRecord`) for global keyboard hooks and **does not work on Wayland**. Under a Wayland session, global hotkeys (`F1`–`F8`) will not function and frameless always-on-top overlay positioning may also be restricted by the compositor. For full functionality on Linux, run OSPR in an **X11** session (or operate tools directly through the floating toolbar where supported).

### Windows
- **Native Click-Through**: OSPR uses `user32.dll` (`WS_EX_TRANSPARENT`) to toggle click-through cleanly without stealing window focus or flickering.
- **Elevated Windows (UAC)**: Due to Windows User Interface Privilege Isolation (UIPI), global hotkeys may not be received while an elevated (Run as Administrator) window has focus unless OSPR is launched with matching privileges.

## Security & License

- See [SECURITY_REVIEW.md](SECURITY_REVIEW.md) for the offline/privacy guarantees, AST audit, and `bandit` / `pip-audit` results.
- Licensed under the GNU General Public License v3.0 — see [LICENSE](LICENSE).
