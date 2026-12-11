"""Offline Anvil-to-mesh converter for Minecraft Java worlds.

Requires numpy, scipy, pillow and numba. The Anvil archive is read-only.
"""
import argparse
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import tempfile
import time
import zipfile
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from anvil import read_chunk, unpack

ROOT=Path(__file__).resolve().parents[1]
OUTPUT=Path(os.environ.get('VOXEL_OUTPUT') or ROOT/'dist/assets/world')
TILE=128
# Default fallback polygon when invoked directly without VOXEL_CONFIG.
SCALE = 1.0
MAP_X = 0.0
MAP_Z = 0.0
DEFAULT_POLY = [(-256, -256), (256, -256), (256, 256), (-256, 256)]
config = json.loads(os.environ.get('VOXEL_CONFIG', '{}'))
POLY = config.get('polygon', DEFAULT_POLY)
X0=min(x for x,z in POLY)//TILE*TILE
X1=math.ceil(max(x for x,z in POLY)/TILE)*TILE
Z0=min(z for x,z in POLY)//TILE*TILE
Z1=math.ceil(max(z for x,z in POLY)/TILE)*TILE
Y0,Y1=config.get('height',[-20,124])
W=X1-X0
D=Z1-Z0
H=Y1-Y0
EMPTY={'air','void_air','cave_air','light','structure_void','barrier'}
def mask():
    img=Image.new('L',(W,D))
    ImageDraw.Draw(img).polygon([(x-X0,z-Z0) for x,z in POLY],fill=255)
    return np.asarray(img)>0

def block_name(entry):
    if isinstance(entry,dict):
        entry=entry.get('Name') or entry.get('id') or entry.get('')
    return entry.split(':')[-1]

def make_volume(archive,cache):
    cache.mkdir(exist_ok=True,parents=True)
    v=np.lib.format.open_memmap(cache/'volume.npy','w+',dtype='uint16',shape=(D,H,W))
    footprint=mask()
    ids={'air':0}
    blocks=0
    with zipfile.ZipFile(archive) as zipped:
        paths={s.split('/')[-1]:s for s in zipped.namelist() if '/region/' in '/'+s and not any(v in s for v in ('DIM-1/','DIM1/','the_nether/','the_end/')) and ('dimensions' not in s.split('/') or 'overworld' in s)}
        for rz in range(Z0//512,(Z1-1)//512+1):
            for rx in range(X0//512,(X1-1)//512+1):
                name=f'r.{rx}.{rz}.mca'
                if name not in paths:continue
                region=zipped.read(paths[name])
                for slot in range(1024):
                    x=rx*512+16*(slot%32)-X0
                    z=rz*512+16*(slot//32)-Z0
                    if not (0<=x<W and 0<=z<D) or not footprint[z:z+16,x:x+16].any():continue
                    chunk=read_chunk(region,slot)
                    if not chunk:continue
                    for sec in chunk.get('sections',[]):
                        start=sec['Y']*16
                        if start>=Y1 or start+16<=Y0:continue
                        state=sec.get('block_states',{})
                        palette=[block_name(p) for p in state.get('palette',[])]
                        if not palette or (len(palette)==1 and palette[0] in EMPTY): continue
                        lut=np.array([0 if name in EMPTY else ids.setdefault(name,len(ids)) for name in palette],dtype=np.uint16)
                        k=max(start,Y0)-Y0
                        m=min(start+16,Y1)-Y0
                        layer=v[z:z+16,k:m,x:x+16]
                        if len(palette)==1:
                            layer[:]=lut[0]
                        else:
                            decoded=unpack(state['data'],max(4,(len(palette)-1).bit_length()),4096).reshape(16,16,16)
                            layer[:]=lut[decoded[max(0,Y0-start):min(16,Y1-start)]].transpose(1,0,2)
                    v[z:z+16,:,x:x+16]*=footprint[z:z+16,None,x:x+16]
                    blocks+=1
            print(f'row {rz} / {(Z1-1)//512}, {blocks} chunks',flush=True)
    v.flush()
    (cache/'blocks.json').write_text(json.dumps(list(ids)),encoding='utf8')

def configure():
    parser=argparse.ArgumentParser()
    parser.add_argument('archive',type=Path)
    parser.add_argument('--read-only',action='store_true',help='Stop after decoding Anvil')
    args=parser.parse_args()
    archive=args.archive.resolve()
    key=hashlib.sha256(str((archive,archive.stat().st_size,archive.stat().st_mtime_ns,POLY,Y0,Y1)).encode()).hexdigest()[:12]
    cache=Path(os.environ.get('VOXEL_CACHE',tempfile.gettempdir()))/('anvil-atlas-'+key)
    if not (cache/'blocks.json').exists():make_volume(archive,cache)
    print(cache,flush=True)
    return args,cache
if __name__=='__main__':
    args,cache=configure()
    if not args.read_only:
        from campus_mesh import build
        build(cache)
