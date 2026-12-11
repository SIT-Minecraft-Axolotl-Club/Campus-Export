"""Build the campus texture atlas from a Java client JAR and the converter's block list."""
import argparse
import os
import io
import json
from pathlib import Path
from functools import lru_cache
import zipfile

import numpy as np
from PIL import Image
from leaf_colors import LEAF_TINT

GRASS_TINT_TEXTURES = {
    "block/grass_block_top", "block/grass_block_side_overlay", "block/short_grass",
    "block/tall_grass_bottom", "block/tall_grass_top", "block/fern", "block/large_fern_bottom",
    "block/large_fern_top", "block/vine", "block/lily_pad", "block/sugar_cane",
    "block/bush", "block/leaf_litter", "block/pink_petals_stem", "block/wildflowers_stem",
}
WATER_TINT_TEXTURES = {"block/water_still", "block/water_flow"}
REDSTONE_TINT_TEXTURES = {"block/redstone_dust_dot", "block/redstone_dust_line0", "block/redstone_dust_line1"}

def build(archive, block_file, output):
    jar = zipfile.ZipFile(archive)
    paths = set(jar.namelist())
    materials = json.loads(block_file.read_text())
    world = output / "assets/world"
    dest = output / "assets/minecraft"
    dest.mkdir(exist_ok=True)
    cfg = json.loads((world / "world.json").read_text())
    def path(name): return name.removeprefix("minecraft:")
    def read(name): return json.loads(jar.read(name))
    @lru_cache(None)
    def model(name):
        filename = "assets/minecraft/models/" + path(name) + ".json"
        if filename not in paths: return {}, []
        data = read(filename)
        tex, elements = model(data["parent"]) if "parent" in data else ({}, [])
        own = {key: (value.get("sprite") or value.get("texture") or value.get("asset") or "")
               if isinstance(value, dict) else value
               for key, value in (data.get("textures") or {}).items()}
        return {**tex, **own}, data.get("elements", elements)
    def pick(obj):
        if isinstance(obj, dict):
            if "model" in obj: return obj["model"]
            for item in obj.values():
                result = pick(item)
                if result: return result
        if isinstance(obj, list):
            for item in obj:
                result = pick(item)
                if result: return result
    def image(key):
        f = "assets/minecraft/textures/" + path(key) + ".png"
        if f not in paths: return None
        src = Image.open(io.BytesIO(jar.read(f))).convert("RGBA")
        return src.crop((0,0,src.width,min(src.width,src.height))).resize((16,16),Image.Resampling.NEAREST)
    tiles, memo, index, matched = [], {}, [], 0
    for id, name in enumerate(materials):
        state = f"assets/minecraft/blockstates/{name}.json"
        tex, cubes = model((pick(read(state)) if state in paths else None) or "block/"+name)
        def resolve(key):
            if isinstance(key, dict):
                key = key.get("sprite") or key.get("texture") or ""
            for _ in range(14):
                if not isinstance(key, str) or not key.startswith("#"): return path(key)
                key = tex.get(key[1:], "")
            return ""
        faces = []
        native = False
        for face in ["north","up","down"]:
            opts=[]
            for cube in cubes:
                side=cube.get("faces",{}).get(face,{});opts.append(resolve(side.get("texture","")))
            opts += [resolve("#"+k) for k in [face,{"north":"side","up":"top","down":"bottom"}[face],"all","particle","texture"]]
            opts += ["block/"+name]
            if name in ("water","bubble_column","seagrass","tall_seagrass"):opts=["block/water_still"]+opts
            src=None
            for key in opts:
                if key and (src:=image(key)) is not None:
                    native=True;break
            if src is None:
                fallback="oak_leaves" if "leaves" in name else "oak_planks" if "wood" in name else "white_concrete"
                src=image("block/"+fallback)
            original=np.asarray(src).astype(float)/255
            tint=np.array([1.,1.,1.])
            base=np.array(cfg['palette'][id][:3])/255
            if name.endswith("_leaves"):
                tint=np.array(LEAF_TINT.get(name,(1.,1.,1.)))
            elif key in GRASS_TINT_TEXTURES:
                tint=np.array([.56,.78,.40])
            elif key in WATER_TINT_TEXTURES:
                tint=np.array([.33,.61,.90])
            elif key in REDSTONE_TINT_TEXTURES:
                tint=np.array([.70,.17,.12])
            rgb=original[:,:,:3]*tint
            if not native:rgb*=base/np.maximum(.05,rgb.mean((0,1)))
            alpha=original[:,:,3:]
            rgb=rgb*alpha+base*(1-alpha)
            rgb=(rgb.clip(0,1)*255).astype('uint8');signature=rgb.tobytes()
            if signature not in memo:
                memo[signature]=len(tiles);tiles.append(rgb)
            faces.append(memo[signature])
        if native:matched+=1
        index.append(faces)
    columns=32
    rows=1
    while rows*columns<len(tiles):rows*=2
    atlas=np.zeros((rows*32,columns*32,3),dtype=np.uint8)
    for i,t in enumerate(tiles):
        row,col=divmod(i,columns)
        atlas[row*32:(row+1)*32,col*32:(col+1)*32]=np.pad(t,((8,8),(8,8),(0,0)),mode="edge")
    Image.fromarray(atlas).save(world/"blocks.png",optimize=True)
    averages=[t.mean((0,1)).round().astype(int).tolist() for t in tiles]
    data={"columns":columns,"rows":rows,"faces":index,"average":averages,"native":matched}
    (world/"materials.json").write_text(json.dumps(data,separators=(',',':')))
    # Sync world.json palette RGBs, surface.webp, and overhead.webp to exact vanilla atlas averages
    # so coarse/mid/shell LODs match near-range block models without color seams.
    top_rgb=np.asarray([cfg['palette'][i][:3] for i in range(len(materials))],dtype=np.uint8)
    for i in range(1,len(materials)):
        avg=averages[index[i][1]]
        top_rgb[i]=avg
        cfg['palette'][i][:3]=avg
    (world/"world.json").write_text(json.dumps(cfg,separators=(',',':')),encoding="utf8")
    tops_path=block_file.parent/"tops.npy"
    if tops_path.is_file():
        tops=np.load(tops_path)
        rgb=top_rgb[tops]
        Image.fromarray(rgb).save(world/"surface.webp",lossless=True,method=4)
        light_path=world/"light.png"
        if light_path.is_file():
            light=np.asarray(Image.open(light_path).convert("RGB"),dtype=np.float32)
            horizon,ao,hh=light[:,:,0],light[:,:,1],light[:,:,2]
            sh=np.clip((horizon-hh+.7)/3,0,1)*.26+ao/1100
            mini=rgb[::2,::2,:].astype(np.float32)*(1-sh[:,:,None])
            h_img,w_img=rgb.shape[:2]
            Image.fromarray(mini.clip(0,255).astype(np.uint8)).resize(
                (960,max(1,round(960*h_img/w_img))),Image.Resampling.LANCZOS
            ).save(world/"overhead.webp",quality=88)
    texture_paths={"steve":"entity/player/wide/steve","elytra":"entity/equipment/wings/elytra","axolotl":"entity/axolotl/axolotl_lucy","firework":"item/firework_rocket","powder":"item/gunpowder"}
    for dst,src in texture_paths.items():
        entry="assets/minecraft/textures/"+src+".png"
        if entry in paths:
            (dest/(dst+".png")).write_bytes(jar.read(entry))
    # The same vanilla item shown in the pilot's hand is the lobby mode icon.
    if (dest/"firework.png").is_file():
        item=Image.open(dest/"firework.png").convert("RGBA")
        canvas=Image.new("RGBA",(20,20));canvas.paste(item,(2,2))
        canvas.resize((240,240),Image.Resampling.NEAREST).save(output/"assets/rocket.png")
    # Render the three visible faces of the original grass block into its isometric icon.
    if index:
        ids=index[materials.index("grass_block") if "grass_block" in materials else len(materials)-1];canvas=Image.new("RGBA",(128,128))
        from PIL import ImageDraw
        draw=ImageDraw.Draw(canvas)
        def project(x,y,z):return (round(64+(x-z)*3.05),round(61+(x+z)*1.43-y*2.9))
        for face,ix,shade in [('top',ids[1],1.03),('east',ids[0],.72),('south',ids[0],.87)]:
            for j in range(16):
                for i in range(16):
                    if face=='top':pts=[(i,16,j),(i+1,16,j),(i+1,16,j+1),(i,16,j+1)]
                    elif face=='east':pts=[(16,16-j,i),(16,15-j,i),(16,15-j,i+1),(16,16-j,i+1)]
                    else:pts=[(i,16-j,16),(i+1,16-j,16),(i+1,15-j,16),(i,15-j,16)]
                    draw.polygon([project(*v) for v in pts],fill=tuple((tiles[ix][j,i]*shade).clip(0,255).astype(int))+(255,))
        canvas.resize((256,256),Image.Resampling.NEAREST).save(output/"assets/grass-block.png")
    print(f"{matched}/{len(materials)} block IDs resolved from the client; {len(tiles)} atlas tiles.")

if __name__ == "__main__":
    args=argparse.ArgumentParser()
    args.add_argument("client", type=Path)
    args.add_argument("blocks", type=Path)
    opt=args.parse_args()
    build(opt.client,opt.blocks,Path(os.environ.get("VOXEL_DIST") or Path(__file__).resolve().parents[1]/"dist"))

