"""Small depth-buffer renderer for the STL viewer. Never used for measurements."""
from __future__ import annotations

from array import array
import math
import tkinter as tk

from .ui_theme import BLUE, INK, MUTED, FACE

MAX_PIXELS=1_900_000
MAX_FACES=4800
MAX_SCANLINES=550_000


def turn(point, quarter):
    x,y,z=point
    return ((x,y,z),(-y,x,z),(-x,-y,z),(y,-x,z))[quarter%4]


def shade_mesh(w,h,faces):
    """Rasterize screen triangles at pixel centers, positive depth towards viewer."""
    if not (w>0 and h>0 and w*h<=MAX_PIXELS):
        raise ValueError("预览分辨率超出范围")
    values=bytearray(w*h)
    depths=array("d",[-math.inf])*(w*h)
    for points,tone in faces:
        a,b,c=sorted(points,key=lambda p:p[1])
        x0,y0,z0=a
        x1,y1,z1=b
        x2,y2,z2=c
        dx1,dy1,dz1=x1-x0,y1-y0,z1-z0
        dx2,dy2,dz2=x2-x0,y2-y0,z2-z0
        determinant=dx1*dy2-dx2*dy1
        if abs(determinant)<1e-10 or not dy2:
            continue
        zx=(dz1*dy2-dz2*dy1)/determinant
        zy=(dx1*dz2-dx2*dz1)/determinant
        long_edge=dx2/dy2
        for p,q in ((a,b),(b,c)):
            if q[1]<=p[1]:
                continue
            short_edge=(q[0]-p[0])/(q[1]-p[1])
            top=max(0,math.ceil(p[1]-.5))
            bottom=min(h,math.ceil(q[1]-.5))
            for y in range(top,bottom):
                left=math.ceil(x0+(y+.5-y0)*long_edge-.5)
                right=math.ceil(p[0]+(y+.5-p[1])*short_edge-.5)
                if left>right:
                    left,right=right,left
                if left<0:
                    left=0
                if right>w:
                    right=w
                if left>=right:
                    continue
                z=z0+(left+.5-x0)*zx+(y+.5-y0)*zy
                offset=y*w
                for i in range(offset+left,offset+right):
                    if z>depths[i]:
                        depths[i]=z
                        values[i]=tone
                    z+=zx
    return values


def _intensity(points):
    """Light the geometric face rather than trusting the supplied normal."""
    p,q,r=points
    u,v,w=(b-a for a,b in zip(p,q))
    x,y,z=(b-a for a,b in zip(p,r))
    nx,ny,nz=v*z-w*y,w*x-u*z,u*y-v*x
    mag=math.hypot(nx,ny,nz)
    if not mag:
        return 1
    return 1+round(254*min(1,abs(nx*.20+ny*.44+nz*.875)/mag))


def _rgb(level):
    if not level:
        return 248,251,255
    t=(level-1)/254
    return round(43+139*t),round(81+133*t),round(121+126*t)


_PALETTE=[_rgb(i) for i in range(256)]
_CHANNELS=tuple(bytes(values) for values in zip(*_PALETTE))


def _image(master,w,h,values):
    rgb=bytearray(3*w*h)
    for i,table in enumerate(_CHANNELS):
        rgb[i::3]=values.translate(table)
    return tk.PhotoImage(master=master,data=f"P6\n{w} {h}\n255\n".encode()+rgb,format="PPM")


def draw_mesh(app,canvas,width,height):
    model=app.stl_model
    triangles=model.get("triangles_mm",[])
    if not triangles:
        return
    px=app._px
    bounds=model["bounds_mm"]
    lo,hi=bounds["min"],bounds["max"]
    angle=app.model_turn
    def project(p):
        x,y,z=p
        return (x-y)*.7071067812,(x+y)*.4082482905-z*.8164965809,(x+y+z)*.5773502692
    box=[project(turn((x,y,z),angle)) for x in (lo[0],hi[0]) for y in (lo[1],hi[1]) for z in (lo[2],hi[2])]
    x0,x1=min(p[0] for p in box),max(p[0] for p in box)
    y0,y1=min(p[1] for p in box),max(p[1] for p in box)
    dx=max(x1-x0,1e-8)
    dy=max(y1-y0,1e-8)
    scale=max(1e-10,min((width-px(90))/dx,(height-px(100))/dy,
                        math.sqrt((MAX_PIXELS-50000)/(dx*dy)),2350/dx,1550/dy))
    w,h=math.ceil(dx*scale)+2,math.ceil(dy*scale)+2
    left,top=(width-w)//2,(height-h)//2
    def local(point):
        x,y,z=project(point)
        return 1+(x-x0)*scale,1+(y-y0)*scale,z
    show_wire=app.wireframe.get()
    key=(id(model),angle,w,h,scale,show_wire)
    if not app.mesh_cache or app.mesh_cache[0]!=key:
        stride=max(1,math.ceil(len(triangles)/MAX_FACES))
        faces=[]
        scanlines=0
        for triangle in triangles[::stride]:
            pts=[turn(p,angle) for p in triangle]
            projected=[local(p) for p in pts]
            ys=[p[1] for p in projected]
            scanlines+=1+max(ys)-min(ys)
            faces.append((projected,_intensity(pts)))
        # The display budget never limits slicing or any engineering check.
        if scanlines>MAX_SCANLINES:
            faces=faces[::math.ceil(scanlines/MAX_SCANLINES)]
        if show_wire:
            picture=None
        else:
            picture=_image(canvas,w,h,shade_mesh(w,h,faces))
        app.mesh_cache=(key,picture,faces)
    _,picture,faces=app.mesh_cache
    if picture is not None:
        canvas.create_image(left,top,image=picture,anchor="nw",tags="mesh-solid")
    else:
        for tri,tone in sorted(faces,key=lambda item:sum(p[2] for p in item[0])):
            canvas.create_polygon([v for x,y,z in tri for v in (left+x,top+y)],fill="#%02x%02x%02x"%_PALETTE[tone],
                                  outline="#6c8eae",width=.7,tags="mesh-face")
    options=app.stl_options
    i="xyz".index(options["axis"])
    u,v=(k for k in range(3) if k!=i)
    plane=[]
    for a,b in ((lo,lo),(hi,lo),(hi,hi),(lo,hi)):
        p=[0.]*3
        p[i]=options["level_mm"]
        p[u],p[v]=a[u],b[v]
        x,y,_=local(turn(p,angle))
        plane.extend([left+x,top+y])
    canvas.create_polygon(plane,fill="",outline=BLUE,width=px(2),dash=(px(6),px(3)),tags="mesh-section")
    caption=f"原始网格 {len(triangles)} 面    ·    预览 {len(faces)} 面"
    if len(faces)<len(triangles):
        caption+="（预览已简化，截面仍用全部网格）"
    canvas.create_text(px(13),px(12),text=caption,anchor="nw",fill=MUTED,width=width-px(130),font=(FACE,9))
    canvas.create_text(width-px(14),px(12),text=f"视角 {angle*90}°",anchor="ne",fill=INK,font=(FACE,9,"bold"))
    canvas.create_text(width/2,height-px(18),text=f'蓝色虚线为 {options["axis"].upper()} = {options["level_mm"]:g} mm 截面，旋转视图不改变装配角度。',
                       fill=BLUE,width=width-px(34),font=(FACE,9),justify="center")
