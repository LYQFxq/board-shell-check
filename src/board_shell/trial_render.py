"""Software shaded true mesh view, shared by desktop and the offline report."""
from __future__ import annotations

import math
import struct
import zlib

from .ui_mesh import PreviewCancelled, shade_mesh
from .orbit import frame
from .stl import _cross3

BACKGROUND = (246, 249, 252)


def _palette(tone):
    if not tone:
        return BACKGROUND
    t = tone/255
    return (round(9+44*t), round(62+126*t), round(85+104*t))


_CHANNELS = tuple(bytes(ch) for ch in zip(*[_palette(i) for i in range(256)]))


def raster(triangles, width, height, azimuth=24., elevation=41., padding=16, *, orbit_zoom=None, cancelled=None, offset=(0.,0.)):
    """Orthographic view from the front-right. Z-buffer uses every triangle."""
    a, e = math.radians(azimuth), math.radians(elevation)
    co, si, ce, se = math.cos(a), math.sin(a), math.cos(e), math.sin(e)
    def project(p):
        x, y, z = p
        d = x*si-y*co
        return x*co+y*si, d*se-z*ce, d*ce+z*se
    coords = {}
    for index, triangle in enumerate(triangles):
        if cancelled is not None and index % 128 == 0 and cancelled.is_set():
            raise PreviewCancelled()
        for point in triangle:
            if point not in coords:
                coords[point] = project(point)
    if orbit_zoom is not None:
        box=tuple(op(p[i] for p in coords) for op in (min,max) for i in range(3))
        center,scale=frame(box,width,height,padding,orbit_zoom)
        x0,y0,_=project(center)
        left,top=width/2+offset[0],height/2+offset[1]
    else:
        # Static report pictures can use their entire printable area.
        x0 = min(p[0] for p in coords.values())
        y0 = min(p[1] for p in coords.values())
        dx = max(p[0] for p in coords.values())-x0
        dy = max(p[1] for p in coords.values())-y0
        scale = min((width-padding*2)/max(dx, 1e-9), (height-padding*2)/max(dy, 1e-9))
        left, top = (width-dx*scale)/2, (height-dy*scale)/2
    vertices = {p:((u-x0)*scale+left, (v-y0)*scale+top, d*scale) for p,(u,v,d) in coords.items()}
    def faces():
        for t in triangles:
            screen = [vertices[p] for p in t]
            # Cross product is reversed in screen-y down coordinates.
            nx, ny, nz = _cross3(*screen)
            length = math.hypot(nx, ny, nz)
            if not length or nz >= 0:
                continue
            level = max(0., min(1., (.36*nx+.65*ny-.67*nz)/length))
            yield screen, 22+round(216*level)
    values = (shade_mesh(width, height, faces()) if cancelled is None
              else shade_mesh(width, height, faces(), cancelled))
    rgb = bytearray(3*width*height)
    for i, channel in enumerate(_CHANNELS):
        rgb[i::3] = values.translate(channel)
    return bytes(rgb)


def png(triangles, width=800, height=440, **options):
    return encode(raster(triangles,width,height,**options),width,height)


def encode(rgb,width,height):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag+data) & 0xffffffff))
    source = b"".join(b"\x00"+rgb[i:i+width*3] for i in range(0, len(rgb), width*3))
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))+
            chunk(b"IDAT", zlib.compress(source, 6))+chunk(b"IEND", b""))
