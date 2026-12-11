"""Static poses of campus blocks which Java draws with block-entity renderers."""

FACING = {'north': 0, 'east': 90, 'south': 180, 'west': 270}
SIDES = ('west', 'east', 'down', 'up', 'north', 'south')


def piece(lo, hi, texture, face_textures=None):
    faces = {}
    for i, side in enumerate(SIDES):
        f = {'texture': (face_textures or {}).get(side, texture), 'uv': [0, 0, 16, 16]}
        if (lo[i // 2] == 0 if i % 2 == 0 else hi[i // 2] == 16):
            f['cullface'] = side
        faces[side] = f
    return {'from': lo, 'to': hi, 'faces': faces}


def crop(texture, x, y, w, h):
    return f'entity/{texture}@{x},{y},{w},{h}'


def entity_model(name, props):
    """Return elements and clockwise blockstate rotation, or None for standard JSON."""
    facing = FACING.get(props.get('facing'), 0)
    if name.endswith('_bed'):
        sheet = 'bed/' + name[:-4]
        head = props.get('part') == 'head'
        y = 6 if head else 28
        top = crop(sheet, 6, y, 16, 16)
        side = crop(sheet, 0, y, 6, 16)
        board = crop(sheet, 22, y, 16, 16)
        mattress = piece([0, 3, 0], [16, 9, 16], side, {'up': top, 'down': board})
        z = 0 if head else 13
        feet = [piece([x, 0, z], [x+3, 3, z+3], 'block/oak_planks') for x in [0, 13]]
        return [mattress, *feet], facing
    if name in ('chest', 'trapped_chest', 'ender_chest') or name.endswith('_copper_chest') or name == 'copper_chest':
        part = props.get('type', 'single')
        if name == 'ender_chest':
            sheet = 'chest/ender'
        elif name == 'trapped_chest':
            sheet = 'chest/trapped'
        elif 'copper_chest' in name:
            bare = name.removeprefix('waxed_')
            if bare.startswith('exposed_'):
                sheet = 'chest/copper_exposed'
            elif bare.startswith('weathered_'):
                sheet = 'chest/copper_weathered'
            elif bare.startswith('oxidized_'):
                sheet = 'chest/copper_oxidized'
            else:
                sheet = 'chest/copper'
        else:
            sheet = 'chest/normal'
        if part != 'single' and name != 'ender_chest':
            sheet += '_' + part
        # A north-facing left half joins its neighbour along its east edge.
        left = 0 if part == 'right' else 1
        right = 16 if part == 'left' else 15
        width = right - left
        base = piece([left, 0, 1], [right, 10, 15], crop(sheet, 0, 33, 14, 10),
                     {'north': crop(sheet, 14, 33, width, 10), 'down': crop(sheet, 14, 19, width, 14)})
        lid = piece([left, 10, 1], [right, 14, 15], crop(sheet, 0, 14, 14, 4),
                    {'up': crop(sheet, 14, 0, width, 14), 'north': crop(sheet, 14, 14, width, 4)})
        x1, x2 = (15, 16) if part == 'left' else (0, 1) if part == 'right' else (7, 9)
        latch = piece([x1, 7, 0], [x2, 11, 1], crop(sheet, 1, 1, 2, 4))
        return [base, lid, latch], facing
    if name.endswith('_sign'):
        wood = name.split('_wall')[0] if '_wall' in name else name.removesuffix('_sign').removesuffix('_hanging')
        standing = '_wall' not in name
        facing = 180 + int(props.get('rotation', '0')) * 22.5 if standing else facing
        hanging = 'hanging' in name
        sheet = 'signs/' + ('hanging/' if hanging else '') + wood
        board = crop(sheet, 2, 2, 24, 12) if not hanging else 'block/' + wood + '_planks'
        if hanging:
            pieces = [piece([1, 0, 7], [15, 9, 9], board)]
            for x in [1, 13]:
                pieces.append(piece([x, 9, 7.5], [x+1, 16, 8.5], 'block/iron_block'))
        elif standing:
            pieces = [piece([0, 9, 7.33], [16, 17, 8.67], board),
                      piece([7, 0, 7], [9, 9, 9], 'block/' + wood + '_planks')]
        else:
            pieces = [piece([0, 4.5, 14.67], [16, 12.5, 16], board)]
        return pieces, facing
    if name.endswith('_banner'):
        color = name.removesuffix('_banner').removesuffix('_wall')
        wall = '_wall' in name
        rotation = facing if wall else 180 + int(props.get('rotation', '0')) * 22.5
        z = 13 if wall else 7
        pieces = [piece([1.33, -12 if wall else 1, z], [14.67, 15 if wall else 28, z+1], 'block/' + color + '_wool'),
                  piece([1.33, 15 if wall else 28, z], [14.67, 17 if wall else 30, z+2], 'block/oak_planks')]
        if not wall:
            pieces.append(piece([7, 0, 8], [9, 28, 10], 'block/oak_planks'))
        return pieces, rotation
    head_sheets = {
        'player_head': 'player/wide/steve', 'player_wall_head': 'player/wide/steve',
        'skeleton_skull': 'skeleton/skeleton', 'skeleton_wall_skull': 'skeleton/skeleton',
        'wither_skeleton_skull': 'skeleton/wither_skeleton', 'wither_skeleton_wall_skull': 'skeleton/wither_skeleton',
        'zombie_head': 'zombie/zombie', 'zombie_wall_head': 'zombie/zombie',
        'creeper_head': 'creeper/creeper', 'creeper_wall_head': 'creeper/creeper',
    }
    if name in head_sheets:
        sheet = head_sheets[name]
        head = {s: crop(sheet, x, y, 8, 8) for s, (x, y) in zip(SIDES, [(0,8),(16,8),(16,0),(8,0),(8,8),(24,8)])}
        if '_wall' in name:
            return [piece([4, 4, 8], [12, 12, 16], head['up'], head)], facing
        return [piece([4, 0, 4], [12, 8, 12], head['up'], head)], int(props.get('rotation', '0')) * 22.5
    if name == 'shulker_box' or name.endswith('_shulker_box'):
        sheet = 'shulker/shulker' if name == 'shulker_box' else 'shulker/shulker_' + name.removesuffix('_shulker_box')
        side = crop(sheet, 16, 16, 16, 12)
        return [piece([0, 0, 0], [16, 16, 16], side,
                      {'up': crop(sheet, 16, 0, 16, 16), 'down': crop(sheet, 16, 28, 16, 16)})], facing
    if name in ('conduit', 'decorated_pot'):
        if name == 'conduit':
            return [piece([5, 5, 5], [11, 11, 11], crop('conduit/base', 6, 6, 6, 6))], 0
        return [piece([1, 0, 1], [15, 12, 15], crop('decorated_pot/decorated_pot_side', 1, 0, 14, 16)),
                piece([5, 12, 5], [11, 14, 11], 'block/terracotta'),
                piece([4, 14, 4], [12, 16, 12], 'block/terracotta')], facing
    return None
