"""Drive a running exporter over HTTP: upload test world -> build -> download zip.

Usage: python dev/http_test.py            # default http://127.0.0.1:8780
       BASE=http://127.0.0.1:8785 python dev/http_test.py
"""
import io
import json
import os
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

BASE = (os.environ.get("BASE") or "http://127.0.0.1:8780").rstrip("/") + "/"
ROOT = Path(__file__).resolve().parents[1]
WORLD = ROOT / "dev" / "test-world.zip"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def post(path, data=None, headers=None, body=None):
    request = urllib.request.Request(BASE + path, data=body, headers=headers or {})
    if data is not None:
        request.data = json.dumps(data).encode()
        request.add_header("content-type", "application/json")
    with OPENER.open(request, timeout=120) as response:
        return json.loads(response.read().decode())


def get(path, raw=False):
    with OPENER.open(BASE + path, timeout=120) as response:
        data = response.read()
        return data if raw else json.loads(data.decode())


def multipart(path: Path):
    boundary = "----exporter-test"
    body = io.BytesIO()
    body.write(f"--{boundary}\r\n".encode())
    body.write(f'Content-Disposition: form-data; name="file"; filename="{path.name}"\r\n'.encode())
    body.write(b"Content-Type: application/zip\r\n\r\n")
    body.write(path.read_bytes())
    body.write(f"\r\n--{boundary}--\r\n".encode())
    return body.getvalue(), f"multipart/form-data; boundary={boundary}"


def wait(task_id, label):
    started = time.time()
    while time.time() - started < 600:
        task = get(f"api/task/{task_id}")
        if task["state"] == "done":
            print(f"{label}: done in {time.time() - started:.1f}s")
            return task["result"]
        if task["state"] == "error":
            print(f"{label}: ERROR {task['error']}")
            print("\n".join(task["log"][-20:]))
            sys.exit(1)
        time.sleep(0.8)
    raise SystemExit(f"{label}: timeout")


def main():
    if not WORLD.is_file():
        sys.exit(f"missing {WORLD}; run: python dev/make_test_world.py {WORLD}")

    config = get("api/config")
    print("CONFIG", json.dumps({"client": config["client"], "support": config.get("support")}, ensure_ascii=False))

    body, content_type = multipart(WORLD)
    upload = post("api/upload", headers={"content-type": content_type}, body=body)
    survey = wait(upload["task"], "survey")
    print("SURVEY", json.dumps({k: survey[k] for k in ("worldId", "bounds", "chunks", "suggestedHeight")}))

    markers = json.dumps([
        {"name": "Center Tower", "x": 55, "z": 55, "y": 0, "category": "Test"},
        {"name": "South Gate", "x": 60, "z": 60, "category": "Gate"},
    ])
    build = post("api/build", data={
        "worldId": upload["worldId"],
        "polygon": [[8, 8], [64, 8], [64, 64], [8, 64]],
        "height": [-64, 0],
        "name": "smoke",
        "markers": markers,
    })
    result = wait(build["task"], "build")
    print("MANIFEST", json.dumps(result["manifest"], ensure_ascii=False))
    data = get(result["zip"], raw=True)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        print("ENTRIES", len(archive.namelist()))
        print("WORLD", json.loads(archive.read("assets/world/world.json")))
        print("VISITS", json.loads(archive.read("assets/visit-points.json")))
    print("ZIP", result["zipName"], result["zipBytes"])


if __name__ == "__main__":
    main()
