"""Build the standalone user-facing ``HD2_Armor_Patch_Fixer.exe``.

Usage (from the repository root)::

    python build_exe.py

Requires Python 3.10+ with tkinter and PyInstaller (``pip install pyinstaller``).
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BATCH = ROOT / "batch_tool"
ADDON = ROOT / "addon"
DIST = ROOT / "dist"
BUILD = ROOT / "build"
EXE_NAME = "HD2_Armor_Patch_Fixer.exe"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "HD2_Armor_Patch_Fixer",
        "--paths",
        str(BATCH),
        "--paths",
        str(ADDON),
        "--distpath",
        str(DIST),
        "--workpath",
        str(BUILD),
        "--specpath",
        str(BUILD),
        str(BATCH / "gui.py"),
    ]
    print("Running:", " ".join(cmd))
    subprocess.check_call(cmd)
    target = DIST / EXE_NAME
    if not target.is_file():
        print(f"Build failed: {target} was not produced", file=sys.stderr)
        return 1
    print(f"Output : {target}")
    print(f"Bytes  : {target.stat().st_size}")
    print(f"SHA256 : {_sha256(target)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
