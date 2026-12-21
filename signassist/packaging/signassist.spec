# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller --onedir spec for SignAssist Windows Desktop Application.

Safety guarantees:
- Entry point is signassist/main.py (NOT deprecated app.py).
- Never bundles database files (*.db), model artifacts (*.pkl, *.npz),
  environment files (.env*), or backend secrets.
"""

from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

spec_dir = Path(SPECPATH).resolve()
app_dir = spec_dir.parent

datas = []
datas += collect_data_files("mediapipe")
datas += collect_data_files("customtkinter")
datas += collect_data_files("certifi")

hiddenimports = [
    "cv2",
    "mediapipe",
    "numpy",
    "pyautogui",
    "requests",
    "sklearn.neighbors._typedefs",
    "sklearn.utils._typedefs",
    "sklearn.utils._weight_vector",
    "scipy.special.cython_special",
    "PIL._tkinter_finder",
]
hiddenimports += collect_submodules("modules")
hiddenimports += collect_submodules("sync")

excludes = [
    "pytest",
    "unittest",
    "backend",
    "frontend",
]

icon_path = app_dir / "assets" / "signassist.ico"
icon_arg = str(icon_path) if icon_path.is_file() else None

a = Analysis(
    [str(app_dir / "main.py")],
    pathex=[str(app_dir)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SignAssist",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=icon_arg,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="SignAssist",
)
