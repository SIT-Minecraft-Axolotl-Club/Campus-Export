"""Smoke test: synthetic world -> survey -> bake -> campus payload zip."""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import landmarks  # noqa: E402
import pipeline  # noqa: E402

ARCHIVE = ROOT / "dev" / "test-world.zip"
JOB = ROOT / "jobs" / "smoke"


def main():
    log = lambda message: print(message, flush=True)
    survey = pipeline.survey(ARCHIVE, ROOT / "dev" / "survey.png", log=log)
    print("SURVEY", json.dumps(survey))

    crop = pipeline.validate_crop([[8, 8], [56, 8], [56, 56], [8, 56]], [-64, 0])
    started = time.time()
    assets = pipeline.build_assets(ARCHIVE, JOB, crop, log=log,
                                   progress=lambda value: None, name="smoke")
    print("BAKE OK %.1fs" % (time.time() - started))
    print("MAP", json.dumps(assets["map"], ensure_ascii=False))

    raw = landmarks.parse_markers([
        {"name": "测试楼", "x": 32, "z": 32, "y": -1, "category": "测试", "description": "<b>hi</b>"},
        {"name": "南门", "x": 12, "z": 50, "category": "校门"},
    ])
    campus = landmarks.to_campus_landmarks(raw, assets["map"])
    archive = pipeline.export_payload(JOB, ROOT / "out", assets, campus,
                                      landmarks.guess_spawn(campus, assets["map"]),
                                      {"generated": "smoke", "world": "test-world.zip",
                                       "client": "26.2"})
    print("ZIP", archive, archive.stat().st_size)

    import zipfile
    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
        print("ENTRIES", len(names))
        print("WORLD.JSON", json.loads(zf.read("assets/world/world.json")))
        print("LANDMARKS", json.loads(zf.read("assets/landmarks.json")))
        print("VISITS", json.loads(zf.read("assets/visit-points.json")))
        print("HAS", [n for n in names if n.startswith("assets/world/") and "/detail/" not in n][:20])


if __name__ == "__main__":
    main()
