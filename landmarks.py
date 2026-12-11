"""Turn map markers into LiveAtlas campus landmarks.

LiveAtlas reads `assets/landmarks.json` as:
  {landmarks: [{id, name, category, x, y, z, u, v, description}], spawn: [x,y,z],
   map: {image, width, height, minX, maxX, minZ, maxZ}}

`u`/`v` are normalised position on the top-down map image. The 2D map passes a landmark's
MC x/z to the viewer, so keeping u/v correct keeps the campus map panel consistent.

Accepted inputs:
  * Dynmap marker JSON (`tiles/_markers_/marker_*.json`), e.g. map.sitmc.club's marker file
  * a plain list: [{"name": "...", "x": 0, "z": 0, "y": 40, "category": "...", "description": "..."}]
  * an existing campus landmarks.json (re-import / edit)
"""
from __future__ import annotations

import html
import json
import re
import unicodedata
import urllib.request

TAG_RE = re.compile(r"<[^>]+>")
SPACE_RE = re.compile(r"\s+")


def strip_html(value: str) -> str:
    text = TAG_RE.sub(" ", str(value or ""))
    text = html.unescape(text)
    return SPACE_RE.sub(" ", text).strip()


def slugify(value: str, fallback: str) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text[:48] or fallback


def _iter_dynmap(payload: dict):
    """Yield (set_label, marker_id, marker) from a Dynmap marker file."""
    for set_id, marker_set in (payload.get("sets") or {}).items():
        if not isinstance(marker_set, dict):
            continue
        label = strip_html(marker_set.get("label") or set_id) or set_id
        for marker_id, marker in (marker_set.get("markers") or {}).items():
            if isinstance(marker, dict) and _number(marker.get("x")) is not None and _number(marker.get("z")) is not None:
                yield label, marker_id, marker


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None  # reject NaN


URL_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)


def _fetch_markers(url: str) -> str:
    """Let people paste the Dynmap marker URL instead of the JSON body."""
    request = urllib.request.Request(url, headers={"User-Agent": "CampusExport/1.0"})
    with urllib.request.urlopen(request, timeout=25) as response:
        return response.read().decode("utf-8-sig", "replace")


def _parse_json(text: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        head = text[:120].replace("\n", " ").replace("\r", " ")
        looks_html = text.lstrip().startswith("<")
        hint = "看起来是 HTML / 网页内容" if looks_html else "不是合法的 JSON"
        raise ValueError(
            f"地标数据解析失败（第 {error.lineno} 行第 {error.colno} 列）：{hint}。"
            f"内容开头是：{head!r}。\n"
            "请粘贴 Dynmap 的 marker_world.json 内容，或直接粘贴它的 URL"
            "（例如 https://map.sitmc.club/tiles/_markers_/marker_world.json）；"
            "不需要地标就把这个框清空。"
        ) from error


def parse_markers(payload) -> list[dict]:
    """Normalise any accepted input into a list of raw landmark dicts."""
    if isinstance(payload, str):
        text = payload.strip().lstrip("\ufeff")
        if not text:
            raise ValueError("地标输入是空的：不需要地标请清空该输入框。")
        if URL_RE.match(text):
            try:
                text = _fetch_markers(text)
            except Exception as error:  # noqa: BLE001 - surfaced to the UI
                raise ValueError(f"下载地标 URL 失败：{error}") from error
        payload = _parse_json(text)
    if isinstance(payload, list):
        entries = payload
        result = []
        for index, item in enumerate(entries):
            if not isinstance(item, dict):
                continue
            x, z = _number(item.get("x")), _number(item.get("z"))
            if x is None or z is None:
                continue
            y_val = _number(item.get("y"))
            result.append({
                "id": item.get("id") or "",
                "name": strip_html(item.get("name") or item.get("label") or f"地点 {index + 1}"),
                "category": strip_html(item.get("category") or item.get("set") or "地点") or "地点",
                "x": x,
                "y": 40 if y_val is None else y_val,
                "z": z,
                "description": strip_html(item.get("description") or item.get("desc") or ""),
            })
        return result

    if not isinstance(payload, dict):
        raise ValueError("无法识别的地标数据格式。")

    if "sets" in payload:
        result = []
        for category, marker_id, marker in _iter_dynmap(payload):
            y_val = _number(marker.get("y"))
            result.append({
                "id": marker_id or "",
                "name": strip_html(marker.get("label") or marker.get("name") or marker_id),
                "category": category,
                "x": _number(marker.get("x")),
                "y": 40 if y_val is None else y_val,
                "z": _number(marker.get("z")),
                "description": strip_html(marker.get("desc") or marker.get("description") or ""),
            })
        return result

    if "landmarks" in payload:
        return parse_markers(payload["landmarks"])

    raise ValueError("JSON 里没有 sets / landmarks，也没有坐标列表。")


def to_campus_landmarks(raw: list[dict], map_info: dict) -> list[dict]:
    """Add stable ids and normalised u/v for the campus map panel."""
    width = max(1e-6, map_info["maxX"] - map_info["minX"])
    height = max(1e-6, map_info["maxZ"] - map_info["minZ"])
    used, landmarks = set(), []
    for index, item in enumerate(raw):
        identifier = slugify(item.get("id") or "", "") or slugify(item.get("name") or "", f"place-{index + 1}")
        base, suffix = identifier, 2
        while identifier in used:
            identifier = f"{base}-{suffix}"
            suffix += 1
        used.add(identifier)
        landmarks.append({
            "id": identifier,
            "name": item.get("name") or identifier,
            "category": item.get("category") or "地点",
            "x": round(item["x"], 1),
            "y": round(item.get("y") if item.get("y") is not None else 40, 1),
            "z": round(item["z"], 1),
            "u": round((item["x"] - map_info["minX"]) / width, 6),
            "v": round((item["z"] - map_info["minZ"]) / height, 6),
            "description": item.get("description") or "",
        })
    return landmarks


def guess_spawn(landmarks: list[dict], map_info: dict) -> list[float]:
    """A safe-ish default spawn: first landmark, else the map centre, lifted a little."""
    if landmarks:
        first = landmarks[0]
        return [round(first["x"], 1), round(first["y"] + 18, 1), round(first["z"], 1)]
    return [round((map_info["minX"] + map_info["maxX"]) / 2, 1), 80, round((map_info["minZ"] + map_info["maxZ"]) / 2, 1)]
