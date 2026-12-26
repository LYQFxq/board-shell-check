"""Windows GDI bitmap path for transient preview frames, never for verification.

Only the built-in, non-windowed software format is selected. No visible
window or separate graphics driver is required. Every handle belongs to
the current render call and is freed on its creating worker thread.
"""
from __future__ import annotations

import ctypes as c
import math
import struct
from contextlib import contextmanager

from .orbit import frame
from .trial_render import _CHANNELS

# Load only Windows' system libraries. Use typed pointers on 64-bit systems.
_gdi=c.WinDLL("gdi32.dll",winmode=0x800)
_gl=c.WinDLL("opengl32.dll",winmode=0x800)
P,I,U,F,D=c.c_void_p,c.c_int,c.c_uint,c.c_float,c.c_double


def _api(library,name,result,*args):
    f=getattr(library,name)
    f.argtypes=args
    f.restype=result
    return f


_dc=_api(_gdi,"CreateCompatibleDC",P,P)
_dib=_api(_gdi,"CreateDIBSection",P,P,P,U,P,P,U)
_select=_api(_gdi,"SelectObject",P,P,P)
_free_bitmap=_api(_gdi,"DeleteObject",I,P)
_free_dc=_api(_gdi,"DeleteDC",I,P)
_describe=_api(_gdi,"DescribePixelFormat",I,P,I,U,P)
_set=_api(_gdi,"SetPixelFormat",I,P,I,P)
_create=_api(_gl,"wglCreateContext",P,P)
_current=_api(_gl,"wglMakeCurrent",I,P,P)
_delete=_api(_gl,"wglDeleteContext",I,P)
_has_context=_api(_gl,"wglGetCurrentContext",P)
_error=_api(_gl,"glGetError",U)
_finish=_api(_gl,"glFinish",None)
_enable=_api(_gl,"glEnable",None,U)
_clear=_api(_gl,"glClear",None,U)
_viewport=_api(_gl,"glViewport",None,I,I,I,I)
_mode=_api(_gl,"glMatrixMode",None,U)
_ortho=_api(_gl,"glOrtho",None,D,D,D,D,D,D)
_transform=_api(_gl,"glLoadMatrixd",None,P)
_light=_api(_gl,"glLightfv",None,U,U,P)
_material=_api(_gl,"glMaterialfv",None,U,U,P)
_arrays=_api(_gl,"glInterleavedArrays",None,U,I,P)
_draw=_api(_gl,"glDrawArrays",None,U,I,I)
_color_mask=_api(_gl,"glColorMask",None,*([c.c_ubyte]*4))
_offset=_api(_gl,"glPolygonOffset",None,F,F)
_disable=_api(_gl,"glDisable",None,U)
_disable_array=_api(_gl,"glDisableClientState",None,U)
_color=_api(_gl,"glColor3f",None,F,F,F)
_polygon=_api(_gl,"glPolygonMode",None,U,U)
_depth_func=_api(_gl,"glDepthFunc",None,U)


def _format(dc):
    desc=c.create_string_buffer(40)  # PIXELFORMATDESCRIPTOR
    count=_describe(dc,1,40,desc)
    for i in range(1,count+1):
        if not _describe(dc,i,40,desc):
            continue
        flags,kind,color=struct.unpack_from("<IBB",desc,4)
        # DRAW_TO_BITMAP + SUPPORT_OPENGL + GENERIC_FORMAT, single buffered RGBA.
        if (flags & 0x68)==0x68 and not (flags & 1) and kind==0 and color==32 and desc.raw[23]>=16:
            if _set(dc,i,desc):
                return True
    return False


@contextmanager
def _surface(width,height):
    if _has_context() or not (1<=width<=2352 and 1<=height<=2048 and width*height<=4194304):
        raise OSError("bitmap format unavailable")
    dc=_dc(None)
    if not dc:
        raise OSError("no device context")
    bmp=old=ctx=None
    try:
        bits=P()
        info=struct.pack("<IiiHH6I",40,width,height,1,32,0,0,0,0,0,0)
        bmp=_dib(dc,info,0,c.byref(bits),None,0)
        if not bmp or not bits.value:
            raise OSError("no bitmap")
        old=_select(dc,bmp)
        if not old or not _format(dc):
            raise OSError("no bitmap pixel format")
        ctx=_create(dc)
        if not ctx or not _current(dc,ctx):
            raise OSError("no memory rendering context")
        yield bits
    finally:
        if ctx:
            _current(None,None)
            _delete(ctx)
        if old:
            _select(dc,old)
        if bmp:
            _free_bitmap(bmp)
        _free_dc(dc)


def render(points,bounds,w,h,padding,yaw,pitch,zoom,offset=(0.,0.),*,indexed=False,wire=False):
    """Shade the same orthographic pose into a bottom-up 32-bit DIB."""
    if not points or len(points)%72 or len(points)>72*240000:
        raise ValueError("invalid packed mesh")
    (x,y,z),scale=frame(bounds,w,h,padding,zoom)
    a,e=map(math.radians,(yaw,pitch))
    co,si,ce,se=math.cos(a),math.sin(a),math.cos(e),math.sin(e)
    near=max(1.,math.dist(bounds[:3],bounds[3:]))
    with _surface(w,h) as bits:
        _viewport(0,0,w,h)
        _clear(0x4100)  # color + depth
        for cap in ((0x0B71,) if indexed else (0x0B44,0x0B71,0x0B50,0x4000)):  # cull, depth, lighting, light 0
            _enable(cap)
        _mode(0x1701)
        dx,dy=offset
        half=-w/2 if indexed else w/2
        dx=-dx if indexed else dx
        _ortho((-half-dx)/scale,(half-dx)/scale,(-h/2+dy)/scale,(h/2+dy)/scale,-near,near)
        _mode(0x1700)
        _light(0x4000,0x1203,(F*4)(-.36,.65,.67,0.))
        _material(0x0408,0x1200,(F*4)(0.,0.,0.,1.))
        _material(0x0408,0x1600,(F*4)(22/255,0.,0.,1.))
        _material(0x0408,0x1201,(F*4)(216*math.sqrt(.36**2+.65**2+.67**2)/255,0.,0.,1.))
        _transform((D*16)(co,-si*se,si*ce,0, si,co*se,-co*ce,0, 0,ce,se,0,
                          -x*co-y*si,(x*si-y*co)*se-z*ce,(-x*si+y*co)*ce-z*se,1))
        # Both GL_C3F_V3F and GL_N3F_V3F use six tightly packed floats.
        _arrays(0x2A24 if indexed else 0x2A25,0,points)
        if indexed and wire:
            # Populate the depth buffer without colour. Only edges visible from
            # this pose can then pass the second depth test, including backfaces.
            _color_mask(0,0,0,0)
            _enable(0x8037)  # GL_POLYGON_OFFSET_FILL
            _offset(1.,1.)
            _draw(4,0,len(points)//24)
            _disable(0x8037)
            _color_mask(1,1,1,1)
            _disable_array(0x8076)  # GL_COLOR_ARRAY
            _color(105/255,0.,0.)
            _polygon(0x0408,0x1B01)  # front and back, lines
            _depth_func(0x0203)  # GL_LEQUAL
        _draw(4,0,len(points)//24)
        _finish()
        if _error():
            raise OSError("bitmap draw failed")
        red=c.string_at(bits,w*h*4)[2::4]
    red=b"".join(red[o:o+w] for o in range((h-1)*w,-1,-w))
    if indexed:
        return red
    rgb=bytearray(3*w*h)
    for i,channel in enumerate(_CHANNELS):
        rgb[i::3]=red.translate(channel)
    return bytes(rgb)
