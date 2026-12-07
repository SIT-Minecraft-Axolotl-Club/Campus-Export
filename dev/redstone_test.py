"""Targeted regression test: find a chunk with glass and bake a small area around it.

This exercises the 26.3 object-sprite model path (e.g. {"sprite": "block/glass"}) that
used to crash state_export with "'dict' object has no attribute 'startswith'".
"""
import gzip
import json
import shutil
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pipeline  # noqa: E402
from anvil import read_chunk  # noqa: E402  (tools/ is on sys.path via pipeline)

WORLD = Path(r"C:\Users\Administrator\Downloads\sitmap.zip")
JOB = ROOT / "jobs" / "redstone-test"


def find_redstone(archive: Path):
    with zipfile.ZipFile(archive) as zipped:
        import re
        regions = {name: zipped.read(name) for name in zipped.namelist()
                   if re.search(r"(^|/)region/r\.-?\d+\.-?\d+\.mca$", name)}
    for name, data in regions.items():
        match = __import__("re").search(r"r\.(-?\d+)\.(-?\d+)\.mca$", name)
        rx, rz = int(match.group(1)), int(match.group(2))
        for slot in range(1024):
            chunk = read_chunk(data, slot)
            if not chunk:
                continue
            for section in chunk.get("sections", []):
                palette = section.get("block_states", {}).get("palette", [])
                for entry in palette:
                    block = entry.get("Name") if isinstance(entry, dict) else entry
                    if block and ("glass" in str(block)):
                        return (rx * 512 + (slot % 32) * 16 + 8, rz * 512 + (slot // 32) * 16 + 8)
    return None


def main():
    if not WORLD.is_file():
        raise SystemExit(f"missing {WORLD}")
    started = time.time()
    point = find_redstone(WORLD)
    if not point:
        raise SystemExit("no glass block found in the world")
    print(f"glass chunk at {point} (scanned in {time.time() - started:.0f}s)")

    x, z = point
    polygon = [[x - 96, z - 96], [x + 96, z - 96], [x + 96, z + 96], [x - 96, z + 96]]
    crop = pipeline.validate_crop(polygon, [-4, 244])
    if JOB.exists():
        shutil.rmtree(JOB)
    free_before = shutil.disk_usage(ROOT).free

    log = lambda message: print(message, flush=True)
    assets = pipeline.build_assets(WORLD, JOB, crop, log=log, progress=lambda v: None,
                                   name="glass", threads=4)
    print("world tiles:", len(assets["world"]["tiles"]))
    print("detail files:", len(list((JOB / "dist" / "assets" / "world" / "detail").glob("*.gz"))))

    landmarks = [{"id": "glass", "name": "Glass", "category": "Test",
                  "x": x, "y": 60, "z": z, "u": 0.5, "v": 0.5, "description": ""}]
    archive = pipeline.export_payload(JOB, ROOT / "out", assets, landmarks, [x, 80, z],
                                      {"generated": "test", "world": WORLD.name, "client": "26.3"})
    print("zip:", archive.name, archive.stat().st_size // 1024, "KB")
    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
        detail = [n for n in names if "/detail/" in n]
        print("zip entries:", len(names), "detail:", len(detail))
        catalog = json.loads(gzip.decompress(zf.read("assets/world/detail/catalog.gz")))
        print("catalog states:", len(catalog["states"]), "doors:", len(catalog.get("doors", {})))
    freed = pipeline.cleanup_job(JOB, log=log)
    free_after = shutil.disk_usage(ROOT).free
    print(f"cleanup freed {freed / 2 ** 20:.0f} MB; free {free_before / 2 ** 30:.1f} -> {free_after / 2 ** 30:.1f} GB")
    print("OK")


if __name__ == "__main__":
    main()
