"""Export original block states as independently readable column runs (64 x 64 bundles).

Usage: python state_export.py world.zip java-client.jar
Collision metadata: PrismarineJS/minecraft-data, pc/1.21.11, MIT.
"""
import argparse, gzip, json, os, struct, tempfile, zipfile, urllib.request
from functools import lru_cache
from pathlib import Path
from io import BytesIO
import numpy as np
from anvil import read_chunk,unpack
from convert_world import X0,X1,Z0,Z1,W,D,mask,OUTPUT,block_name
from state_models import bake
LOW=-64
HIGH=320
BUNDLE=64
OUT=OUTPUT/'detail'
META_VERSION=os.environ.get('VOXEL_META_VERSION') or '1.21.11'
def load_meta(name):
    path=Path(tempfile.gettempdir())/('sit-'+name+'.json')
    if not path.exists():
        urllib.request.urlretrieve(f'https://raw.githubusercontent.com/PrismarineJS/minecraft-data/master/data/pc/{META_VERSION}/{name}.json',path)
    return json.loads(path.read_text(encoding='utf8'))
def variants(block):
    return [(s['name'],s.get('values',['true','false'])) for s in block['states']]
def main(archive,client):
    OUT.mkdir(exist_ok=True,parents=True)
    states=[('air',())]
    ids={states[0]:0}
    meta={b['name']:b for b in load_meta('blocks')}
    defaults={}
    for name,b in meta.items():
        off=b['defaultState']-b['minStateId']; props={}
        for key,values in reversed(variants(b)):
            props[key]=values[off%len(values)];off//=len(values)
        defaults[name]=props
    @lru_cache(None)
    def register(name,props):
        values={**defaults.get(name,{}),**dict(props)}
        state=(name,tuple(sorted(values.items())))
        if state not in ids:
            ids[state]=len(states);states.append(state)
        return ids[state]
    footprint=mask();bundles=[]
    with zipfile.ZipFile(archive) as world:
        paths={p.split('/')[-1]:p for p in world.namelist() if '/region/' in '/'+p and not any(v in p for v in ('DIM-1/','DIM1/','the_nether/','the_end/')) and ('dimensions' not in p.split('/') or 'overworld' in p)}
        for rz in range(Z0//512,(Z1-1)//512+1):
            for rx in range(X0//512,(X1-1)//512+1):
                filename=paths.get(f'r.{rx}.{rz}.mca')
                if not filename:continue
                region=world.read(filename)
                for tz in range(max(Z0,rz*512),min(Z1,rz*512+512),BUNDLE):
                    for tx in range(max(X0,rx*512),min(X1,rx*512+512),BUNDLE):
                        x0,z0=tx-X0,tz-Z0
                        clip=footprint[z0:z0+BUNDLE,x0:x0+BUNDLE]
                        if not clip.any():continue
                        vol=np.zeros((BUNDLE,BUNDLE,HIGH-LOW),np.uint16)
                        for z in range(0,BUNDLE,16):
                            for x in range(0,BUNDLE,16):
                                if not clip[z:z+16,x:x+16].any():continue
                                slot=((tz+z)%512//16)*32+(tx+x)%512//16
                                chunk=read_chunk(region,slot)
                                if not chunk:continue
                                for sec in chunk.get('sections',[]):
                                    j=sec['Y']*16-LOW; data=sec.get('block_states',{})
                                    if j<0 or j>=HIGH-LOW or not data:continue
                                    lut=[]
                                    for p in data.get('palette',[]):
                                        name=block_name(p)
                                        if name in ('air','void_air','cave_air','structure_void','light','barrier'):lut.append(0);continue
                                        props=p.get('properties',p.get('Properties',{})) if isinstance(p,dict) else {}
                                        lut.append(register(name,tuple(sorted(props.items()))))
                                    if not lut or lut==[0]:continue
                                    sub=vol[z:z+16,x:x+16,j:j+16]
                                    if len(lut)==1:sub[:]=lut[0]
                                    else:
                                        idx=unpack(data['data'],max(4,(len(lut)-1).bit_length()),4096).reshape(16,16,16)
                                        sub[:]=np.array(lut,np.uint16)[idx].transpose(1,2,0)
                        vol*=clip[:,:,None]
                        a=vol.reshape(-1,HIGH-LOW)
                        diff=np.ones_like(a,dtype=bool);diff[:,1:]=a[:,1:]!=a[:,:-1]
                        starts=diff.sum(axis=1).cumsum(dtype=np.uint32)
                        col,y=np.where(diff)
                        runs=np.stack([y,a[col,y]],axis=-1).astype('<u2')
                        bundle=f'{x0//BUNDLE}_{z0//BUNDLE}'
                        raw=b'\0\0\0\0'+starts.astype('<u4').tobytes()+runs.tobytes()
                        (OUT/(bundle+'.gz')).write_bytes(gzip.compress(raw,6,mtime=0))
                        bundles.append(bundle)
            print('row',rz,'states',len(states),'bundles',len(bundles),flush=True)
    # Emit alternate states for every interactive door, even if only one pose was saved.
    for name,p in list(states):
        if not name.endswith('_door'):continue
        props=dict(p);props['open']='false' if props.get('open')=='true' else 'true';register(name,tuple(sorted(props.items())))
    cache=OUT.parent.parent.parent.parent/'states-cache.json'
    info={'states':states,'bundles':bundles,'minY':LOW,'maxY':HIGH,'size':BUNDLE}
    cache.write_text(json.dumps(info))
    bake(client,OUT,info,meta,load_meta('blockCollisionShapes'))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('archive',type=Path);p.add_argument('client',type=Path)
    p.add_argument('--models-only',action='store_true')
    args=p.parse_args()
    if args.models_only:
        info=json.loads((OUT.parent.parent.parent.parent/'states-cache.json').read_text())
        bake(args.client,OUT,info,{b['name']:b for b in load_meta('blocks')},load_meta('blockCollisionShapes'))
    else:main(args.archive,args.client)
