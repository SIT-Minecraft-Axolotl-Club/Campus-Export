"""Greedy surface meshing, terrain collision data and distant-view textures."""
import gzip
import json
import numpy as np
from numba import njit, types
from numba.typed import Dict
from PIL import Image
from scipy.ndimage import gaussian_filter
from convert_world import X0,X1,Y0,Y1,Z0,Z1,W,D,H,TILE,POLY,SCALE,MAP_X,MAP_Z,OUTPUT
from block_colors import appearance
from exterior import coarse_solids, exterior_air, tile_air
from daylight_maps import build_sunlight

@njit
def column_data(volume,heights,tops):
    for z in range(volume.shape[0]):
        for x in range(volume.shape[2]):
            for y in range(volume.shape[1]-1,-1,-1):
                block=volume[z,y,x]
                if block:
                    heights[z,x]=y+1
                    tops[z,x]=block
                    break

@njit
def greedy(planes,direction):
    quads=np.empty((max(1,np.count_nonzero(planes)),8),dtype=np.uint8)
    n=0
    for p in range(planes.shape[0]):
        plane=planes[p]
        for j in range(plane.shape[0]):
            i=0
            while i<plane.shape[1]:
                material=plane[j,i]
                if material==0:
                    i+=1
                    continue
                w=1
                while i+w<plane.shape[1] and plane[j,i+w]==material:
                    w+=1
                h=1
                while j+h<plane.shape[0]:
                    stop=False
                    for k in range(w):
                        if plane[j+h,i+k]!=material:
                            stop=True
                            break
                    if stop:break
                    h+=1
                plane[j:j+h,i:i+w]=0
                if direction//2==0:x,y,z=p,i,j
                elif direction//2==1:x,y,z=j,p,i
                else:x,y,z=i,j,p
                quads[n,0]=x
                quads[n,1]=y
                quads[n,2]=z
                quads[n,3]=direction
                quads[n,4]=w
                quads[n,5]=h
                quads[n,6]=material%256
                quads[n,7]=material//256
                n+=1
                i+=w
    return quads[:n].copy()

def mesh(v,z,x,step,ymax,outdoor=None):
    # Include one neighbouring sample to remove internal faces across tile seams.
    h=min(H,((ymax+step-1)//step)*step)
    zz=z+np.arange(-step,TILE+step,step)+step//2
    xx=x+np.arange(-step,TILE+step,step)+step//2
    yy=np.arange(-step,h+step,step)+step//2
    a=v[np.ix_(np.clip(zz,0,D-1),np.clip(yy,0,H-1),np.clip(xx,0,W-1))]
    a[(zz<0)|(zz>=D)]=0
    a[:,:,(xx<0)|(xx>=W)]=0
    a[:,yy>=H,:]=0
    core=a[1:-1,1:-1,1:-1]
    neighbors=[
        np.s_[1:-1,1:-1,:-2],np.s_[1:-1,1:-1,2:],
        np.s_[1:-1,:-2,1:-1],np.s_[1:-1,2:,1:-1],
        np.s_[:-2,1:-1,1:-1],np.s_[2:,1:-1,1:-1],
    ]
    if outdoor is not None:
        air,margin=outdoor
        outside=air[np.ix_(zz-z+margin,np.clip(yy,0,H-1),xx-x+margin)]
        outside[:,yy<0,:]=False
        outside[:,yy>=H,:]=True
    order=[(2,0,1),(1,2,0),(0,1,2)]
    result=[]
    for d,neighbor in enumerate(neighbors):
        exposed=a[neighbor]==0
        if outdoor is not None:
            exposed &= outside[neighbor]
        surface=np.where(exposed,core,0).astype(np.uint16)
        result.append(greedy(np.ascontiguousarray(surface.transpose(order[d//2])),d))
    return np.concatenate(result).tobytes()

@njit
def reduced_face_plane(quads, direction, step, tile, height):
    # Project the actual exterior rectangles onto each coarse face. A one-block
    # wall contributes its full visible area even between coarse sample centres.
    axis = direction // 2
    xz, y = tile // step, height // step
    shape = ((xz, xz, y), (y, xz, xz), (xz, y, xz))[axis]
    material = np.zeros(shape, np.uint16)
    winning_area = np.zeros(shape, np.int32)
    weights = Dict.empty(types.int64, types.int64)
    for q in quads:
        if q[3] != direction:
            continue
        x, h, z = int(q[0]), int(q[1]), int(q[2])
        p, i, j = ((x, h, z), (h, z, x), (z, x, h))[axis]
        layer = p // step
        i_end, j_end = i + int(q[4]), j + int(q[5])
        block = int(q[6]) + 256 * int(q[7])
        for row in range(j // step, (j_end - 1) // step + 1):
            rows = min(j_end, (row + 1) * step) - max(j, row * step)
            for col in range(i // step, (i_end - 1) // step + 1):
                cols = min(i_end, (col + 1) * step) - max(i, col * step)
                cell = (layer * shape[1] + row) * shape[2] + col
                key = cell * 65536 + block
                area = np.int64(rows * cols)
                if key in weights:
                    area += weights[key]
                weights[key] = area
                if area > winning_area[layer, row, col]:
                    winning_area[layer, row, col] = area
                    material[layer, row, col] = block
    return material


def occupancy_lods(volume):
    half = coarse_solids(volume)
    return {2: half, 4: coarse_solids(half)}


def shell_lod(raw, step, occupancy, z, x):
    quads = np.frombuffer(raw, np.uint8).reshape(-1, 8)
    side = TILE // step
    core = occupancy[z//step:z//step+side, :, x//step:x//step+side]
    faces = []
    for direction in range(6):
        plane = reduced_face_plane(quads, direction, step, TILE, H)
        axis = direction // 2
        # Adjoining occupied coarse cells hide their shared face. Leave the
        # outermost tile plane intact so the adjacent tile can use another LOD.
        solid = core.transpose(((2,0,1),(1,2,0),(0,1,2))[axis])
        if direction % 2:
            plane[:-1][solid[1:]] = 0
        else:
            plane[1:][solid[:-1]] = 0
        faces.append(greedy(plane, direction))
    return np.concatenate(faces).tobytes()


def rebuild_lods(output, volume):
    occupied = occupancy_lods(volume)
    config = json.loads((output / 'world.json').read_text(encoding='utf8'))
    counts = json.loads((output / 'detail-counts.json').read_text(encoding='utf8'))
    distant = bytearray()
    for i, tile in enumerate(config['tiles']):
        name = tile[4]
        shell = gzip.decompress((output / (name + '.shell.gz')).read_bytes())
        mid = shell_lod(shell, 2, occupied[2], tile[1]-Z0, tile[0]-X0)
        low = shell_lod(shell, 4, occupied[4], tile[1]-Z0, tile[0]-X0)
        zipped(output / (name + '.mid.gz'), mid)
        counts[name][2] = len(mid) // 8
        tile[2:4] = [len(distant), len(low)]
        distant.extend(low)
        if i % 50 == 0:
            print('Reduced tile', i, flush=True)
    zipped(output / 'distant.bin.gz', distant)
    (output / 'world.json').write_text(json.dumps(config, separators=(',', ':')), encoding='utf8')
    (output / 'detail-counts.json').write_text(json.dumps(counts, separators=(',', ':')), encoding='utf8')
    print('Distant faces:', len(distant)//8, flush=True)


def zipped(path,raw):
    path.write_bytes(gzip.compress(raw,compresslevel=6,mtime=0))

def build(cache):
    OUTPUT.mkdir(parents=True,exist_ok=True)
    v=np.load(cache/'volume.npy',mmap_mode='r')
    names=json.loads((cache/'blocks.json').read_text())
    colors=np.asarray([appearance(name) for name in names],np.uint8)
    heights=np.zeros((D,W),np.uint8)
    tops=np.zeros((D,W),np.uint16)
    column_data(v,heights,tops)
    np.save(cache/'tops.npy',tops)
    zipped(OUTPUT/'heights.bin.gz',heights.tobytes())
    # Nearest terrain colour at full block resolution preserves roads and field markings at every LOD.
    rgb=colors[tops,:3]
    Image.fromarray(rgb).save(OUTPUT/'surface.webp',lossless=True,method=4)
    # Precompute the sun's horizon at half resolution, projected from the northwest.
    hh=heights.reshape(D//2,2,W//2,2).max((1,3)).astype('float32')
    horizon=hh.copy()-1.5
    for s in range(1,56):
        dx=s
        dz=max(1,round(s*.60))
        horizon[dz:,dx:]=np.maximum(horizon[dz:,dx:],hh[:-dz,:-dx]-s*1.55)
    ao=np.clip(gaussian_filter(hh,3)-hh,0,10)*14
    lighting=np.stack((np.clip(horizon,0,255),ao,hh),axis=-1).astype('uint8')
    Image.fromarray(lighting).save(OUTPUT/'light.png',optimize=True)
    # A north-up map render also makes the Anvil-to-landmark registration easy to check.
    sh=np.clip((horizon-hh+.7)/3,0,1)*.26+ao/1100
    mini=rgb[::2,::2,:].astype('float32')*(1-sh[:,:,None])
    Image.fromarray(mini.clip(0,255).astype('uint8')).resize((960,round(960*D/W)),Image.Resampling.LANCZOS).save(OUTPUT/'overhead.webp',quality=88)
    outside=exterior_air(v)
    occupied=occupancy_lods(v)
    blocks=[]
    counts={}
    coarse=bytearray()
    near_total=0
    for z in range(0,D,TILE):
        for x in range(0,W,TILE):
            ymax=int(heights[z:z+TILE,x:x+TILE].max())
            if not ymax:continue
            outdoor=tile_air(v,outside,heights,z,x,TILE)
            fine=mesh(v,z,x,1,ymax)
            if not fine:continue
            shell=mesh(v,z,x,1,ymax,outdoor)
            mid=shell_lod(shell,2,occupied[2],z,x)
            lod=shell_lod(shell,4,occupied[4],z,x)
            stem=f'{x//TILE}_{z//TILE}'
            path=OUTPUT/(stem+'.bin.gz')
            zipped(path,fine)
            zipped(OUTPUT/(stem+'.shell.gz'),shell)
            zipped(OUTPUT/(stem+'.mid.gz'),mid)
            counts[stem]=[len(fine)//8,len(shell)//8,len(mid)//8]
            blocks.append([x+X0,z+Z0,len(coarse),len(lod),stem])
            coarse.extend(lod)
            near_total+=len(fine)
        print(f'Meshed {z//TILE+1}/{D//TILE}, {len(coarse)//8:,} distant faces; {near_total//8:,} local faces',flush=True)
    zipped(OUTPUT/'distant.bin.gz',coarse)
    config={'version':1,'tile':TILE,'minX':X0,'maxX':X1,'minZ':Z0,'maxZ':Z1,'minY':Y0,'maxY':Y1,
            'map':{'scale':SCALE,'cx':MAP_X,'cz':MAP_Z,'width':1400,'height':990},
            'polygon':POLY,'palette':colors.tolist(),'tiles':blocks}
    (OUTPUT/'world.json').write_text(json.dumps(config,separators=(',',':')),encoding='utf8')
    (OUTPUT/'detail-counts.json').write_text(json.dumps(counts,separators=(',',':')),encoding='utf8')
    build_sunlight(OUTPUT)
