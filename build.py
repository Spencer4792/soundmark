#!/usr/bin/env python3
"""
Build a standalone Soundmark executable for the machine you run this on.

    python build.py

Output: dist/Soundmark        (macOS / Linux)
        dist/Soundmark.exe    (Windows)

The executable is self-contained — Python and all dependencies are bundled, so
end users can just download and double-click it. Note: an executable only runs
on the OS it was built on, so build on each OS you want to support (or let the
GitHub Actions workflow do all three for you).
"""

from __future__ import annotations

import os
import subprocess
import sys


def ensure(pkg: str, import_name: str | None = None) -> None:
    try:
        __import__(import_name or pkg)
    except ImportError:
        print(f"Installing {pkg} ...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", pkg])


def main() -> None:
    here = os.path.dirname(os.path.abspath(__file__))
    os.chdir(here)

    # Dependencies needed to build.
    for pkg, mod in [("flask", "flask"), ("numpy", "numpy"),
                     ("scipy", "scipy"), ("pyinstaller", "PyInstaller")]:
        ensure(pkg, mod)

    print("\nBuilding Soundmark executable (this can take a few minutes)...\n")
    subprocess.check_call(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "soundmark.spec"]
    )

    exe = "Soundmark.exe" if os.name == "nt" else "Soundmark"
    path = os.path.join("dist", exe)
    if os.path.exists(path):
        size = os.path.getsize(path) / (1024 * 1024)
        print(f"\n✓ Built {path}  ({size:.0f} MB)")
        print("  Double-click it (or run it from a terminal) to launch Soundmark.")
    else:
        print("\n! Build finished but executable not found in dist/. Check output above.")
        sys.exit(1)


if __name__ == "__main__":
    main()
