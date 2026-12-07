"""Bake four sun directions into one RGBA texture at four-block resolution."""
import gzip
import json
from pathlib import Path
import numpy as np
from PIL import Image

def build_sunlight(output):
    config = json.loads((output / "world.json").read_text(encoding="utf-8"))
    width = config["maxX"] - config["minX"]
    depth = config["maxZ"] - config["minZ"]
    h = np.frombuffer(gzip.decompress((output / "heights.bin.gz").read_bytes()), np.uint8)
    roof = h.reshape(depth // 4, 4, width // 4, 4).max((1,3)).astype(np.float32)
    pad = 76
    extended = np.pad(roof, pad, constant_values=0)
    channels = []
    for azimuth, altitude in [(12,17), (86,65), (145,42), (186,13)]:
        azimuth, altitude = np.deg2rad([azimuth, altitude])
        horizon = roof - 2
        for s in range(1, pad):
            dx = round(s * np.cos(azimuth))
            dz = round(s * np.sin(azimuth))
            sample = extended[pad+dz:pad+dz+roof.shape[0], pad+dx:pad+dx+roof.shape[1]]
            horizon = np.maximum(horizon, sample - 4*s*np.tan(altitude))
        channels.append(horizon.clip(0,255).astype(np.uint8))
    Image.fromarray(np.stack(channels, axis=-1)).save(output / "sunlight.png", optimize=True)

if __name__ == "__main__":
    build_sunlight(Path(__file__).resolve().parents[1] / "dist/assets/world")

