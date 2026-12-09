"""Bake a Minecraft Java world into LiveAtlas campus assets.

The heavy lifting is done by the AnvilAtlas pipeline (`tools/`, MIT, see LICENSE-AnvilAtlas.txt):
  convert_world.py  -> volume + LOD meshes + world.json
  state_export.py   -> near-range block runs + collision catalog
  vanilla_assets.py -> texture atlas + materials.json
This module orchestrates those steps inside a per-job directory and then writes the
pieces LiveAtlas actually consumes: assets/world/**, assets/landmarks.json,
assets/visit-points.json and a small manifest, packaged as a zip.

Only the *data* is exported. The LiveAtlas campus runtime (index.html/app.js/tour.js)
stays in the LiveAtlas repository, so the exported payload is dropped into
pixel-campus/assets/ and the site is rebuilt with scripts/build-deploy.mjs.
"""
from __future__ import annotations

import gzip
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

#: True when running from the packaged .exe (PyInstaller).
FROZEN = bool(getattr(sys, "frozen", False))
#: Directory holding bundled resources (tools/, assets/, templates/) - read-only.
RESOURCE_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
#: Directory next to the exe (or the repo root) where jobs/out/.tmp are written.
ROOT = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent
TOOLS = RESOURCE_ROOT / "tools"
TMP_DIR = ROOT / ".tmp"
#: Bundled vanilla assets (Minecraft 26.3 textures/models/blockstates, no client code).
CLIENT_JAR = RESOURCE_ROOT / "assets" / "client.jar"
sys.path.insert(0, str(TOOLS))

from block_colors import appearance  # noqa: E402  (tools/)
from anvil import read_chunk, unpack  # noqa: E402

TILE = 128
EMPTY = {"air", "void_air", "cave_air", "light", "structure_void", "barrier"}
REGION_RE = re.compile(r"(?:^|/)region/r\.(-?\d+)\.(-?\d+)\.mca$")
DIM_RE = ("DIM-1/", "DIM1/", "the_nether/", "the_end/")


class PipelineError(RuntimeError):
    pass


# ---------------------------------------------------------------------------------------
# world inspection
# ---------------------------------------------------------------------------------------
def normalize_world(upload: Path, destination: Path) -> Path:
    """Copy only overworld region files into a terrain-only zip."""
    suffix = upload.suffix.lower()
    if suffix in (".schem", ".schematic", ".litematic", ".nbt", ".mcstructure"):
        raise PipelineError("这是建筑蓝图文件。请先用 WorldEdit / Litematica 放进 Java 存档并保存，再上传该存档。")
    if suffix not in (".zip", ".mcworld", ".mctemplate"):
        raise PipelineError("请上传 Java 世界 ZIP（里面的 region/r.X.Z.mca 就够）。")
    seen = {}
    try:
        with zipfile.ZipFile(upload) as src:
            names = src.namelist()
            if any(p.endswith((".ldb", "CURRENT", ".log")) and "db" in p.split("/") for p in names):
                raise PipelineError("检测到基岩版存档。请先用 Chunker 转成现代 Java Anvil 主世界。")
            for name in names:
                match = REGION_RE.search(name)
                if not match or any(dim in name for dim in DIM_RE):
                    continue
                if "dimensions" in name.split("/") and "overworld" not in name:
                    continue
                filename = "r.%s.%s.mca" % match.groups()
                if filename in seen:
                    raise PipelineError("压缩包里有多份同名区域文件，请只上传一个世界的主世界 region。")
                seen[filename] = name
            if not seen:
                if any(n.endswith(".mcr") for n in names):
                    raise PipelineError("旧版 .mcr 存档。请先在较新的 Java 客户端打开副本并重新保存。")
                raise PipelineError("没有找到主世界 region/r.X.Z.mca 地形数据。")
            with zipfile.ZipFile(destination, "w", zipfile.ZIP_STORED) as out:
                for filename, name in sorted(seen.items()):
                    out.writestr("region/" + filename, src.read(name))
    except zipfile.BadZipFile:
        raise PipelineError("无法读取 ZIP，请重新导出存档。")
    return destination


def block_name(entry) -> str:
    if isinstance(entry, dict):
        entry = entry.get("Name") or entry.get("id") or entry.get("")
    return str(entry).split(":")[-1]


def survey(archive: Path, image_path: Path | None = None, log=print) -> dict:
    """Sparse top-down survey used to pick the crop area."""
    regions = {}
    with zipfile.ZipFile(archive) as zipped:
        for name in zipped.namelist():
            match = REGION_RE.search(name)
            if not match or any(dim in name for dim in DIM_RE):
                continue
            if "dimensions" in name.split("/") and "overworld" not in name:
                continue
            regions[tuple(map(int, match.groups()))] = name
    if not regions:
        raise PipelineError("没有找到主世界 region 数据。")

    x0 = min(x for x, _ in regions) * 512
    z0 = min(z for _, z in regions) * 512
    x1 = (max(x for x, _ in regions) + 1) * 512
    z1 = (max(z for _, z in regions) + 1) * 512
    stride = max(1, round(max(x1 - x0, z1 - z0) / 900))
    img_w = max(1, (x1 - x0 + stride - 1) // stride)
    img_h = max(1, (z1 - z0 + stride - 1) // stride)
    canvas = np.full((img_h, img_w, 3), (21, 27, 24), dtype=np.uint8)
    sample_offsets = np.arange(0, 16, stride)

    chunks = 0
    y_low, y_high = 320, -65
    with zipfile.ZipFile(archive) as zipped:
        for (rx, rz), path in regions.items():
            region = zipped.read(path)
            for slot in range(1024):
                chunk = read_chunk(region, slot)
                if not chunk:
                    continue
                chunks += 1
                sections = chunk.get("sections", [])
                for section in sections:
                    palette = section.get("block_states", {}).get("palette", [])
                    if palette and any(block_name(p) not in EMPTY for p in palette):
                        y_low = min(y_low, section["Y"] * 16)
                        y_high = max(y_high, section["Y"] * 16 + 16)
                pixels = np.zeros((16, 16, 3), dtype=np.uint8)
                filled = np.zeros((16, 16), bool)
                for section in sorted(sections, key=lambda s: s["Y"], reverse=True):
                    block_states = section.get("block_states", {})
                    palette = block_states.get("palette", [])
                    if not palette:
                        continue
                    names = [block_name(p) for p in palette]
                    valid = np.array([n not in EMPTY for n in names])
                    if not valid.any():
                        continue
                    colors = np.array([appearance(n)[:3] for n in names], dtype=np.uint8)
                    if len(palette) > 1:
                        data = block_states.get("data")
                        if data is None:
                            continue
                        idx = unpack(data, max(4, (len(palette) - 1).bit_length()), 4096).reshape(16, 16, 16)
                    else:
                        idx = np.zeros((16, 16, 16), int)
                    mask = valid[idx]
                    surface = ~filled & mask.any(axis=0)
                    if surface.any():
                        zz, xx = np.where(surface)
                        yy = 15 - mask[::-1, zz, xx].argmax(axis=0)
                        pixels[zz, xx] = colors[idx[yy, zz, xx]]
                        filled |= surface
                    if filled.all():
                        break
                dx = rx * 512 + (slot % 32) * 16 - x0
                dz = rz * 512 + (slot // 32) * 16 - z0
                sub_filled = filled[np.ix_(sample_offsets, sample_offsets)]
                if sub_filled.any():
                    sz, sx = np.where(sub_filled)
                    iz = sample_offsets[sz]
                    ix = sample_offsets[sx]
                    canvas[(dz + iz) // stride, (dx + ix) // stride] = pixels[iz, ix]
                if chunks % 256 == 0:
                    log(f"扫描区块 {chunks}")

    if image_path:
        Image.fromarray(canvas).save(image_path, "PNG")
    if y_low >= y_high:
        low, high = -64, 188
    else:
        low = max(-64, min(316, int(math.floor(y_low / 4) * 4)))
        high = max(low + 4, min(320, int(math.ceil(y_high / 4) * 4)))
        if high - low > 252:
            low = high - 252
    return {
        "bounds": [x0, z0, x1, z1],
        "width": x1 - x0,
        "depth": z1 - z0,
        "regions": len(regions),
        "chunks": chunks,
        "suggestedHeight": [low, high],
    }


# ---------------------------------------------------------------------------------------
# pipeline
# ---------------------------------------------------------------------------------------
def validate_crop(polygon, height) -> dict:
    if not polygon or len(polygon) < 3:
        raise PipelineError("请在俯视图上圈出至少 3 个点的闭合选区。")
    points = []
    for point in polygon:
        if len(point) != 2 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in point):
            raise PipelineError("选区坐标格式不正确。")
        points.append([int(round(point[0])), int(round(point[1]))])
    area = abs(sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(points, points[1:] + points[:1]))) / 2
    if area < 8:
        raise PipelineError("选区太小，请重新圈选。")
    low, high = [int(v) for v in height]
    if not (-64 <= low < high <= 320):
        raise PipelineError("高度范围必须落在 -64..320。")
    if not (4 <= high - low <= 252) or (high - low) % 4:
        raise PipelineError("高度跨度必须是 4 的倍数，最大 252 格。")
    return {"polygon": points, "height": [low, high]}


MIRRORS = [
    "https://cdn.jsdelivr.net/gh/PrismarineJS/minecraft-data@master/data/pc/{version}/{name}.json",
    "https://fastly.jsdelivr.net/gh/PrismarineJS/minecraft-data@master/data/pc/{version}/{name}.json",
    "https://ghproxy.net/https://raw.githubusercontent.com/PrismarineJS/minecraft-data/master/data/pc/{version}/{name}.json",
    "https://raw.githubusercontent.com/PrismarineJS/minecraft-data/master/data/pc/{version}/{name}.json",
]


def ensure_metadata(version: str, log=print) -> None:
    """Pre-seed the PrismarineJS block/collision metadata that state_export downloads on first use.

    The tools resolve their cache through `tempfile.gettempdir()`, which is unreliable here
    (the 8.3 short TEMP path fails Python's writability probe and falls back to the working
    directory), so the bake subprocesses get TEMP/TMP pointed at .tmp/ and the files are
    seeded there. Mirrors are tried first because raw.githubusercontent.com is often blocked.
    """
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    for name in ("blocks", "blockCollisionShapes"):
        target = TMP_DIR / f"sit-{name}.json"
        if target.is_file() and target.stat().st_size > 1024:
            continue
        for legacy in (RESOURCE_ROOT / "assets" / "meta" / f"sit-{name}.json",
                       Path(os.environ.get("TEMP", "")) / f"sit-{name}.json",
                       Path.home() / "AppData" / "Local" / "Temp" / f"sit-{name}.json",
                       ROOT / f"sit-{name}.json"):
            try:
                if legacy.is_file() and legacy.stat().st_size > 1024:
                    shutil.copy2(legacy, target)
                    log(f"复用已缓存的 {legacy.name}")
                    break
            except OSError:
                continue
        if target.is_file():
            continue
        for mirror in MIRRORS:
            url = mirror.format(version=version, name=name)
            try:
                with urllib.request.urlopen(url, timeout=45) as response:
                    payload = response.read()
                if len(payload) < 1024:
                    raise ValueError("响应过小")
                json.loads(payload.decode("utf8"))
                target.write_bytes(payload)
                log(f"已缓存方块元数据 {name}.json（{len(payload) // 1024} KB）")
                break
            except Exception as error:  # noqa: BLE001 - try the next mirror
                log(f"元数据镜像失败：{url}（{error}）")
        else:
            raise PipelineError(
                f"无法下载 {name}.json，请手动下载后保存为 {target}\n"
                f"可用地址：{MIRRORS[0].format(version=version, name=name)}")


def _run(script: str, args: list, tools_dir: Path, cwd: Path, env: dict, log, progress, phase: str,
         weight: tuple, marker: str | None = None) -> None:
    if FROZEN:
        # the exe re-invokes itself and dispatches on --run-tool (see app.py)
        cmd = [sys.executable, "--run-tool", script] + [str(a) for a in args]
    else:
        cmd = [sys.executable, "-B", str(tools_dir / script)] + [str(a) for a in args]
    log("$ " + " ".join(cmd[1:]))
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf8",
                            errors="replace", bufsize=1)
    tail = []
    for line in proc.stdout:
        line = line.rstrip()
        if not line:
            continue
        log(line)
        tail = (tail + [line])[-40:]
        if marker and marker in line:
            match = re.search(r"(\d+)\s*/\s*(\d+)", line)
            if match:
                done, total = int(match.group(1)), int(match.group(2))
                if total:
                    start, end = weight
                    progress(start + (end - start) * min(1.0, done / total))
    code = proc.wait()
    if code != 0:
        detail = tail[-1] if tail else f"{script} 退出码 {code}"
        raise PipelineError(f"{phase} 失败：{detail}")


def _run_frozen_stages(stages: list, job: Path, env: dict, log, progress) -> None:
    """Run every baker stage inside ONE child process.

    A PyInstaller one-file build has to unpack ~300 MB before Python starts, so spawning one
    child per stage would unpack three times. The child dispatches on --run-tools and runs the
    stages back to back (see app.run_tools).
    """
    env = {**env, "CAMPUS_TOOL_STAGES": json.dumps(stages)}
    cmd = [sys.executable, "--run-tools"]
    log("$ --run-tools " + " | ".join(stage["script"] for stage in stages))
    proc = subprocess.Popen(cmd, cwd=job, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf8",
                            errors="replace", bufsize=1)
    tail = []
    for line in proc.stdout:
        line = line.rstrip()
        if not line:
            continue
        log(line)
        tail = (tail + [line])[-40:]
        if "Meshed" in line:
            match = re.search(r"(\d+)\s*/\s*(\d+)", line)
            if match and int(match.group(2)):
                progress(0.04 + 0.51 * min(1.0, int(match.group(1)) / int(match.group(2))))
        elif line.startswith("row ") and "states" in line:
            progress(0.62)
        elif "Baked" in line:
            progress(0.86)
        elif "block IDs resolved" in line:
            progress(0.93)
    code = proc.wait()
    if code != 0:
        detail = tail[-1] if tail else f"--run-tools 退出码 {code}"
        raise PipelineError(f"烘焙失败：{detail}")


def build_assets(archive: Path, job: Path, crop: dict, log, progress,
                 name: str = "world", meta_version: str = "1.21.11",
                 client_jar: Path | None = None, threads: int = 4) -> dict:
    """Run the full bake and return a dict describing the generated campus assets."""
    client_jar = Path(client_jar or CLIENT_JAR)
    if not client_jar.is_file():
        raise PipelineError(f"内置原版资源包缺失：{client_jar}（可用 dev/make_client_jar.py 重新生成）")

    job.mkdir(parents=True, exist_ok=True)
    if FROZEN:
        tools_dir = TOOLS
    else:
        tools_dir = job / "tools"
        if tools_dir.exists():
            shutil.rmtree(tools_dir)
        shutil.copytree(TOOLS, tools_dir, ignore=shutil.ignore_patterns("__pycache__"))
    ensure_metadata(meta_version or "1.21.11", log=log)
    free = shutil.disk_usage(ROOT).free / 2 ** 30
    log(f"磁盘剩余 {free:.1f} GB（{ROOT}）；转换线程数 {max(1, threads)}")

    world_dir = job / "dist" / "assets" / "world"
    world_dir.mkdir(parents=True, exist_ok=True)

    # Cap BLAS/numba worker threads: the baker already saturates a couple of cores and letting
    # every stage grab all cores is what makes an unattended export freeze the whole desktop.
    env = {
        **os.environ,
        "VOXEL_CONFIG": json.dumps(crop),
        "VOXEL_CACHE": str(job),
        "VOXEL_OUTPUT": str(world_dir),
        "VOXEL_DIST": str(job / "dist"),
        "VOXEL_META_VERSION": str(meta_version or "1.21.11"),
        "TEMP": str(TMP_DIR),
        "TMP": str(TMP_DIR),
        "TMPDIR": str(TMP_DIR),
        "NUMBA_NUM_THREADS": str(max(1, threads)),
        "OMP_NUM_THREADS": str(max(1, threads)),
        "MKL_NUM_THREADS": str(max(1, threads)),
        "OPENBLAS_NUM_THREADS": str(max(1, threads)),
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    env.pop("PYTHONPATH", None)

    if FROZEN:
        _run_frozen_stages([
            {"script": "convert_world.py", "args": [str(archive)]},
            {"script": "state_export.py", "args": [str(archive), str(client_jar)]},
            {"script": "vanilla_assets.py", "args": [str(client_jar), "@blocks"]},
        ], job, env, log, progress)
    else:
        _run("convert_world.py", [archive], tools_dir, job, env, log, progress,
             "地形转换", (0.04, 0.55), marker="Meshed")
        _run("state_export.py", [archive, client_jar], tools_dir, job, env, log, progress,
             "近景方块与碰撞", (0.55, 0.85), marker="row")
        block_files = sorted(job.glob("anvil-atlas-*/blocks.json"), key=lambda p: p.stat().st_mtime)
        if not block_files:
            raise PipelineError("地形转换没有产出 blocks.json。")
        blocks = block_files[-1]
        _run("vanilla_assets.py", [client_jar, blocks], tools_dir, job, env, log, progress,
             "材质图集", (0.85, 0.93))
    if not (world_dir / "world.json").exists():
        raise PipelineError("转换没有产出 world.json，选区里可能没有可见地形。")

    world = json.loads((world_dir / "world.json").read_text(encoding="utf8"))
    if not world.get("tiles"):
        raise PipelineError("选区里没有可显示的方块，请调整边界或高度范围。")

    map_info = crop_overhead(world_dir, world, crop["polygon"])
    world["map"] = {"scale": map_info["scale"], "cx": map_info["cx"], "cz": map_info["cz"],
                    "width": map_info["mapWidth"], "height": map_info["mapHeight"]}
    (world_dir / "world.json").write_text(json.dumps(world, separators=(",", ":")), encoding="utf8")

    cache_dirs = sorted(job.glob("anvil-atlas-*"), key=lambda p: p.stat().st_mtime)
    progress(0.93)
    return {
        "world": world,
        "map": map_info,
        "worldDir": world_dir,
        "cacheDir": cache_dirs[-1] if cache_dirs else None,
        "name": name,
    }


def crop_overhead(world_dir: Path, world: dict, polygon=None) -> dict:
    """Return LiveAtlas map info for the baked top-down render.

    The render already spans the tile-aligned world bounds, and the campus minimap draws it
    across `world.bounds`, so the image must not be cropped: cropping it would push the
    minimap out of alignment. Landmark u/v are computed against the same bounds.
    """
    image_path = world_dir / "overhead.webp"
    if not image_path.exists():
        raise PipelineError("没有生成俯视图 overhead.webp。")
    width = world["maxX"] - world["minX"]
    depth = world["maxZ"] - world["minZ"]
    img = Image.open(image_path).convert("RGB")
    if img.width > 1600:
        img.resize((1600, max(1, round(1600 * img.height / img.width))), Image.LANCZOS).save(
            image_path, lossless=True, method=4)

    map_width = 1400
    map_height = max(1, round(map_width * depth / width))
    scale = map_width / width
    return {
        "image": "assets/world/overhead.webp",
        "width": width,
        "height": depth,
        "minX": world["minX"],
        "maxX": world["maxX"],
        "minZ": world["minZ"],
        "maxZ": world["maxZ"],
        "scale": scale,
        "cx": -world["minX"] * scale,
        "cz": -world["minZ"] * scale,
        "mapWidth": map_width,
        "mapHeight": map_height,
    }


def export_payload(job: Path, out_dir: Path, assets: dict, landmarks: list, spawn,
                   source: dict) -> Path:
    """Package only what LiveAtlas needs, ready to drop into pixel-campus/assets/."""
    world_dir = assets["worldDir"]
    map_info = assets["map"]
    payload = job / "payload"
    if payload.exists():
        shutil.rmtree(payload)
    (payload / "assets").mkdir(parents=True)

    shutil.copytree(world_dir, payload / "assets" / "world")

    data = {
        "landmarks": landmarks,
        "spawn": spawn,
        "map": {k: map_info[k] for k in ("image", "width", "height", "minX", "maxX", "minZ", "maxZ")},
    }
    (payload / "assets" / "landmarks.json").write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf8")

    visits = build_visit_points(payload / "assets" / "world", data, cache_dir=assets.get("cacheDir"))
    (payload / "assets" / "visit-points.json").write_text(
        json.dumps(visits, ensure_ascii=False, separators=(",", ":")), encoding="utf8")

    manifest = {
        "format": "liveatlas-campus-assets/1",
        "generated": source.get("generated"),
        "name": assets["name"],
        "world": {k: assets["world"][k] for k in ("minX", "maxX", "minZ", "maxZ", "minY", "maxY", "tile")},
        "tiles": len(assets["world"]["tiles"]),
        "landmarks": len(landmarks),
        "visitPoints": len(visits),
        "map": data["map"],
        "source": source.get("world"),
        "client": source.get("client"),
        "note": "解压后把 assets/ 覆盖到 campus/assets/，再执行 scripts/build-deploy.mjs。",
    }
    (payload / "campus-assets.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf8")

    out_dir.mkdir(parents=True, exist_ok=True)
    archive = out_dir / f"{assets['name']}-campus-assets.zip"
    if archive.exists():
        archive.unlink()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in sorted(payload.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(payload).as_posix())
    return archive


# ---------------------------------------------------------------------------------------
# visit points
# ---------------------------------------------------------------------------------------
NON_WALKABLE_EXACT = {
    "air", "water", "lava", "bubble_column", "seagrass", "tall_seagrass", "kelp", "kelp_plant",
    "lily_pad", "vine", "cobweb", "cactus", "magma_block", "campfire", "soul_campfire",
    "sweet_berry_bush", "powder_snow", "iron_bars", "chain", "glass_pane", "end_rod",
    "scaffolding", "bamboo",
}
NON_WALKABLE_SUBSTRINGS = ("_leaves", "_fence", "_wall", "_pane", "_bars", "stained_glass", "water")


def _build_walkable_mask(cache_dir: Path | None, shape: tuple[int, int]) -> np.ndarray | None:
    if not cache_dir:
        return None
    tops_path = Path(cache_dir) / "tops.npy"
    blocks_path = Path(cache_dir) / "blocks.json"
    if not (tops_path.is_file() and blocks_path.is_file()):
        return None
    try:
        tops = np.load(tops_path)
        names = json.loads(blocks_path.read_text(encoding="utf8"))
        if tops.shape != shape or not names:
            return None
        ok = np.array([
            bool(i) and n not in NON_WALKABLE_EXACT and not any(s in n for s in NON_WALKABLE_SUBSTRINGS)
            for i, n in enumerate(names)
        ], dtype=bool)
        return ok[np.clip(tops, 0, len(ok) - 1)]
    except Exception:
        return None


def build_visit_points(world_dir: Path, data: dict, cache_dir: Path | None = None) -> dict:
    """Pick a standable walk point near each landmark from the baked height map.

    The viewer expects [x, y, z, dirX, dirZ] where y is the *feet* level and (dirX, dirZ)
    points at the landmark. Without this LiveAtlas falls back to a hard-coded spawn.
    """
    world = json.loads((world_dir / "world.json").read_text(encoding="utf8"))
    min_x, min_z, min_y = world["minX"], world["minZ"], world["minY"]
    width, depth = world["maxX"] - min_x, world["maxZ"] - min_z
    heights_raw = np.frombuffer(gzip.decompress((world_dir / "heights.bin.gz").read_bytes()), np.uint8)
    heights = heights_raw.reshape(depth, width).astype(np.int16)
    walkable = _build_walkable_mask(cache_dir, heights.shape)

    visits = {}
    for landmark in data.get("landmarks", []):
        try:
            x, z = float(landmark["x"]), float(landmark["z"])
        except (KeyError, TypeError, ValueError):
            continue
        ix, iz = int(round(x - min_x)), int(round(z - min_z))
        if not (0 <= ix < width and 0 <= iz < depth):
            continue
        point = _find_walk_point(heights, ix, iz, walkable)
        if not point:
            continue
        cx, cz, ground = point
        dx, dz = ix - cx, iz - cz
        length = math.hypot(dx, dz) or 1
        visits[landmark["id"]] = {"walk": [
            round(cx + min_x + 0.5, 1),
            int(ground + min_y),
            round(cz + min_z + 0.5, 1),
            round(dx / length, 3),
            round(dz / length, 3),
        ]}
    return visits


def _find_walk_point(heights: np.ndarray, ix: int, iz: int, walkable: np.ndarray | None = None):
    """Find a standable spot near the landmark, preferring street level over rooftops/water.

    A flat patch alone is not enough: a large roof or river is flat too. The reference is
    taken from the low percentile of walkable ground in a wide window (roads, plazas, lawns),
    so roofs, rivers, and tree canopies are rejected even when the landmark sits near them.
    """
    depth, width = heights.shape
    z0, z1 = max(0, iz - 40), iz + 41
    x0, x1 = max(0, ix - 40), ix + 41
    wide = heights[z0:z1, x0:x1]
    if walkable is not None:
        wide_ok = walkable[z0:z1, x0:x1] & (wide > 0)
        known = wide[wide_ok] if wide_ok.sum() >= 24 else wide[wide > 0]
    else:
        known = wide[wide > 0]
    if known.size < 24:
        return None
    reference = int(np.percentile(known, 12))
    # First pass requires walkable solid ground; second pass relaxes walkable check only if needed.
    passes = (True, False) if walkable is not None else (False,)
    for require_walkable in passes:
        for radius in range(6, 56, 2):
            for step in range(32):
                angle = step * math.pi / 16
                cx = int(round(ix + math.cos(angle) * radius))
                cz = int(round(iz + math.sin(angle) * radius))
                if not (2 <= cx < width - 2 and 2 <= cz < depth - 2):
                    continue
                if require_walkable and not walkable[cz - 1:cz + 2, cx - 1:cx + 2].all():
                    continue
                ground = int(heights[cz, cx])
                if ground <= 0 or ground > reference + 4:
                    continue  # roof, upper floor or a wall top
                patch = heights[cz - 3:cz + 4, cx - 2:cx + 3]
                if int(patch.max()) - int(patch.min()) > 1:
                    continue
                return cx, cz, ground
        # last resort within this pass: closest column at the reference level
        for radius in range(6, 80, 2):
            for step in range(32):
                angle = step * math.pi / 16
                cx = int(round(ix + math.cos(angle) * radius))
                cz = int(round(iz + math.sin(angle) * radius))
                if not (2 <= cx < width - 2 and 2 <= cz < depth - 2):
                    continue
                if require_walkable and not walkable[cz, cx]:
                    continue
                ground = int(heights[cz, cx])
                if ground > 0 and ground <= reference + 2:
                    return cx, cz, ground
    return None


def cleanup_job(job: Path, log=print) -> int:
    """Delete the heavy intermediates of a finished job (voxel cache, meshes, payload).

    The exported zip already contains everything LiveAtlas needs, so keeping the job directory
    only wastes tens of GB on a large export.
    """
    freed = 0
    for pattern in ("anvil-atlas-*", "payload", "dist", "tools"):
        for path in sorted(job.glob(pattern)):
            try:
                size = sum(item.stat().st_size for item in path.rglob("*") if item.is_file())
            except OSError:
                size = 0
            shutil.rmtree(path, ignore_errors=True)
            freed += size
    if freed:
        log(f"清理中间产物，释放 {freed / 2 ** 30:.1f} GB")
    return freed
