# OSPR

OSPR (On Screen Pen Ruler) is a desktop screen-drawing and measurement overlay application built with PySide6 and pynput.

## Features

- Full-screen transparent overlay for desktop annotations.
- Floating, draggable toolbar palette.
- Multiple drawing modes:
  - Freehand drawing
  - Straight line drawing with 45-degree angle snapping (Shift key)
  - Axis-aligned horizontal ruler with real-time pixel measurements
  - Full-screen crosshair guide
- Interactive eraser tool for removing existing strokes.
- Undo and redo history management.
- Global hotkeys for toggling drawing modes and clearing the canvas.

## Requirements

- Python 3.11+
- Dependencies listed in `requirements.txt`

## Installation

```bash
pip install -r requirements.txt
```

## Running OSPR

```bash
python -m ospr
```
