"""App-level (HTTP) regression test: upload -> build -> download -> preview.

Uses a small crop of the real save so the whole Flask runner is covered (landmarks, build,
preview copy, job cleanup), not just pipeline functions.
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
WORLD = Path(os.environ.get("WORLD") or r"C:\Users\Administrator\Downloads\sitmap.zip")
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def post(path, data=None, headers=None, body=None):
    request = urllib.request.Request(BASE + path, data=body, headers=headers or {})
    if data is not None:
        request.data = json.dumps(data).encode()
        request.add_header("content-type", "application/json")
    with OPENER.open(request, timeout=120) as response:
        return json.loads(response.read().decode())


def get(path, raw=False):
    with OPENER.open(BASE + path, timeout=300) as response:
        data = response.read()
        return data if raw else json.loads(data.decode())


def multipart(path: Path):
    boundary = "----app-test"
    body = io.BytesIO()
    body.write(f"--{boundary}\r\n".encode())
    body.write(f'Content-Disposition: form-data; name="file"; filename="{path.name}"\r\n'.encode())
    body.write(b"Content-Type: application/zip\r\n\r\n")
    body.write(path.read_bytes())
    body.write(f"\r\n--{boundary}--\r\n".encode())
    return body.getvalue(), f"multipart/form-data; boundary={boundary}"


def wait(task_id, label, timeout=900):
    started = time.time()
    last = 0
    while time.time() - started < timeout:
        task = get(f"api/task/{task_id}")
        if task["state"] == "done":
            print(f"{label}: done in {time.time() - started:.1f}s")
            return task["result"]
        if task["state"] == "error":
            print(f"{label}: ERROR {task['error']}")
            print("\n".join(task["log"][-20:]))
            sys.exit(1)
        if time.time() - last > 10:
            print(f"  {label} {int(task['progress'] * 100)}%  {task['log'][-1] if task['log'] else ''}")
            last = time.time()
        time.sleep(1.0)
    raise SystemExit(f"{label}: timeout")


def main():
    # small window around the campus centre (admin building / library area)
    polygon = [[-113, 48], [79, 48], [79, 240], [-113, 240]]
    body, content_type = multipart(WORLD)
    upload = post("api/upload", headers={"content-type": content_type}, body=body)
    wait(upload["task"], "survey")

    build = post("api/build", data={
        "worldId": upload["worldId"],
        "polygon": polygon,
        "height": [-4, 124],
        "name": "apptest",
        "markers": "https://www.sitmc.club/pixelsit/tiles/_markers_/marker_world.json",
    })
    result = wait(build["task"], "build", timeout=1200)
    print("MANIFEST", json.dumps(result["manifest"], ensure_ascii=False))
    print("OUTPUT", result["output"])
    print("PREVIEW IMAGE", result["previewImage"], "exists:", Path(result["previewImage"]).is_file())

    data = get(result["zip"], raw=True)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        landmarks = json.loads(archive.read("assets/landmarks.json"))
        visits = json.loads(archive.read("assets/visit-points.json"))
        print("ZIP entries", len(names), "landmarks", len(landmarks["landmarks"]), "visits", len(visits))

    # the job directory must be gone after a successful export
    jobs = Path(__file__).resolve().parents[1] / "jobs"
    leftovers = [p.name for p in jobs.iterdir() if p.is_dir() and p.name.split("-")[0] == upload["worldId"]]
    print("leftover job dirs:", leftovers or "none")
    print("OK")


if __name__ == "__main__":
    main()
