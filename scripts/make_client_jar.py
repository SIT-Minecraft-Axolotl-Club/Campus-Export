"""Rebuild the bundled vanilla asset package (assets/client.jar) from a Minecraft client jar.

Only `assets/minecraft/**`, `version.json` and `pack.mcmeta` are kept, so the exporter ships the
textures/models/blockstates it needs without a 40 MB client.

Usage: python scripts/make_client_jar.py "D:\\path\\to\\26.3\\26.3.jar"
"""
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "assets" / "client.jar"
KEEP_PREFIXES = ("assets/minecraft/", "version.json", "pack.mcmeta")


def main(source: Path) -> None:
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    kept, total = 0, 0
    with zipfile.ZipFile(source) as src, zipfile.ZipFile(TARGET, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as out:
        for entry in src.infolist():
            if entry.is_dir() or not entry.filename.startswith(KEEP_PREFIXES):
                continue
            out.writestr(entry.filename, src.read(entry.filename), compress_type=zipfile.ZIP_DEFLATED)
            kept += 1
            total += entry.file_size
    with zipfile.ZipFile(TARGET) as jar:
        version = ""
        if "version.json" in jar.namelist():
            info = json.loads(jar.read("version.json").decode("utf8"))
            version = str(info.get("name") or info.get("id") or "")
    print(f"wrote {TARGET} ({TARGET.stat().st_size / 1048576:.1f} MB, {kept} entries, "
          f"{total / 1048576:.1f} MB raw, version {version})")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
