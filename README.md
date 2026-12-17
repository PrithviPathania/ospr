<p align="center">
  <img src="ospr/assets/OSPR%20LOGO.svg" alt="OSPR Logo" width="128" height="128" />
</p>

# OSPR (On Screen Pen Ruler)

OSPR (**On Screen Pen Ruler**) is a minimal, offline desktop screen-drawing and pixel-measurement overlay built with **PySide6** and **pynput**. It provides a click-through full-virtual-desktop transparent canvas paired with a draggable floating toolbar for quick annotations, 45° straight lines, HiDPI physical-pixel ruler measurements, and full-screen crosshair guides.

## Features

- **Transparent Click-Through Overlay**: Covers the full virtual desktop across single or multi-monitor setups and passes mouse events straight through to underlying applications while in Standby mode.
- **Freehand & 45°-Snapped Straight Lines (`Draw`)**: Smooth quadratic-Bezier freehand strokes, or hold `Shift` to snap straight lines to 45° increments.
- **Axis-Aligned Physical-Pixel Ruler (`Ruler`)**: Click-drag to draw a horizontal ruler (or hold `Shift` for vertical) with dashed edge guides and a live clamped HUD displaying line length and distances to screen edges in **physical pixels** (`logical px × devicePixelRatio`).
- **Full-Screen Crosshair (`Crosshair`)**: Passive dotted cursor guide confined strictly to the clicked display monitor on multi-monitor setups, committing persistent horizontal and vertical alignment lines on click with **`Ctrl + Scroll`** (`1×`–`1800×`, `2 px`–`3600 px` up to full-screen coverage) line-size scaling, a live width preview badge, and a right-click **`0`–`100%` live opacity slider** (updates already-placed crosshairs immediately).
- **Non-Destructive Visibility Toggles (`F5`–`F8`)**: Temporarily hide or show all markings via the toolbar Eye button (`F5`) or hide **Pen** (`F6`), **Rulers** (`F7`), and **Crosshairs** (`F8`) individually via left-anchored right-click menus—without mutating Undo/Redo history; hidden strokes are skipped by the Eraser.
- **Radius-Based Eraser (`Eraser`)**: Click or drag to sweep away any visible stroke—including committed crosshairs on the active display—with segment interpolation.
- **Command-Pattern Undo / Redo**: Reversible history for drawing, batch erasing, and Clear All.

## Installation

### Prerequisites

- **Python 3.11+**
- Runtime dependencies in `requirements.txt` (`PySide6==6.12.0`, `pynput==1.8.2`)

### Setup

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

### Running OSPR

**Running the app:** `python run.py` (or `python -m ospr`)

```bash
python run.py
```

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

OSPR listens globally for **only eight configurable hotkeys** (`F1`–`F8`) on a background daemon thread via `pynput`. All other keystrokes are ignored immediately and are never stored or logged.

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
| **`Ctrl + Scroll`** *(or `⌘ / Ctrl + Scroll` on macOS)* | While in **Crosshair** | Scale committed crosshair line size up/down (`1×`–`1800×`, `2 px`–`3600 px` up to full-screen coverage); resets to `1×` (`2 px`) when leaving Crosshair mode |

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
| <img src="ospr/assets/draw.svg" alt="Draw" width="20" height="20" /> | **Draw** (`F1`) | Click-drag for smooth freehand drawing; hold `Shift` for 45°-snapped straight lines. **Right-click** to open the **Hide Pen (`F6`)** menu. |
| <img src="ospr/assets/ruler.svg" alt="Ruler" width="20" height="20" /> | **Ruler** (`F2`) | Click-drag a horizontal ruler; hold `Shift` for vertical. Live HUD reports `Length`, `Left`/`Right` (or `Top`/`Bottom`) distances in physical pixels. **Right-click** to open the **Hide Rulers (`F7`)** menu. |
| <img src="ospr/assets/crosshair.svg" alt="Crosshair" width="20" height="20" /> | **Crosshair** (`F4`) | Displays a passive dotted crosshair confined strictly to the hovered/clicked display; hold `Ctrl + Scroll` to scale stamped line thickness (`2 px`–`3600 px`) and click to stamp. **Right-click** for the **`0`–`100%` live opacity slider** (updates already-placed crosshairs immediately) and **Hide Crosshairs (`F8`)** checkbox. |
| <img src="ospr/assets/eraser.svg" alt="Eraser" width="20" height="20" /> | **Eraser** | Click or drag over any visible stroke (freehand, straight line, ruler, or crosshair on the active display) to erase it as a single undoable action. Hidden markings are never erased. |
| <img src="ospr/assets/eye.svg" alt="Hide All Markings" width="20" height="20" /> | **Hide All Markings** (`F5`) | Non-destructively hides or restores all markings on screen (switches between open-eye and closed-eye icons) without affecting active tool selection, per-category hide flags, or Undo/Redo history. |
| <img src="ospr/assets/undo.svg" alt="Undo" width="20" height="20" /> | **Undo** | Reverts the last draw, erase batch, or Clear All action. Dimmed when unavailable. |
| <img src="ospr/assets/redo.svg" alt="Redo" width="20" height="20" /> | **Redo** | Reapplies the last undone action. Automatically cleared when any new action starts. |
| <img src="ospr/assets/clear.svg" alt="Clear All" width="20" height="20" /> | **Clear All** (`F3`) | Clears all strokes on the canvas as a single undoable command. |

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
