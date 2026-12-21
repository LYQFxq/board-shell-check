"""Small depth-buffer renderer for the STL viewer. Never used for measurements."""
from __future__ import annotations

import base64
from array import array
import math
import struct
import zlib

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


def _ppm(values,w,h):
    rgb=bytearray(3*w*h)
    for i,table in enumerate(_CHANNELS):
        rgb[i::3]=values.translate(table)
    return f"P6\n{w} {h}\n255\n".encode()+rgb


def _png(values,w,h):
    """Encode a compact true-color PNG on the render worker, never in Tk."""
    rgb=bytearray(3*w*h)
    for i,table in enumerate(_CHANNELS):
        rgb[i::3]=values.translate(table)
    raw=b"".join(b"\0"+rgb[y*w*3:(y+1)*w*3] for y in range(h))
    def chunk(kind,data):
        return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data)&0xffffffff)
    payload=(b"\x89PNG\r\n\x1a\n"+
             chunk(b"IHDR",struct.pack(">2I5B",w,h,8,2,0,0,0))+
             chunk(b"IDAT",zlib.compress(raw,3))+chunk(b"IEND",b""))
    return base64.b64encode(payload)


class PreviewCancelled(Exception):
    """Raised when a newer view makes the current disposable frame obsolete."""


def _raster_depth(w,h,faces,cancelled=None):
    if not (w>0 and h>0 and w*h<=MAX_PIXELS):
        raise ValueError("预览分辨率超出范围")
    values=bytearray(w*h)
    depths=array("d",[-math.inf])*(w*h)
    for face_index,(points,tone) in enumerate(faces):
        if cancelled is not None and face_index%16==0 and cancelled.is_set():
            raise PreviewCancelled()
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
                if cancelled is not None and (y&63)==0 and cancelled.is_set():
                    raise PreviewCancelled()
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
    return values,depths


def shade_mesh(w,h,faces,cancelled=None):
    """Rasterize screen triangles at pixel centers, positive depth towards viewer."""
    values,_=_raster_depth(w,h,faces,cancelled)
    return values


def wire_mesh(w,h,faces,cancelled=None):
    """Rasterize visible sampled triangle edges instead of creating Tk polygons."""
    _surface,depths=_raster_depth(w,h,faces,cancelled)
    values=bytearray(w*h)
    for face_index,(triangle,_tone) in enumerate(faces):
        if cancelled is not None and face_index%16==0 and cancelled.is_set():
            raise PreviewCancelled()
        for start,end in ((triangle[0],triangle[1]),(triangle[1],triangle[2]),(triangle[2],triangle[0])):
            x0,y0,z0=start
            x1,y1,z1=end
            steps=max(1,math.ceil(max(abs(x1-x0),abs(y1-y0))))
            for i in range(steps+1):
                if cancelled is not None and i%256==0 and cancelled.is_set():
                    raise PreviewCancelled()
                t=i/steps
                x,y=round(x0+(x1-x0)*t),round(y0+(y1-y0)*t)
                if not (0<=x<w and 0<=y<h):
                    continue
                z=z0+(z1-z0)*t
                index=y*w+x
                if z+1e-7>=depths[index]:
                    values[index]=105
    return values


def preview_request(app,width,height):
    model=app.stl_model
    triangles=model.get("triangles_mm",[])
    if not triangles:
        return None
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
    show_wire=app.wireframe.get()
    key=(id(model),angle,w,h,scale,show_wire)
    return {"key":key,"triangles":triangles,"bounds":bounds,"angle":angle,
            "width":w,"height":h,"left":left,"top":top,"x0":x0,"y0":y0,
            "scale":scale,"wireframe":show_wire,"original_count":len(triangles),
            "canvas_width":width,"canvas_height":height}


def prepare_preview(request,cancelled):
    """Project and rasterize a request without touching Tk or application state."""
    triangles=request["triangles"]
    angle=request["angle"]
    x0,y0,scale=request["x0"],request["y0"],request["scale"]
    def project(p):
        x,y,z=p
        return (x-y)*.7071067812,(x+y)*.4082482905-z*.8164965809,(x+y+z)*.5773502692
    def local(point):
        x,y,z=project(point)
        return 1+(x-x0)*scale,1+(y-y0)*scale,z
    stride=max(1,math.ceil(len(triangles)/MAX_FACES))
    faces=[]
    scanlines=0
    for index in range(0,len(triangles),stride):
        if index%64==0 and cancelled.is_set():
            raise PreviewCancelled()
        triangle=triangles[index]
        pts=[turn(p,angle) for p in triangle]
        projected=[local(p) for p in pts]
        ys=[p[1] for p in projected]
        scanlines+=1+max(ys)-min(ys)
        faces.append((projected,_intensity(pts)))
    # Preview-only budgets never limit slicing or any engineering check.
    if scanlines>MAX_SCANLINES:
        faces=faces[::math.ceil(scanlines/MAX_SCANLINES)]
    if cancelled.is_set():
        raise PreviewCancelled()
    w,h=request["width"],request["height"]
    pixels=wire_mesh(w,h,faces,cancelled) if request["wireframe"] else shade_mesh(w,h,faces,cancelled)
    return {"key":request["key"],"png_b64":_png(pixels,w,h),"width":w,"height":h,
            "left":request["left"],"top":request["top"],"face_count":len(faces),
            "original_count":request["original_count"],"wireframe":request["wireframe"],
            "angle":angle,"canvas_width":request["canvas_width"],
            "canvas_height":request["canvas_height"]}


def _section_points(request,options):
    bounds=request["bounds"]
    lo,hi=bounds["min"],bounds["max"]
    angle=request["angle"]
    x0,y0,scale=request["x0"],request["y0"],request["scale"]
    i="xyz".index(options["axis"])
    u,v=(k for k in range(3) if k!=i)
    def project(p):
        x,y,z=p
        return (x-y)*.7071067812,(x+y)*.4082482905-z*.8164965809,(x+y+z)*.5773502692
    plane=[]
    for a,b in ((lo,lo),(hi,lo),(hi,hi),(lo,hi)):
        p=[0.]*3
        p[i]=options["level_mm"]
        p[u],p[v]=a[u],b[v]
        x,y,_=project(turn(p,angle))
        plane.extend([request["left"]+1+(x-x0)*scale,request["top"]+1+(y-y0)*scale])
    return plane


def draw_mesh(app,canvas,width,height):
    from .ui_async_preview import LatestPreviewRenderer
    request=preview_request(app,width,height)
    if request is None:
        return
    key=request["key"]
    app._mesh_preview_current_key=key
    if app._mesh_preview_worker is None:
        app._mesh_preview_worker=LatestPreviewRenderer(prepare_preview)
    cache=app.mesh_cache
    current = cache and cache[0] == key
    if app._mesh_preview_requested_key!=key:
        app._mesh_preview_requested_key=key
        app._mesh_preview_error=None
        if current:
            app._mesh_preview_worker.invalidate()
        else:
            app._mesh_preview_worker.submit(key,request)
    if current:
        # The same raster can be reused in a wider canvas. Its original
        # offset cannot: both the image and the cut must use today's origin.
        canvas.create_image(request["left"],request["top"],image=cache[1],anchor="nw",tags="mesh-solid")
    elif app._mesh_preview_error and app._mesh_preview_error[0]==key:
        canvas.create_text(width/2,height/2,text="预览生成失败："+str(app._mesh_preview_error[1])[:160],
                           fill=MUTED,width=width-self_px(app,36),justify="center",font=(FACE,9),tags="mesh-error")
        return
    else:
        # Never draw a new plane over a raster belonging to another pose.
        # The temporary box and plane share the final projection.
        lo, hi = request["bounds"]["min"], request["bounds"]["max"]
        for index, axis in enumerate("xyz"):
            for level in (lo[index], hi[index]):
                box = _section_points(request, {"axis": axis, "level_mm": level})
                canvas.create_polygon(box, fill="", outline="#adbdce", tags="mesh-preview-box")
        canvas.create_text(width/2,height-self_px(app,42),text="正在更新模型，灰线显示外包范围",
                           fill=MUTED,font=(FACE,9),tags="mesh-preview-pending")
    plane=_section_points(request,app.stl_options)
    canvas.create_polygon(plane,fill="",outline=BLUE,width=self_px(app,2),
                          dash=(self_px(app,6),self_px(app,3)),tags="mesh-section")
    caption=f"原始网格 {request['original_count']} 面    ·    预览上限 {MAX_FACES} 面"
    if MAX_FACES<len(request["triangles"]):
        caption+="（预览已简化，截面仍用全部网格）"
    canvas.create_text(self_px(app,13),self_px(app,12),text=caption,anchor="nw",fill=MUTED,width=width-self_px(app,130),font=(FACE,9))
    canvas.create_text(width-self_px(app,14),self_px(app,12),text=f"视角 {request['angle']*90}°",anchor="ne",fill=INK,font=(FACE,9,"bold"))
    options=app.stl_options
    canvas.create_text(width/2,height-self_px(app,18),text=f'蓝色虚线为 {options["axis"].upper()} = {options["level_mm"]:g} mm 截面，旋转视图不改变装配角度。',
                       fill=BLUE,width=width-self_px(app,34),font=(FACE,9),justify="center")


def self_px(app,value):
    return app._px(value)
