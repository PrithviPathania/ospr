# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller --onedir build specification for OSPR (ADR 10).

Produces a fast-starting, windowed (console=False) native application bundle
for Windows, macOS (.app), and Linux while pruning unused Qt modules and
preserving all bundled SVG icons, legal notices, and build metadata.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

SPEC_DIR: Path = Path(SPECPATH).resolve()  # noqa: F821
REPO_ROOT: Path = SPEC_DIR.parent


def _read_string_constant(path: Path, name: str, default: str) -> str:
    """Safely extract a top-level string constant from a Python file via AST."""
    if not path.is_file():
        return default
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in tree.body:
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == name
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            return node.value.value.strip() or default
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Name)
                    and target.id == name
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)
                ):
                    return node.value.value.strip() or default
    return default


APP_VERSION: str = _read_string_constant(
    REPO_ROOT / "ospr" / "__init__.py", "__version__", "0.1.0"
)
BUILD_NUMBER: str = _read_string_constant(
    REPO_ROOT / "ospr" / "_build_info.py", "BUILD_NUMBER", "local"
)

# Platform-specific dynamic pynput backends + explicit QtSvg & build metadata.
HIDDEN_IMPORTS: list[str] = [
    "PySide6.QtSvg",
]
if (REPO_ROOT / "ospr" / "_build_info.py").is_file():
    HIDDEN_IMPORTS.append("ospr._build_info")

if sys.platform == "win32":
    HIDDEN_IMPORTS.extend(
        [
            "pynput.keyboard._win32",
            "pynput.mouse._win32",
        ]
    )
elif sys.platform == "darwin":
    HIDDEN_IMPORTS.extend(
        [
            "pynput.keyboard._darwin",
            "pynput.mouse._darwin",
        ]
    )
else:
    HIDDEN_IMPORTS.extend(
        [
            "pynput.keyboard._xorg",
            "pynput.mouse._xorg",
        ]
    )

# Exclude unused Qt modules to keep downloads compact and limit attack surface.
EXCLUDED_MODULES: list[str] = [
    "PySide6.QtNetwork",
    "PySide6.QtSql",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtTest",
    "PySide6.QtWebEngine",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DAnimation",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "pytest",
]

# Bundle ospr/assets -> ospr/assets for importlib.resources parity across
# source, wheel, and frozen builds, plus verbatim legal texts.
BUNDLED_DATAS: list[tuple[str, str]] = [
    (str(REPO_ROOT / "ospr" / "assets"), "ospr/assets"),
    (str(REPO_ROOT / "LICENSE"), "."),
    (str(REPO_ROOT / "ospr" / "assets" / "legal" / "THIRD_PARTY_NOTICES.txt"), "."),
]

ICON_FILE: str | None = None
if sys.platform == "win32":
    ico_path = SPEC_DIR / "icons" / "ospr.ico"
    if ico_path.is_file():
        ICON_FILE = str(ico_path)
elif sys.platform == "darwin":
    icns_path = SPEC_DIR / "icons" / "ospr.icns"
    if icns_path.is_file():
        ICON_FILE = str(icns_path)

a = Analysis(  # noqa: F821
    [str(REPO_ROOT / "run.py")],
    pathex=[str(REPO_ROOT)],
    binaries=[],
    datas=BUNDLED_DATAS,
    hiddenimports=HIDDEN_IMPORTS,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDED_MODULES,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="OSPR",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=(
        str(SPEC_DIR / "macos" / "entitlements.plist")
        if sys.platform == "darwin"
        else None
    ),
    icon=ICON_FILE,
    uac_admin=False,
)

coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="OSPR",
)

if sys.platform == "darwin":
    app = BUNDLE(  # noqa: F821
        coll,
        name="OSPR.app",
        icon=ICON_FILE,
        bundle_identifier="io.github.prithvipathania.ospr",
        info_plist={
            "CFBundleName": "OSPR",
            "CFBundleDisplayName": "OSPR",
            "CFBundleIdentifier": "io.github.prithvipathania.ospr",
            "CFBundleShortVersionString": APP_VERSION,
            "CFBundleVersion": (
                BUILD_NUMBER
                if BUILD_NUMBER != "local"
                else APP_VERSION.split("-", 1)[0]
            ),
            "LSUIElement": False,
            "NSHighResolutionCapable": True,
            "NSAccessibilityUsageDescription": (
                "OSPR needs Accessibility permission to listen for its eight "
                "configurable global hotkeys (defaults: F1-F8). All other "
                "keystrokes are discarded immediately and never stored or logged."
            ),
        },
    )
