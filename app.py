"""LiveAtlas campus asset exporter - local web app.

Upload a Java world, crop it on the generated top-down render, and get a zip containing
exactly what LiveAtlas needs: assets/world/**, assets/landmarks.json and
assets/visit-points.json. Drop it into pixel-campus/assets/ and rebuild the site.

Vanilla textures/models come from the bundled `assets/client.jar` (Minecraft 26.3 resources,
which still cover older worlds), so there is nothing to select.

Run:  python app.py            (default http://127.0.0.1:8780)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import threading
import time
import traceback
import uuid
import zipfile
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_file

import landmarks as landmark_util
import pipeline

# ROOT is where jobs/out/.tmp/config live: the exe folder when frozen, the repo otherwise.
ROOT = pipeline.ROOT
RESOURCE_ROOT = pipeline.RESOURCE_ROOT
JOBS = ROOT / "jobs"
OUT = ROOT / "out"
UPLOADS = JOBS / "uploads"
for folder in (JOBS, OUT, UPLOADS):
    folder.mkdir(parents=True, exist_ok=True)

CONFIG_PATH = ROOT / "config.json"

DEFAULT_CONFIG = {
    "metaVersion": "1.21.11",
    "outputDir": "",
    "threads": 4,
    "keepJobDirs": False,
    "host": "127.0.0.1",
    "port": 8780,
}


def load_config() -> dict:
    config = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        config.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig")))
    else:
        try:
            CONFIG_PATH.write_text(json.dumps(config, indent=2) + "\n", encoding="utf8")
        except OSError:
            pass
    if not config.get("outputDir"):
        config["outputDir"] = str(OUT)
    return config


CONFIG = load_config()
app = Flask(__name__, template_folder=str(RESOURCE_ROOT / "templates"),
            static_folder=str(RESOURCE_ROOT / "static"))
app.config["MAX_CONTENT_LENGTH"] = 4 << 30  # 4 GiB uploads
app.config["JSON_AS_ASCII"] = False

TASKS: dict[str, "Task"] = {}
WORLDS: dict[str, dict] = {}
LOCK = threading.Lock()
#: One conversion at a time: two concurrent bakes double the CPU/RAM/disk pressure.
BUILD_LOCK = threading.Lock()

#: What the baker can read / what it uses to resolve blocks.
SUPPORT = {
    "saveVersions": "1.18 – 26.3",
    "clientAssets": "26.3",
    "stateData": "1.21.11",
    "note": "存档需为现代 Anvil 分段格式；方块状态与碰撞表来自 PrismarineJS，目前最高 1.21.11。",
}


def client_info() -> dict:
    """Describe the bundled vanilla asset jar shown in the header."""
    jar = pipeline.CLIENT_JAR
    version = ""
    try:
        with zipfile.ZipFile(jar) as archive:
            if "version.json" in archive.namelist():
                info = json.loads(archive.read("version.json").decode("utf8"))
                version = str(info.get("name") or info.get("id") or "")
    except Exception:
        pass
    return {
        "version": version or "?",
        "path": str(jar),
        "bytes": jar.stat().st_size if jar.is_file() else 0,
        "exists": jar.is_file(),
    }


# ---------------------------------------------------------------------------------------
# background tasks
# ---------------------------------------------------------------------------------------
class Task:
    def __init__(self, kind: str):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.state = "running"
        self.progress = 0.0
        self.log: list[str] = []
        self.result = None
        self.error = None
        self.created = time.time()

    def write(self, line: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        with LOCK:
            self.log.append(f"[{stamp}] {line}")
            if len(self.log) > 400:
                del self.log[:-400]

    def set_progress(self, value: float) -> None:
        with LOCK:
            self.progress = max(0.0, min(1.0, float(value)))

    def snapshot(self) -> dict:
        with LOCK:
            return {
                "id": self.id,
                "kind": self.kind,
                "state": self.state,
                "progress": round(self.progress, 3),
                "log": list(self.log[-160:]),
                "result": self.result,
                "error": self.error,
            }


def start_task(kind: str, runner) -> Task:
    task = Task(kind)
    with LOCK:
        TASKS[task.id] = task

    def target():
        started = time.time()
        try:
            task.result = runner(task)
            task.state = "done"
            task.progress = 1.0
            task.write(f"完成，用时 {time.time() - started:.1f}s")
        except Exception as error:  # noqa: BLE001 - surfaced to the UI
            task.state = "error"
            task.error = str(error)
            task.write("错误：" + str(error))
            traceback.print_exc()

    threading.Thread(target=target, daemon=True).start()
    return task


# ---------------------------------------------------------------------------------------
# routes
# ---------------------------------------------------------------------------------------
@app.get("/")
def index():
    return render_template(
        "index.html",
        config=json.dumps({
            "metaVersion": CONFIG.get("metaVersion"),
            "outputDir": CONFIG.get("outputDir"),
            "client": client_info(),
            "support": SUPPORT,
        }, ensure_ascii=False),
    )


@app.get("/api/config")
def api_config():
    return jsonify({
        "client": client_info(),
        "metaVersion": CONFIG.get("metaVersion"),
        "outputDir": CONFIG.get("outputDir"),
        "engine": "AnvilAtlas pipeline (MIT)",
        "support": SUPPORT,
    })


@app.post("/api/upload")
def api_upload():
    upload = request.files.get("file")
    if not upload or not upload.filename:
        return jsonify({"error": "请选择世界 ZIP 文件"}), 400
    suffix = Path(upload.filename).suffix.lower() or ".zip"
    world_id = uuid.uuid4().hex[:10]
    stored = UPLOADS / f"{world_id}{suffix}"
    upload.save(stored)
    archive = UPLOADS / f"{world_id}.world.zip"
    original_name = upload.filename

    def runner(task: Task) -> dict:
        task.write(f"接收到 {original_name} ({stored.stat().st_size / 1048576:.1f} MB)")
        task.set_progress(0.05)
        try:
            pipeline.normalize_world(stored, archive)
        finally:
            try:
                stored.unlink(missing_ok=True)
            except OSError:
                pass
        task.write(f"主世界 region 已提取：{archive.stat().st_size / 1048576:.1f} MB")
        task.set_progress(0.2)
        image = UPLOADS / f"{world_id}.png"
        survey = pipeline.survey(archive, image, log=task.write)
        task.set_progress(0.95)
        with LOCK:
            WORLDS[world_id] = {
                "id": world_id,
                "archive": str(archive),
                "file": original_name,
                "survey": survey,
                "image": str(image),
                "created": time.time(),
            }
        return dict(survey, worldId=world_id, image=f"api/world/{world_id}/overhead.png",
                    file=original_name)

    task = start_task("survey", runner)
    return jsonify({"task": task.id, "worldId": world_id}), 202


@app.get("/api/world/<world_id>/overhead.png")
def api_overhead(world_id: str):
    world = WORLDS.get(world_id)
    if not world:
        return jsonify({"error": "世界不存在"}), 404
    return send_file(world["image"], mimetype="image/png", max_age=0)


@app.post("/api/parse-markers")
def api_parse_markers():
    body = request.get_json(silent=True) or {}
    text = (body.get("markers") or "").strip()
    if not text:
        return jsonify({"landmarks": []})
    try:
        items = landmark_util.parse_markers(text)
    except Exception as error:  # noqa: BLE001 - surfaced to the UI
        return jsonify({"error": str(error)}), 400
    return jsonify({
        "landmarks": [
            {"name": item["name"], "category": item["category"], "x": round(item["x"], 1), "z": round(item["z"], 1)}
            for item in items
        ]
    })


@app.post("/api/build")
def api_build():
    body = request.get_json(silent=True) or {}
    world = WORLDS.get(body.get("worldId", ""))
    if not world:
        return jsonify({"error": "请先上传世界并生成俯视图"}), 400
    polygon = body.get("polygon") or []
    height = body.get("height") or world["survey"].get("suggestedHeight") or [-64, 100]
    name = (body.get("name") or "world").strip() or "world"
    name = "".join(ch for ch in name if ch.isalnum() or ch in "-_") or "world"
    markers_text = (body.get("markers") or "").strip()
    meta_version = str(CONFIG.get("metaVersion") or "1.21.11")
    client = client_info()
    threads = int(CONFIG.get("threads") or 4)

    if not BUILD_LOCK.acquire(blocking=False):
        return jsonify({"error": "已有一个转换任务在运行，请等它结束后再试"}), 409

    def runner(task: Task) -> dict:
        try:
            return run_build(task)
        finally:
            BUILD_LOCK.release()

    def run_build(task: Task) -> dict:
        crop = pipeline.validate_crop(polygon, height)
        task.write(f"选区 {len(crop['polygon'])} 点，Y {crop['height'][0]}..{crop['height'][1]}")
        task.write(f"原版资源：{client['version']}（{client['path']}）")
        raw_landmarks = []
        if markers_text:
            raw = landmark_util.parse_markers(markers_text)
            raw_landmarks = raw
            task.write(f"读入地标 {len(raw_landmarks)} 个")

        job = JOBS / f"{world['id']}-{int(time.time())}"
        assets = pipeline.build_assets(Path(world["archive"]), job, crop,
                                       log=task.write, progress=task.set_progress,
                                       name=name, meta_version=meta_version, threads=threads)
        task.set_progress(0.94)
        campus_landmarks = landmark_util.to_campus_landmarks(raw_landmarks, assets["map"])
        outside = [item["name"] for item in campus_landmarks
                   if not (0 <= item["u"] <= 1 and 0 <= item["v"] <= 1)]
        if outside:
            task.write(f"警告：{len(outside)} 个地标在导出边界外（地图上不会显示）：{', '.join(outside[:6])}")
        spawn = landmark_util.guess_spawn(campus_landmarks, assets["map"])
        source = {
            "generated": datetime.now().isoformat(timespec="seconds"),
            "world": world["file"],
            "client": f"{client['version']} (bundled vanilla assets)",
        }
        output_dir = Path(CONFIG.get("outputDir") or OUT)
        archive_path = pipeline.export_payload(job, output_dir, assets, campus_landmarks, spawn, source)
        visits = json.loads((job / "payload" / "assets" / "visit-points.json").read_text(encoding="utf8"))
        missing = [item["name"] for item in campus_landmarks if item["id"] not in visits]
        if missing:
            task.write(f"警告：{len(missing)} 个地标没有生成步行落点（附近没有可站立地面）：{', '.join(missing[:6])}")
        task.set_progress(0.98)

        manifest = json.loads((job / "payload" / "campus-assets.json").read_text(encoding="utf8"))
        preview = output_dir / f"{archive_path.stem}-preview.webp"
        try:
            shutil.copy2(job / "payload" / "assets" / "world" / "overhead.webp", preview)
        except OSError:
            preview = None
        if not CONFIG.get("keepJobDirs"):
            pipeline.cleanup_job(job, log=task.write)
        return {
            "zip": f"api/download/{task.id}",
            "zipName": archive_path.name,
            "zipBytes": archive_path.stat().st_size,
            "manifest": manifest,
            "landmarks": campus_landmarks,
            "landmarksOutside": outside,
            "preview": f"api/preview/{task.id}",
            "previewImage": str(preview) if preview else "",
            "world": {k: assets["world"][k] for k in ("minX", "maxX", "minZ", "maxZ", "minY", "maxY", "tile")},
            "map": assets["map"],
            "output": str(archive_path),
        }

    task = start_task("build", runner)
    return jsonify({"task": task.id}), 202


@app.get("/api/preview/<task_id>")
def api_preview(task_id: str):
    task = TASKS.get(task_id)
    if not task or not task.result or not task.result.get("previewImage"):
        return jsonify({"error": "没有可用预览"}), 404
    path = Path(task.result["previewImage"])
    if not path.is_file():
        return jsonify({"error": "预览图已不存在"}), 404
    return send_file(path, mimetype="image/webp", max_age=0)


@app.get("/api/download/<task_id>")
def api_download(task_id: str):
    task = TASKS.get(task_id)
    if not task or task.state != "done" or not task.result:
        return jsonify({"error": "任务尚未完成"}), 404
    path = Path(task.result["output"])
    if not path.is_file():
        return jsonify({"error": "导出文件已不存在"}), 404
    return send_file(path, as_attachment=True, download_name=path.name)


@app.get("/api/task/<task_id>")
def api_task(task_id: str):
    task = TASKS.get(task_id)
    if not task:
        return jsonify({"error": "任务不存在"}), 404
    return jsonify(task.snapshot())


def run_tools() -> None:
    """Run every baker stage of one job inside this process (single unpack for one-file exes)."""
    import runpy
    stages = json.loads(os.environ.get("CAMPUS_TOOL_STAGES", "[]"))
    if not stages:
        raise SystemExit("CAMPUS_TOOL_STAGES is empty")
    sys.path.insert(0, str(pipeline.TOOLS))
    for stage in stages:
        script = pipeline.TOOLS / stage["script"]
        args = []
        for arg in stage.get("args", []):
            if arg == "@blocks":
                found = sorted(Path.cwd().glob("anvil-atlas-*/blocks.json"))
                if not found:
                    raise SystemExit("blocks.json missing")
                args.append(str(found[-1]))
            else:
                args.append(str(arg))
        sys.argv = [str(script), *args]
        runpy.run_path(str(script), run_name="__main__")


def run_tool(argv) -> None:
    """Frozen builds re-invoke themselves to run one baker stage in a clean process."""
    import runpy
    script, *tool_args = argv
    path = pipeline.TOOLS / script
    sys.path.insert(0, str(pipeline.TOOLS))
    sys.argv = [str(path), *tool_args]
    runpy.run_path(str(path), run_name="__main__")


if __name__ == "__main__":
    if "--run-tools" in sys.argv:
        run_tools()
        raise SystemExit(0)
    if "--run-tool" in sys.argv:
        position = sys.argv.index("--run-tool")
        run_tool(sys.argv[position + 1:])
        raise SystemExit(0)

    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=CONFIG.get("host", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(CONFIG.get("port", 8780)))
    parser.add_argument("--open", action="store_true", help="open the browser after starting")
    args = parser.parse_args()
    url = f"http://{args.host}:{args.port}"
    print(f"LiveAtlas campus exporter -> {url}")
    print(f"数据目录: {ROOT}")
    open_browser = args.open or os.environ.get("CAMPUS_EXPORT_OPEN") == "1" or (
        getattr(sys, "frozen", False) and os.environ.get("CAMPUS_EXPORT_OPEN") != "0")
    if open_browser:
        import threading
        import webbrowser
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(host=args.host, port=args.port, threaded=True, debug=False)
