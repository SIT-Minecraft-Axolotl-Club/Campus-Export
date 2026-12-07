"""Sync the WeChat/QQ browser guard from the LiveAtlas template into this project's templates.

Usage:
  python scripts/inject_guard.py [path/to/LiveAtlas/deploy/index.template.html]

Without an argument it looks for ../LiveAtlas/deploy/index.template.html next to this repo.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT.parent / "LiveAtlas" / "deploy" / "index.template.html"
MARK = "browser-guard:start"
END = "browser-guard:end"

REPLACEMENTS = [
    ("window.liveAtlasConfig", "window.campusExporterConfig"),
    ("laBrowserGuardDismissed", "campusExporterGuardDismissed"),
    ("__laBrowserGuard", "__ceBrowserGuard"),
    ("__laBrowserGuardInfo", "__ceBrowserGuardInfo"),
    ("地图与实景漫游无法正常加载和拖动", "资源导出器无法在 App 内置浏览器里正常上传和转换"),
    ("window.liveAtlasConfig.ui.browserGuard = false 可整站关闭",
     "window.campusExporterConfig.ui.browserGuard = false 可整站关闭"),
    ("注意：根目录 index.html 与 deploy/index.template.html 中的同一段要保持一致。",
     "这一段由 LiveAtlas 的 deploy/index.template.html 同步而来，改遮罩时两边一起改。"),
]


def adapt(text: str) -> str:
    for old, new in REPLACEMENTS:
        text = text.replace(old, new)
    return text


def main(source: Path) -> None:
    content = source.read_text(encoding="utf8")
    starts = [m.start() for m in re.finditer(MARK, content)]
    ends = [m.end() for m in re.finditer(END, content)]
    if len(starts) != 2 or len(ends) != 2:
        raise SystemExit(f"expected 2 guard blocks in {source}, found {len(starts)}")

    head_end = content.index("</head>", starts[0])
    # the guard's own <style> is the last one before </head>; bundle tags that follow are not ours
    style_end = content.rindex("</style>", starts[0], head_end) + len("</style>")
    body_end = content.index("\n", ends[1]) if "\n" in content[ends[1]:] else len(content)
    head = content[content.rindex("<!--", 0, starts[0]):style_end]
    body = content[content.rindex("<!--", 0, starts[1]):body_end]

    (ROOT / "templates" / "browser-guard-head.html").write_text(adapt(head), encoding="utf8")
    (ROOT / "templates" / "browser-guard-body.html").write_text(adapt(body), encoding="utf8")
    print(f"synced guard from {source}: head {len(head)} bytes, body {len(body)} bytes")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT)
