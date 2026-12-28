# Architecture Decision Records (ADRs)

This directory contains Architecture Decision Records proposing upcoming features for **OSPR (On Screen Pen Ruler)**. Each ADR follows the format: title (`ADR N: brief decision title`), forces, **Decision**, **Rationale**, **Status**, and **Consequences**.

| ADR | Title | Status |
| :--- | :--- | :---: |
| [ADR 1](0001-canvas-presets-and-slots.md) | Canvas presets, 10 quick-load slots, and file export/import | Implemented |
| [ADR 2](0002-crosshair-ctrl-scroll-zoom.md) | Crosshair Ctrl+scroll line zoom | Implemented |
| [ADR 3](0003-toolbar-tool-deselection.md) | Toolbar tool deselection and standby return | Implemented |
| [ADR 4](0004-partial-stroke-section-eraser.md) | Partial-stroke (section) radius eraser | Implemented |
| [ADR 5](0005-settings-dialog-and-persistence.md) | Settings dialog and persistent configuration foundation | Implemented |
| [ADR 6](0006-about-license-deployment-and-pipa.md) | About section with license, deployment requirements, and PIPA notice | Implemented |
| [ADR 7](0007-dark-and-light-mode-toggle.md) | Dark and light mode theme toggle | Implemented |
| [ADR 8](0008-configurable-toolbar-size.md) | Configurable toolbar size and responsive clamping | Implemented |
| [ADR 9](0009-version-and-build-display.md) | Application version and build information display | Implemented |
| [ADR 10](0010-cd-and-deployment.md) | Continuous delivery, packaging, and deployment pipeline | Implemented (Phase 0; Phase 1 scaffolded) |
| [ADR 11](0011-build-and-diagnostic-logging.md) | Build-time and runtime diagnostic logging | Implemented |
| [ADR 12](0012-crosshair-opacity-slider-menu.md) | Crosshair opacity slider via right-click flyout menu | Implemented |
| [ADR 13](0013-marking-visibility-toggles-and-hotkeys.md) | Non-destructive marking visibility toggles, right-click menus, eye toolbar button, and hotkeys | Implemented |
| [ADR 14](0014-single-screen-crosshair-bounds.md) | Confine crosshairs strictly to the clicked display monitor | Implemented |
| [ADR 15](0015-ospr-lite-firefox-extension.md) | Architecture and standalone spin-off for `ospr-lite` Firefox extension | Proposed |
| [ADR 16](0016-pen-and-ruler-stroke-sizing.md) | Configurable pen and ruler stroke sizing (slider, scroll & Alt+Right-drag) | Implemented |
| [ADR 17](0017-configurable-keybinds.md) | User-configurable global hotkeys and tool keybinds | Implemented |

## Shared Cross-ADR Building Blocks

- **Undoable stroke replacement (`ReplaceStrokesCommand`):** Shared by [ADR 1](0001-canvas-presets-and-slots.md) (preset hot-loading) and [ADR 4](0004-partial-stroke-section-eraser.md) (partial-stroke section erasing).
- **Per-user config root (`AppConfigLocation`):** Shared by [ADR 5](0005-settings-dialog-and-persistence.md) (`settings.json`) and [ADR 1](0001-canvas-presets-and-slots.md) (`presets/slot_01.ospr.json`–`slot_10.ospr.json`), preserved across upgrades in [ADR 10](0010-cd-and-deployment.md), and disclosed alongside the per-OS runtime log directory ([ADR 11](0011-build-and-diagnostic-logging.md)) in [ADR 6](0006-about-license-deployment-and-pipa.md).
- **Unified toolbar appearance (`_apply_appearance`):** Shared by [ADR 7](0007-dark-and-light-mode-toggle.md) (`ThemePalette`) and [ADR 8](0008-configurable-toolbar-size.md) (`ToolbarMetrics`).
- **Settings shell (`SettingsDialog`):** Shared container from [ADR 5](0005-settings-dialog-and-persistence.md) hosting General/Appearance preferences, the interactive **Keybinds** editor ([ADR 17](0017-configurable-keybinds.md)), [ADR 6](0006-about-license-deployment-and-pipa.md), [ADR 7](0007-dark-and-light-mode-toggle.md), [ADR 8](0008-configurable-toolbar-size.md), [ADR 9](0009-version-and-build-display.md), and the Diagnostics toggle/export controls from [ADR 11](0011-build-and-diagnostic-logging.md).
- **Release & surfacing contract:** [ADR 10](0010-cd-and-deployment.md) builds and verifies the bundled legal assets ([ADR 6](0006-about-license-deployment-and-pipa.md)) and build-time `ospr/_build_info.py` metadata ([ADR 9](0009-version-and-build-display.md)) surfaced inside `SettingsDialog`, and retains CI build logs defined in [ADR 11](0011-build-and-diagnostic-logging.md).
- **Left-anchored tool right-click flyout menu (`ToolContextPopup`):** Shared by [ADR 12](0012-crosshair-opacity-slider-menu.md) (Crosshair `0`–`100%` opacity slider), [ADR 13](0013-marking-visibility-toggles-and-hotkeys.md) (per-category Hide/Unhide checkboxes on Crosshair, Ruler, and Draw toolbar buttons), and [ADR 16](0016-pen-and-ruler-stroke-sizing.md) (Pen Size and Ruler Size `1`–`100 px` sliders), styled via [ADR 7](0007-dark-and-light-mode-toggle.md) and aligned with [ADR 8](0008-configurable-toolbar-size.md).
- **Stroke sizing controller (`StrokeSizeController`):** Shared by `ToolType.DRAW` (inline in `ScreenDrawingOverlayWindow`) and `RulerTool` ([ADR 16](0016-pen-and-ruler-stroke-sizing.md)) for validated clamping, wheel accumulation, and `Alt + Right-Click` rim-anchored live resize drags.
- **Per-monitor display context (`_resolve_display_context`):** Extracted in [ADR 2](0002-crosshair-ctrl-scroll-zoom.md) and shared by `RulerTool`, `FullscreenCrosshairTool` HUD clamping ([ADR 2](0002-crosshair-ctrl-scroll-zoom.md)), and single-monitor crosshair confinement ([ADR 14](0014-single-screen-crosshair-bounds.md)).
- **Standalone Firefox extension spin-off (`ospr-lite`):** [ADR 15](0015-ospr-lite-firefox-extension.md) maps desktop features from ADRs 2, 3, 12, 13, and 14 (and roadmap ADRs 1 and 4–11) onto a separate `GPL-3.0-only` Manifest V3 repository coordinated via `UPSTREAM_SYNC.md` commit pins and SVG/license SHA-256 digests without merging Node/Web tooling into `ospr`.
