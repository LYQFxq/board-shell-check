"""Draw dense, sub-pixel board holes without changing the assembly geometry."""
from itertools import groupby
import math

from .ui_theme import BLUE, WASH


def overview_scale(count, zoom):
    """A common scale for nearby wheel steps. At detail scale use native ellipses."""
    if count < 96 or zoom > 4:
        return None
    # Rebuild the outline when zoom changes by about 26%, even on a long drag.
    return 1.6 ** round(math.log(zoom, 1.6))


_UNIT = tuple((math.cos(i*math.pi/8), math.sin(i*math.pi/8)) for i in range(16))


def _oval(c, x, y, rx, ry):
    c.create_oval(x-rx, y-ry, x+rx, y+ry, fill=WASH, outline=BLUE, tags="bore")


def _emit(c, group, pixel):
    if len(group) == 1 and group[0][3] >= pixel:
        _oval(c, *group[0])
        return
    # A compound fill in Tk. Retrace the path between the closed rings exactly
    # in reverse order. The links then have no filled area. Never stroke them.
    for inset, tint in ((.5*pixel, BLUE), (-.5*pixel, WASH)):
        path, starts = [], []
        for x, y, rx, ry in group:
            if inset < 0 and ry < pixel:
                continue
            a, b = rx+inset, ry+inset
            if inset > 0:
                a, b = max(.8*pixel, a), max(.8*pixel, b)
            ring = [(x+u*a, y+v*b) for u,v in _UNIT]
            starts.append(ring[0])
            path.extend(ring)
            path.append(ring[0])
        if path:
            path.extend(reversed(starts))
            c.create_polygon(path, fill=tint, outline="", tags="bore")


def _groups(holes, pixel, limit):
    # A single compound fill uses even/odd parity. Intersecting loops cancel.
    # Allow at most .8 pixel of stroke per side, plus room for rounding.
    groups = []
    for hole in holes:
        x, y, rx, ry = hole
        for group in groups:
            if all(abs(x-u) > rx+r+2*pixel or abs(y-v) > ry+s+2*pixel
                   for u,v,r,s in group):
                break
        else:
            if len(groups) >= limit:
                yield from groups
                groups = []
            group = []
            groups.append(group)
        group.append(hole)
        if len(group) == 32:
            yield from groups
            groups = []
    yield from groups


def draw_bores(c, holes, pixel):
    """Keep the paint order of the board, the holes, the markers and the posts."""
    def style(hole):
        x, y, rx, ry = hole
        if pixel is None or rx > 6*pixel or ry == 0 or max(abs(x), abs(y)) > 16000*pixel:
            return "native"
        return "dot" if ry < pixel else "ring"

    for kind, run in groupby(holes, style):
        if kind == "native":
            for hole in run:
                _oval(c, *hole)
        else:
            # Only solid dots of the same colour can be reordered. Preserve
            # the original paint order for rings with a contrasting centre.
            for group in _groups(run, pixel, 8 if kind == "dot" else 1):
                _emit(c, group, pixel)
