"""Create a tiny synthetic Anvil world so the exporter can be tested without a real save.

Layout: 4x4 chunks (64x64 blocks) of flat grass at y=-1 over stone, plus a 6x6 stone
tower in chunk (1,1) so LOD meshing and close-range block models have something to do.
"""
from __future__ import annotations

import math
import struct
import sys
import zipfile
import zlib
from pathlib import Path


def s(text: str) -> bytes:
    data = text.encode("utf8")
    return struct.pack(">H", len(data)) + data


def tag(tag_id: int, name: str, payload: bytes) -> bytes:
    return bytes([tag_id]) + s(name) + payload


def compound(entries) -> bytes:
    return b"".join(tag(*entry) for entry in entries) + b"\x00"


def list_tag(payloads, subtype: int) -> bytes:
    return bytes([subtype]) + struct.pack(">i", len(payloads)) + b"".join(payloads)


def palette_section(y: int, palette, indices=None) -> bytes:
    """indices: list of 4096 ints (y,x,z) or None for a single-block section."""
    palette_payload = list_tag([compound([(8, "Name", s(name))]) for name in palette], 10)
    block_states = [(9, "palette", palette_payload)]
    if len(palette) > 1:
        block_states.append((12, "data", pack_indices(indices, max(4, (len(palette) - 1).bit_length()))))
    return compound([(1, "Y", struct.pack(">b", y)), (10, "block_states", compound(block_states))])


def pack_indices(indices, bits: int) -> bytes:
    per_long = 64 // bits
    long_count = math.ceil(len(indices) / per_long)
    longs = [0] * long_count
    for i, value in enumerate(indices):
        longs[i // per_long] |= (value & ((1 << bits) - 1)) << ((i % per_long) * bits)
    return struct.pack(">i", long_count) + struct.pack(">%dQ" % long_count, *longs)


def chunk_nbt(cx: int, cz: int) -> bytes:
    sections = []
    for y in (-4, -3, -2):
        sections.append(palette_section(y, ["stone"]))
    sections.append(palette_section(-1, ["grass_block"]))

    # tower: 6x6 stone block from y=0..3 in the middle of chunk (1,1)
    if (cx, cz) == (1, 1):
        indices = []
        for x in range(16):
            for z in range(16):
                for yy in range(16):
                    inside = 5 <= x < 11 and 5 <= z < 11 and yy < 4
                    indices.append(1 if inside else 0)
        sections.append(palette_section(0, ["air", "stone"], indices))

    body = compound([(9, "sections", list_tag(sections, 10))])
    return b"\x0a" + s("") + body + b"\x00"


def write_region(path: Path, chunks: dict[int, bytes]) -> None:
    header = bytearray(8192)
    data = bytearray()
    sector = 2
    for slot, nbt in sorted(chunks.items()):
        compressed = zlib.compress(nbt, 6)
        payload = struct.pack(">I", len(compressed) + 1) + b"\x02" + compressed
        sectors = math.ceil(len(payload) / 4096)
        header[slot * 4:slot * 4 + 3] = sector.to_bytes(3, "big")
        header[slot * 4 + 3] = sectors
        data += payload + b"\x00" * (sectors * 4096 - len(payload))
        sector += sectors
    path.write_bytes(bytes(header) + bytes(data))


def main(target: Path) -> None:
    chunks = {(cx + cz * 32): chunk_nbt(cx, cz) for cz in range(4) for cx in range(4)}
    tmp = target.with_suffix(".mca")
    write_region(tmp, chunks)
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as zf:
        zf.write(tmp, "region/r.0.0.mca")
    tmp.unlink()
    print(f"wrote {target} ({target.stat().st_size:,} bytes, {len(chunks)} chunks)")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "test-world.zip"))
