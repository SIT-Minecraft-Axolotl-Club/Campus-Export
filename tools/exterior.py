"""Find outdoor air continuously across tile boundaries for the campus shell LODs."""
import numpy as np
from numba import njit
from scipy.ndimage import binary_dilation, binary_propagation, maximum_filter, minimum_filter


@njit
def coarse_solids(volume):
    depth, height, width = volume.shape
    solid = np.zeros((depth // 2, height // 2, width // 2), dtype=np.bool_)
    for z in range(depth):
        for y in range(height):
            for x in range(width):
                if volume[z, y, x]:
                    solid[z // 2, y // 2, x // 2] = True
    return solid


def exterior_air(volume):
    solid = coarse_solids(volume)
    # Seal narrow door and window openings. A continuous outdoor flood preserves open
    # courtyards while keeping rooms that cross mesh-tile boundaries enclosed.
    kernel = (5, 3, 5)
    expanded = maximum_filter(solid, size=kernel, mode="constant", cval=0)
    envelope = minimum_filter(expanded, size=kernel, mode="constant", cval=0)
    air = ~(solid | envelope)
    seeds = np.zeros_like(air)
    seeds[[0, -1], :, :] = True
    seeds[:, :, [0, -1]] = True
    seeds[:, -1, :] = True
    return binary_propagation(seeds & air, mask=air)


def tile_air(volume, outside, heights, z, x, tile_size):
    # Each LOD samples up to four blocks into a neighbour. Four extra cells
    # let the flood reach those samples even where a façade has shallow recesses.
    margin = 8
    depth, height, width = volume.shape
    zz = np.arange(z - margin, z + tile_size + margin)
    xx = np.arange(x - margin, x + tile_size + margin)
    yi = np.arange(height)
    zi = np.clip(zz, 0, depth - 1)
    xi = np.clip(xx, 0, width - 1)
    empty = volume[np.ix_(zi, yi, xi)] == 0
    seeds = outside[np.ix_(zi // 2, yi // 2, xi // 2)]
    # A skylight or a narrow space between roofs can be lost by the 2x2x2
    # reduction. Every air cell with direct sky access is exterior by construction.
    seeds |= yi[None, :, None] >= heights[np.ix_(zi, xi)][:, None, :]
    for mask in [empty, seeds]:
        mask[(zz < 0) | (zz >= depth)] = True
        mask[:, :, (xx < 0) | (xx >= width)] = True
    # Reopen small outdoor recesses only through connected air, so this step
    # cannot propagate through a thin solid wall to its interior face.
    return binary_dilation(seeds, iterations=4, mask=empty), margin
