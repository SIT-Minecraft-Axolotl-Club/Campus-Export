"""Build the bundled Windows executable (PyInstaller).

Two layouts:
  python scripts/build_exe.py             one-folder -> dist/CampusExport/CampusExport.exe (+ _internal)
  python scripts/build_exe.py --onefile   single file -> dist/CampusExport.exe

Either way the Python runtime, numpy/scipy/numba, Minecraft 26.3 resources and the block metadata
are bundled, so it runs on a machine without Python. Double-click starts the server on
127.0.0.1:8780 and opens the browser.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    onefile = "--onefile" in sys.argv
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        raise SystemExit("缺少 PyInstaller：pip install pyinstaller")

    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--name", "CampusExport"]
    if onefile:
        # Extract next to the exe: some Windows setups (8.3 short %TEMP%, locked-down temp dirs)
        # make the default extraction fail with "Could not create temporary directory!".
        args += ["--onefile", "--runtime-tmpdir", "."]
    args += [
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
    exe = ROOT / "dist" / ("CampusExport.exe" if onefile else "CampusExport/CampusExport.exe")
    print(f"\nbuilt: {exe}")
    size = exe.stat().st_size if onefile else sum(p.stat().st_size for p in exe.parent.rglob("*") if p.is_file())
    print(f"size:  {size / 1048576:.0f} MB")


if __name__ == "__main__":
    main()
