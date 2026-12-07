"""A compact material palette for the campus' architectural and botanical blocks."""
import colorsys
import re

DYES={'light_gray':'a5aaac','light_blue':'77b4d0','white':'e3e4dd','black':'33383e',
      'gray':'62676b','brown':'745640','red':'b14c46','orange':'ce8450','yellow':'e4c45f',
      'green':'5e783e','lime':'90ab51','cyan':'4e9397','blue':'536e9d',
      'pink':'dfa9ad','magenta':'b66d9c','purple':'8b6d9d'}
CLAY={'white':'d0b6a6','light_gray':'a08f82','gray':'645751','green':'6e7953','red':'ae705a',
      'brown':'80604b','lime':'79844d','pink':'bd837b','light_blue':'899099','black':'493e3c',
      'cyan':'72807c','blue':'69677e','yellow':'bd995f','orange':'bc835a'}
WOODS={'dark_oak':'66503d','pale_oak':'d9cfc2','oak':'ae9468','birch':'d6c796',
       'spruce':'8e775a','jungle':'b69373','acacia':'af795a','mangrove':'8d6454',
       'warped':'558f89','crimson':'8a6573','bamboo':'c3ac6b','cherry':'d7b1aa','poplar':'c2a272'}
FIXED={'grass_block':'8fa957','short_grass':'829e52','tall_grass':'84a04e','dirt':'8f745a',
       'water':'609bb1','tall_seagrass':'6096a0','seagrass':'5996a0','bubble_column':'609bb1',
       'iron_block':'cbd1cd','packed_ice':'a5c8d9','sand':'daccaa','red_sandstone':'b78260',
       'bricks':'ab7161','brick_slab':'ac7666','brick_stairs':'ab7161','bone_block':'dad3bf',
       'clay':'a9b0bc','deepslate':'666873','mushroom_stem':'c8c3b7','terracotta':'b18572',
       'gold_block':'ead06d','dirt_path':'b39768','glowstone':'e5cb91','glass':'86b7c3',
       'gravel':'9e9a97','sea_lantern':'cfebe0','stones':'9d9e9d','stone':'a1a2a0',
       'end_rod':'eee6d5','calcite':'dbded9','moss_carpet':'7d9656','moss_block':'7b9457',
       'glow_lichen':'9cad99','snow':'f0f2ed','air':'b6ccd2','sandstone':'d4c6a0',
       'flowering_azalea_leaves':'799357','oak_leaves':'5f873f','birch_leaves':'84a653',
       'spruce_leaves':'547c54','mangrove_leaves':'587b4a','jungle_leaves':'6a8d45',
       'azalea_leaves':'789447','iron_bars':'949ea1','cherry_leaves':'d9a9b5',
       'black_stained_glass':'65757e','black_stained_glass_pane':'647983',
       'gray_stained_glass':'778a91','gray_stained_glass_pane':'778b93',
       'tinted_glass':'687783','red_poplar_leaves':'ae7654','orange_poplar_leaves':'b98b50',
       'yellow_poplar_leaves':'bdab59','cobweb':'c8d2cc','magma_block':'bb7950'}
def appearance(name):
    category=0
    color=FIXED.get(name)
    dye=next((k for k in DYES if name.startswith(k+'_')),None)
    wood=next((k for k in WOODS if k+'_' in name),None)
    if 'leaves' in name or name in ('grass_block','moss_carpet','moss_block','short_grass','tall_grass'):
        category=1
    elif 'brick' in name: category=2
    elif 'glass' in name:category=3
    elif name in ('water','bubble_column','seagrass','tall_seagrass'):category=4
    elif any(k in name for k in ('glowstone','sea_lantern','lantern','froglight','shroomlight','redstone_lamp','end_rod','torch','jack_o_lantern','beacon','lava','campfire','magma_block')):category=6
    elif wood:category=5
    if not color and dye:
        if 'glass' in name:
            color='94bfcb' if dye in ('white','light_gray','light_blue','cyan','blue') else DYES[dye]
        elif 'terracotta' in name:color=CLAY.get(dye,DYES[dye])
        else:color=DYES[dye]
    if not color:
        for key,value in [('leaves','668544'),('leaf','789351'),('moss','82965e'),('mangrove_roots','735d49'),
                          ('copper','ac8974'),('iron','adb7b9'),('quartz','e4dfd3'),('sandstone','d9cba6'),
                          ('deepslate','60636b'),('blackstone','51505a'),('diorite','c4c4c0'),('andesite','999e9d'),
                          ('granite','b39587'),('stone_brick','a1a29a'),('nether_brick','624b50'),('tuff','8b938a'),
                          ('mud_brick','927f6c'),('end_stone','d4d2a9'),('prismarine','779c90'),('stone','9c9e9a'),
                          ('dirt','917a5f'),('podzol','816948'),('glass','8db8c2'),('bamboo','a2ae5f'),
                          ('fern','73964b'),('grass','8da357'),('sapling','6a8c4c'),('vine','688c50'),
                          ('bush','759650'),('azalea','6e9050'),('dripleaf','6f935a'),('lily','839f67'),
                          ('snow','e7eae6'),('lantern','ead6a4'),('froglight','e7e3c6'),('flower','d3bb9f'),
                          ('coral','969398'),('scaffolding','c4ad79'),('mushroom','987d6d')]:
            if key in name:
                color=value;break
    if 'oxidized' in name:color='70a697'
    elif 'weathered' in name and 'copper' in name:color='8ca493'
    color=color or WOODS.get(wood,'a19989')
    rgb=bytes.fromhex(color)
    if name.endswith(('_log','_wood','_stem')) and not name.startswith('stripped'):
        rgb=bytes(int(c*.76) for c in rgb)
    return list(rgb)+[category]
