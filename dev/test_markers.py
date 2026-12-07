"""Quick checks for the tolerant marker parser."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import landmarks  # noqa: E402

cases = [
    ("list", json.dumps([{"name": "图书馆", "x": 0, "z": -259, "y": 40, "category": "图书馆"}])),
    ("dynmap", json.dumps({"sets": {"校门": {"label": "校门", "markers": {"m1": {"x": 152, "y": 40, "z": 287, "label": "南门"}}}}})),
    ("bom", "\ufeff" + json.dumps([{"name": "A", "x": 1, "z": 2}])),
    ("html", "<!doctype html><html><body>404</body></html>"),
    ("empty", "   "),
    ("broken", '[{"name": "x",}]'),
]

for label, payload in cases:
    try:
        result = landmarks.parse_markers(payload)
        print(f"{label}: OK -> {result}")
    except Exception as error:
        print(f"{label}: {type(error).__name__}: {str(error)[:180]}")
