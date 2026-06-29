# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller build spec for Soundmark.

Produces a single self-contained executable (`dist/Soundmark` or
`dist/Soundmark.exe`) that bundles the Python runtime, numpy/scipy/flask, and
the index.html UI. Double-click it: it starts the local server and opens the
app in your browser. No Python install required on the target machine.

Build with:   pyinstaller --noconfirm soundmark.spec
or:           python build.py
"""

from PyInstaller.utils.hooks import collect_submodules

# scipy/numpy load some modules dynamically; collect them so nothing's missing.
hiddenimports = collect_submodules("scipy") + collect_submodules("numpy")

a = Analysis(
    ["run.py"],
    pathex=[],
    binaries=[],
    datas=[("index.html", ".")],   # ship the UI alongside the binary
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "PyQt5", "PySide2", "PySide6", "IPython"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="Soundmark",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=True,          # keep a console so users see the local URL / errors
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
