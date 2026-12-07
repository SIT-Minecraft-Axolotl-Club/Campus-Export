"""Diagnose the grey water tile and prototype a better visit-point heuristic."""
import gzip
import json
import zipfile
from pathlib import Path

import numpy as np

ZIP = Path(r"D:\project\campus-exporter\out\campus-campus-assets.zip")
OLD_VISITS = Path(r"D:\project\deploy-pr1\campus-assets-old\visit-points.json")


def main():
    z = zipfile.ZipFile(ZIP)
    world = json.loads(z.read("assets/world/world.json"))
    materials = json.loads(z.read("assets/world/materials.json"))
    from PIL import Image
    import io
    atlas = np.asarray(Image.open(io.BytesIO(z.read("assets/world/blocks.png"))).convert("RGB"))
    cols = materials["columns"]

    def tile_mean(slot):
        row, col = divmod(slot, cols)
        return atlas[row * 32 + 8:row * 32 + 24, col * 32 + 8:col * 32 + 24].reshape(-1, 3).mean(0)

    palette = np.asarray(world["palette"])[:, :3].astype(float)
    faces = materials["faces"]
    print("palette entries that are clearly blue (b > r*1.25):")
    for i, rgb in enumerate(palette):
        if rgb[2] > rgb[0] * 1.25 and rgb[2] > 90:
            tile = tile_mean(faces[i][0])
            print(f"  id={i} palette={rgb.round().astype(int).tolist()} tile={tile.round().astype(int).tolist()}")

    # ---- visit points: prototype with a low-percentile reference height
    heights = np.frombuffer(gzip.decompress(z.read("assets/world/heights.bin.gz")), np.uint8)
    depth = world["maxZ"] - world["minZ"]
    width = world["maxX"] - world["minX"]
    heights = heights.reshape(depth, width).astype(np.int16)
    landmarks = json.loads(z.read("assets/landmarks.json"))["landmarks"]

    def find(ix, iz):
        window = heights[max(0, iz - 40):iz + 41, max(0, ix - 40):ix + 41]
        known = window[window > 0]
        if known.size < 32:
            return None
        ref = int(np.percentile(known, 12))
        for radius in range(6, 56, 2):
            for step in range(32):
                angle = step * np.pi / 16
                cx = int(round(ix + np.cos(angle) * radius))
                cz = int(round(iz + np.sin(angle) * radius))
                if not (2 <= cx < width - 2 and 2 <= cz < depth - 2):
                    continue
                ground = int(heights[cz, cx])
                if ground <= 0 or ground > ref + 4:
                    continue
                patch = heights[cz - 3:cz + 4, cx - 2:cx + 3]
                if int(patch.max()) - int(patch.min()) > 1:
                    continue
                return cx, cz, ground, ref
        return None

    old = json.loads(OLD_VISITS.read_text(encoding="utf8"))
    rows = []
    for lm in landmarks:
        ix = int(round(lm["x"] - world["minX"]))
        iz = int(round(lm["z"] - world["minZ"]))
        if not (0 <= ix < width and 0 <= iz < depth):
            continue
        found = find(ix, iz)
        if not found:
            rows.append((lm["name"], None, None))
            continue
        cx, cz, ground, ref = found
        y = int(ground + world["minY"])
        rows.append((lm["name"], y, ref))
    ys = [r[1] for r in rows if r[1] is not None]
    print("\nvisit heuristic: found", len(ys), "of", len(rows), "y range", min(ys), "..", max(ys))
    high = [r for r in rows if r[1] is not None and r[1] > 20]
    print("still high (>20):", high[:8])


if __name__ == "__main__":
    main()
