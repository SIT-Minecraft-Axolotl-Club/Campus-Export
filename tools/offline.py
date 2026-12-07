"""Build a classic-script resource pack for opening dist/index.html via file://."""
import base64
import json
import mimetypes
from pathlib import Path

DIST = Path(__file__).resolve().parents[1] / "dist"
MIME = {".gz": "application/octet-stream", ".js": "text/javascript",
        ".ogg": "audio/ogg", ".mp3": "audio/mpeg", ".wav": "audio/wav", ".webp": "image/webp"}
LOADER = r"""
const urls=new Map(), decoder=new TextDecoder();
globalThis.anvilAtlasFile=function resolve(name) {
  if(urls.has(name))return urls.get(name);
  const entry=files[name];
  if(!entry)throw Error('游戏文件缺失 '+name);
  const raw=atob(entry[1]), bytes=new Uint8Array(raw.length);
  for(let i=0;i<bytes.length;i++)bytes[i]=raw.charCodeAt(i);
  let content=bytes;
  if(name.endsWith('.js')&&name!=='block-worker.js'){
    const folder=name.slice(0,name.lastIndexOf('/')+1);
    content=decoder.decode(bytes).replace(/(\bfrom\s*['"])\.\/([^'"]+\.js)(['"])/g,
      (_,open,path,close)=>open+resolve(folder+path)+close);
  }
  const url=URL.createObjectURL(new Blob([content],{type:entry[0]}));
  urls.set(name,url);
  delete files[name];
  return url;
};
})();
"""

def main():
    output = DIST / "offline.js"
    paths = sorted(p for p in DIST.rglob("*") if p.is_file() and
                   (p.relative_to(DIST).parts[0] == "assets" or p.suffix == ".js") and
                   p.name not in {"offline.js", "boot.js"})
    with output.open("w", encoding="utf8", newline="\n") as dest:
        dest.write("(()=>{const files={\n")
        for p in paths:
            mime = MIME.get(p.suffix) or mimetypes.guess_type(p.name)[0] or "application/octet-stream"
            dest.write(json.dumps(p.relative_to(DIST).as_posix()) + ":" +
                       json.dumps([mime, base64.b64encode(p.read_bytes()).decode("ascii")]) + ",\n")
        dest.write("};\n" + LOADER)
    print(f"Packed {len(paths)} resources, {output.stat().st_size:,} bytes")

if __name__ == "__main__":
    main()
