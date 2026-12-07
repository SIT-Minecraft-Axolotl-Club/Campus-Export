# Vanilla stores biome-tinted foliage as grayscale textures. Other leaves carry their own color.
BIOME_LEAVES = {'oak_leaves', 'dark_oak_leaves', 'jungle_leaves', 'acacia_leaves', 'mangrove_leaves'}
LEAF_TINT = {name: (.56, .78, .40) for name in BIOME_LEAVES}
LEAF_TINT.update(birch_leaves=(.502, .655, .333), spruce_leaves=(.380, .600, .380))
