"""Bake Vanilla JSON blockstate variants, multipart models and native face UVs."""
import gzip, io, json, math, zipfile
from functools import lru_cache
from pathlib import Path
import numpy as np
from PIL import Image
from entity_models import entity_model
from leaf_colors import LEAF_TINT

DIRECTIONS=['west','east','down','up','north','south']
VECTORS=np.asarray([[-1,0,0],[1,0,0],[0,-1,0],[0,1,0],[0,0,-1],[0,0,1]])
CORNERS=[
 [(0,1,0),(0,0,0),(0,0,1),(0,1,1)],[(1,1,1),(1,0,1),(1,0,0),(1,1,0)],
 [(0,0,1),(0,0,0),(1,0,0),(1,0,1)],[(0,1,0),(0,1,1),(1,1,1),(1,1,0)],
 [(1,1,0),(1,0,0),(0,0,0),(0,1,0)],[(0,1,1),(0,0,1),(1,0,1),(1,1,1)]]
def rotation(axis,angle):
    r=math.radians(angle);c,s=math.cos(r),math.sin(r)
    if axis=='x':return np.asarray([[1,0,0],[0,c,-s],[0,s,c]])
    if axis=='y':return np.asarray([[c,0,s],[0,1,0],[-s,0,c]])
    return np.asarray([[c,-s,0],[s,c,0],[0,0,1]])
def matches(cond,props):
    for k,v in cond.items():
        if k=='OR':
            if not any(matches(item,props) for item in v):return False
        elif k=='AND':
            if not all(matches(item,props) for item in v):return False
        else:
            negate=v.startswith('!');member=props.get(k,'false') in v.lstrip('!').split('|')
            if member==negate:return False
    return True
def projected_uv(face,lo,hi):
    x,y,z=lo;X,Y,Z=hi
    return [[z,16-Y,Z,16-y],[16-Z,16-Y,16-z,16-y],[x,16-Z,X,16-z],[x,z,X,Z],[16-X,16-Y,16-x,16-y],[x,16-Y,X,16-y]][face]
def cube(elements=None):
    if elements is None:elements=[([0,0,0],[16,16,16])]
    result=[]
    for a,b in elements:
        faces={}
        for i,d in enumerate(DIRECTIONS):
            f={'texture':'#all'}
            if (a[i//2]==0 if i%2==0 else b[i//2]==16):f['cullface']=d
            faces[d]=f
        result.append({'from':a,'to':b,'faces':faces})
    return result
def compact(data):return json.dumps(data,separators=(',',':'))

def water_patches(boxes,height):
    """Cut the water boundary along the occupied portions of slabs, steps and bars."""
    for side,corner in enumerate(CORNERS):
        axis=side//2
        plane=(height if axis==1 else 1) if side%2 else 0
        along=[i for i in range(3) if i!=axis]
        limits=[height if i==1 else 1 for i in along]
        # Test just inside the water volume at the shared boundary.
        sample=plane+(1 if side%2==0 else -1)*1e-6
        blockers=[b for b in boxes if b[axis]<=sample<=b[axis+3]]
        cuts=[sorted({0,lim,*[v for b in blockers for v in (b[i],b[i+3]) if 0<v<lim]})
              for i,lim in zip(along,limits)]
        for u,U in zip(cuts[0],cuts[0][1:]):
            for v,V in zip(cuts[1],cuts[1][1:]):
                if any(b[along[0]]<(u+U)/2<b[along[0]+3] and b[along[1]]<(v+V)/2<b[along[1]+3] for b in blockers):continue
                lo=np.zeros(3);hi=np.zeros(3);lo[axis]=hi[axis]=plane
                lo[along]=[u,v];hi[along]=[U,V]
                p=lo+(hi-lo)*np.asarray(corner)
                uv=projected_uv(side,lo*16,hi*16)
                a,b,c,d=uv
                yield side,p,np.array([(a,b),(a,d),(c,d),(c,b)])

def bake(client,out,info,blocks,collision):
    states=info['states'];world=out.parent
    archive=zipfile.ZipFile(client);files=set(archive.namelist())
    state_ids={(s,tuple(map(tuple,p))):i for i,(s,p) in enumerate(states)}
    def read(key):
        return json.loads(archive.read('assets/minecraft/'+key+'.json'))
    def exists(key):
        return 'assets/minecraft/'+key+'.json' in files
    def local(name):return name.removeprefix('minecraft:')
    @lru_cache(None)
    def model(name):
        key='models/'+local(name)
        if not exists(key):return {},[]
        data=read(key)
        tex,els=model(data['parent']) if 'parent' in data else ({},[])
        # 1.21.4+/26.x models can reference a sprite as an object, e.g.
        # {"sprite": "block/redstone_dust_dot", "force_translucent": true}
        own={key:(value.get('sprite') or value.get('texture') or value.get('asset') or '')
             if isinstance(value,dict) else value
             for key,value in (data.get('textures') or {}).items()}
        return {**tex,**own},data.get('elements',els)
    @lru_cache(None)
    def blockstate(name):
        key='blockstates/'+name
        return read(key) if exists(key) else {}
    face_library=[];face_ids={};model_library=[];model_ids={};textures=[];image_ids={}
    model_defs=[];families={};shapes={};door_defs={};fallback=set()
    @lru_cache(None)
    def tile(tex,tint):
        tex,sep,region=tex.partition('@')
        path='assets/minecraft/textures/'+local(tex)+'.png'
        if path not in files:path='assets/minecraft/textures/block/stone.png'
        img=Image.open(io.BytesIO(archive.read(path))).convert('RGBA')
        if sep:
            x,y,w,h=map(int,region.split(','))
            img=img.crop((x,y,x+w,y+h))
        else:
            img=img.crop((0,0,img.width,min(img.width,img.height)))
        img=img.resize((16,16),Image.Resampling.NEAREST)
        raw=np.array(img)
        if tint:
            rgb=tint if isinstance(tint,tuple) else {1:[.56,.78,.40],2:[.33,.61,.90],3:[.7,.17,.12]}[tint]
            raw[:,:,:3]=(raw[:,:,:3]*np.asarray(rgb)[None,None,:]).clip(0,255).astype('uint8')
        key=raw.tobytes()
        if key not in image_ids:image_ids[key]=len(textures);textures.append(raw)
        return image_ids[key]
    def generate_model(name,entry):
        m=entry.get('model','block/'+name)
        tex,els=model(m)
        if not els:
            if name=='air':return []
            built=entity_model(name,entry.get('pose',{}))
            if built:
                els,y_rotation=built
                entry={**entry,'y':y_rotation}
            elif name in ('water','bubble_column','lava'):
                tex={'all':'block/'+('lava_still' if name=='lava' else 'water_still')};els=cube()
            elif name.endswith('_slab'):
                tex={'all':'block/'+(name.removesuffix('_slab') if 'wool' in name else 'bricks')}
                els=cube([([0,0,0],[16,8,16])])
            else:
                # Built-in entity renderers are not described by client block models.
                fallback.add(name)
                path=next((v for v in [tex.get('particle',''), 'block/'+name,'block/oak_planks'] if 'assets/minecraft/textures/'+local(v)+'.png' in files),'block/stone')
                tex={'all':path};els=cube()
        transform=rotation('y',-entry.get('y',0)) @ rotation('x',-entry.get('x',0))
        result=[]
        for e in els:
            lo=np.array(e['from']);hi=np.array(e['to'])
            rot=e.get('rotation'); mat=None
            if rot:
                origin=np.array(rot['origin'])
                if 'axis' in rot:
                    axis=rot['axis'];angle=rot['angle']
                    mat=rotation(axis,angle)
                    if rot.get('rescale'):
                        scale=np.ones(3)/math.cos(math.radians(angle));scale['xyz'.index(axis)]=1
                        mat=np.diag(scale) @ mat
                else:
                    # Minecraft 1.21.11+/26.x Euler rotation: {"x": deg, "y": deg, "z": deg, "origin": [...]}
                    mat=np.eye(3)
                    for ax in ('x','y','z'):
                        if rot.get(ax):
                            mat=rotation(ax,rot[ax]) @ mat
            for direction,f in e.get('faces',{}).items():
                face=DIRECTIONS.index(direction);p=lo+np.array(CORNERS[face])*(hi-lo)
                if mat is not None:p=(p-origin)@mat.T+origin
                p=(p-8)@transform.T+8
                texname=f['texture']
                if isinstance(texname,dict):
                    texname=texname.get('sprite') or texname.get('texture') or 'block/stone'
                for _ in range(20):
                    if not texname.startswith('#'):break
                    texname=tex.get(texname[1:],'block/stone')
                liquid=name in ('water','bubble_column','water_cauldron')
                tint=(2 if liquid else 3 if name=='redstone_wire' else 1) if 'tintindex' in f or name in ('water','bubble_column') else 0
                if name in ('lava_cauldron','powder_snow_cauldron','stonecutter'):tint=0
                if name.endswith('_leaves'):tint=LEAF_TINT.get(name,0)
                ix=tile(texname,tint)
                cull=-1
                if 'cullface' in f:
                    n=transform@VECTORS[DIRECTIONS.index(f['cullface'])];cull=int(np.argmax(VECTORS@n))
                u,v,U,V=f.get('uv',projected_uv(face,lo,hi));uv=np.asarray([(u,v),(u,V),(U,V),(U,v)],dtype=float)
                turn=f.get('rotation',0)//90
                if entry.get('uvlock'):
                    dst=int(np.argmax(VECTORS@(transform@VECTORS[face])))
                    a=np.array(CORNERS[face],float)-.5;a=a@transform.T+.5
                    shift=np.argmin(np.linalg.norm(a[0]-np.array(CORNERS[dst]),axis=1))
                    turn+=int(shift)
                uv=np.roll(uv,-turn,axis=0)
                data=[cull,ix,*np.round(p.flatten()/16*256).astype(int).tolist(),*np.round(uv.flatten()*16).astype(int).tolist()]
                key=tuple(data)
                if key not in face_ids:face_ids[key]=len(face_library);face_library.append(data)
                result.append(face_ids[key])
        return result
    @lru_cache(None)
    def baked(name,serialized):
        return generate_model(name,json.loads(serialized))
    fluids=[];fluid_ids={}
    @lru_cache(None)
    def fluid_faces(boxes,level):
        result=[]
        for side,p,uv in water_patches(boxes,level/9):
            texture='block/water_still' if side in (2,3) else 'block/water_flow'
            face=(side,tile(texture,2),*np.round(p.flatten()*256).astype(int).tolist(),*np.round(uv.flatten()*16).astype(int).tolist())
            if face not in face_ids:face_ids[face]=len(face_library);face_library.append(list(face))
            result.append(face_ids[face])
        return result
    for id,(name,values) in enumerate(states):
        props=dict(values);d=blockstate(name)
        choices=[]
        if 'variants' in d:
            for cond,opt in d['variants'].items():
                keys=dict(p.split('=',1) for p in cond.split(',') if p)
                if all(props.get(k)==v for k,v in keys.items()):
                    choices.append(opt);break
        if 'multipart' in d:
            choices.extend(p['apply'] for p in d['multipart'] if matches(p.get('when',{}),props))
        if not choices and 'multipart' not in d:choices=[{'model':'block/'+name}]
        faces=[]
        for opt in choices:
            entry=opt[0] if isinstance(opt,list) else opt
            if not model(entry.get('model','block/'+name))[1]:
                entry={**entry,'pose':props}
            faces+=baked(name,compact(entry))
        signature=tuple(faces)
        if signature not in model_ids:model_ids[signature]=len(model_library);model_library.append(faces)
        b=blocks.get(name,{});idx=0
        for s in b.get('states',[]):
            vals=s.get('values',['true','false']);v=props.get(s['name'])
            idx=idx*len(vals)+(vals.index(v) if v in vals else 0)
        shape=collision['blocks'].get(name,0 if any(k in name for k in ['flower','grass','vine']) else 1)
        if name not in blocks and name.endswith('_slab'):
            kind=props.get('type','bottom')
            box=[0,.5 if kind=='top' else 0,0,1,.5 if kind=='bottom' else 1,1]
            shape=next(int(k) for k,boxes in collision['shapes'].items() if boxes==[box])
        if name=='red_shrub':shape=0
        if isinstance(shape,list):shape=shape[idx]
        shapes[shape]=collision['shapes'][str(shape)]
        if name not in families:families[name]=len(families)
        blended='glass' in name or name in ('water','bubble_column','ice','packed_ice') and name!='packed_ice'
        opaque=not b.get('transparent',False) and shape==1
        if 'leaves' in name:opaque=False
        fluid=-1
        pure_water=name in ('water','bubble_column')
        if pure_water or name in ('seagrass','tall_seagrass','kelp','kelp_plant') or props.get('waterlogged')=='true':
            level=int(props.get('level',0))
            depth=8-level if 0<=level<8 else 8
            clip=tuple(map(tuple,shapes[shape])) if not pure_water and ('slab' in name or 'stairs' in name or 'pane' in name or name=='iron_bars') else ()
            key=(depth,clip)
            if key not in fluid_ids:
                fluid_ids[key]=len(fluids);fluids.append([depth,fluid_faces(clip,depth),fluid_faces(clip,9)])
            fluid=fluid_ids[key]
        model_defs.append([model_ids[()] if pure_water else model_ids[signature],shape,int(opaque),families[name],int(blended),b.get('emitLight',0),fluid])
        if name.endswith('_door'):
            old=props.get('open','false');props['open']='false' if old=='true' else 'true'
            alt=state_ids.get((name,tuple(sorted(props.items()))))
            door_defs[id]=[int(props.get('half')=='upper'),props.get('facing','north'),props.get('hinge','left'),int(old=='true'),alt]
    cols=32;rows=1
    while rows*cols<len(textures):rows*=2
    atlas=np.zeros((rows*18,cols*18,4),np.uint8)
    for i,texture in enumerate(textures):
        z,x=divmod(i,cols);atlas[z*18:z*18+18,x*18:x*18+18]=np.pad(texture,((1,1),(1,1),(0,0)),mode='edge')
    Image.fromarray(atlas).save(out/'atlas.png',optimize=True)
    result={k:info[k] for k in ('bundles','minY','maxY','size')}
    result.update({'states':model_defs,'shapes':shapes,'models':model_library,'quads':face_library,'doors':door_defs,'atlas':[cols,rows],'fluids':fluids})
    (out/'catalog.gz').write_bytes(gzip.compress(compact(result).encode(),6,mtime=0))
    print('Baked',len(states),'states',len(face_library),'unique faces',len(textures),'textures; generic/entity models:',', '.join(sorted(fallback)),flush=True)
