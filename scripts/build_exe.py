"""Build the bundled Windows executable (PyInstaller, one-folder).

Output: dist/CampusExport/CampusExport.exe (+ _internal). Double-click it: the server starts on
127.0.0.1:8780 and opens the browser; everything (Python, numpy, scipy, numba, Minecraft 26.3
resources, block metadata) is inside dist/CampusExport/, so it also runs on a machine without
Python.

Usage: python scripts/build_exe.py
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        raise SystemExit("缺少 PyInstaller：pip install pyinstaller")

    args = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--name", "CampusExport",
        "--add-data", f"{ROOT / 'templates'};templates",
        "--add-data", f"{ROOT / 'static'};static",
        "--add-data", f"{ROOT / 'tools'};tools",
        "--add-data", f"{ROOT / 'assets'};assets",
        "--paths", str(ROOT / "tools"),
        "--collect-all", "numba",
        "--collect-all", "llvmlite",
        "--collect-all", "scipy",
        "--collect-all", "PIL",
        "--hidden-import", "scipy.ndimage",
        "--hidden-import", "scipy.special",
        "--hidden-import", "scipy._lib.array_api_compat.numpy",
        "--console",
        str(ROOT / "app.py"),
    ]
    subprocess.run(args, cwd=ROOT, check=True)
    exe = ROOT / "dist" / "CampusExport" / "CampusExport.exe"
    print(f"\nbuilt: {exe}")
    print(f"size:  {sum(p.stat().st_size for p in exe.parent.rglob('*') if p.is_file()) / 1048576:.0f} MB")


if __name__ == "__main__":
    main()
