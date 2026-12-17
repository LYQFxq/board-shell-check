"""Original 24-unit line glyphs. Rasterised once per physical size, without icon fonts."""
from functools import lru_cache
from math import hypot
import struct
import tkinter as tk
import zlib

# Each stroke is a series of points or a circle (cx, cy, radius).
PATHS={
    "open":((2,19,2,5,9,5,11,8,20,8,20,11),(2,19,6,11,22,11,18,19,2,19)),
    "save":((4,3,16,3,21,8,21,21,3,21,3,3,4,3),(8,3,8,9,16,9,16,3),(8,21,8,14,16,14,16,21)),
    "down":((6,9,12,15,18,9),),
    "new":((5,3,15,3,20,8,20,21,5,21,5,3),(12,10,12,17),(8.5,13.5,15.5,13.5)),
    "add":((12,4,12,20),(4,12,20,12)),
    "back":((10,5,3,12,10,19),(3,12,21,12)),
    "undo":((8,5,3,10,8,15),(3,10,15,10,19,12,21,16,21,19)),
    "redo":((16,5,21,10,16,15),(21,10,9,10,5,12,3,16,3,19)),
    "export":((12,3,12,15),(7,10,12,15,17,10),(3,15,3,21,21,21,21,15)),
    "box":((3,7,12,2,21,7,21,17,12,22,3,17,3,7,12,12,21,7),(12,12,12,22)),
    "layout":((3,3,21,3,21,21,3,21,3,3),(3,9,21,9),(10,9,10,21)),
    "joint":((2,5,15,5,15,16,2,16,2,5),(9,9,22,9,22,20,9,20,9,9)),
    "curve":((3,19,3,10,6,7,10,5,14,5,18,7,21,11,21,19,3,19),(7,15,10,12,13,12,17,15),(7,9,1.4)),
    "print":((3,8,3,4,21,4,21,8),(9,4,9,10,12,13,15,10,15,4),(6,17,18,17),(2,21,22,21)),
    "link":((6,6,3.2),(18,18,3.2),(9,6,17,6,17,10),(15,18,7,18,7,14),(14,8,17,11,20,8),(4,16,7,13,10,16)),
    "check":((4,12,10,18,21,6),),
    "inspect":((10,10,7),(15,15,21,21),(6,10,9,13,14,7)),
    "layers":((2,7,12,2,22,7,12,12,2,7),(2,12,12,17,22,12),(2,17,12,22,22,17)),
    "target":((12,12,7.5),(12,2,12,7),(12,17,12,22),(2,12,7,12),(17,12,22,12),(12,12,1.4)),
    "ruler":((3,15,15,3,21,9,9,21,3,15),(7,11,10,14),(10,8,12,10),(13,5,16,8)),
    "settings":((3,7,7,7),(13,7,21,7),(10,7,3),(3,17,11,17),(17,17,21,17),(14,17,3)),
    "chart":((3,3,3,21,21,21),(6,16,11,10,15,13,21,5)),
    "pcb":((3,4,21,4,21,20,3,20,3,4),(7,8,1.2),(17,16,1.2),(7,16,7,13,11,9,17,9)),
    "review":((4,4,20,4,20,20,4,20,4,4),(7,9,9,11,12,7),(15,9,17,9),(7,16,17,16)),
    "expand":((3,9,3,3,9,3),(15,3,21,3,21,9),(21,15,21,21,15,21),(9,21,3,21,3,15)),
}


@lru_cache(maxsize=128)
def mask(key, size):
    if not 8<=size<=128:
        raise ValueError("图标尺寸超出范围")
    # A rounded stroke with a one-pixel coverage ramp, evaluated at display resolution.
    scale=size/24
    edge=max(.7,1.04*scale)+.5
    pixels=bytearray(size*size)
    for path in PATHS[key]:
        pts=[n*scale-.5 for n in path]
        ring=len(pts)==3
        for i in range(0,len(pts)-2,2):
            x,y=pts[i:i+2]
            r=pts[2] if ring else 0.
            u,v=(x,y) if ring else pts[i+2:i+4]
            dx,dy=u-x,v-y
            den=dx*dx+dy*dy or 1.
            for j in range(max(0,int(min(y,v)-edge-r)),min(size,int(max(y,v)+edge+r)+1)):
                for k in range(max(0,int(min(x,u)-edge-r)),min(size,int(max(x,u)+edge+r)+1)):
                    step=max(0.,min(1.,((k-x)*dx+(j-y)*dy)/den))
                    d=abs(hypot(k-x-dx*step,j-y-dy*step)-r)
                    pos=j*size+k
                    pixels[pos]=max(pixels[pos],min(255,round(255*(edge-d))))
    return bytes(pixels)


def png(key,size,colour):
    def block(tag,payload):
        return (struct.pack(">I",len(payload))+tag+payload+
                struct.pack(">I",zlib.crc32(tag+payload)))
    rgb=bytes.fromhex(colour.lstrip("#"))
    if len(rgb)!=3:
        raise ValueError("图标色应为 RGB")
    a=mask(key,size)
    data=bytearray()
    for i in range(size):
        data.append(0)
        for alpha in a[i*size:(i+1)*size]:
            data.extend(rgb)
            data.append(alpha)
    return (b"\x89PNG\r\n\x1a\n"+block(b"IHDR",struct.pack(">IIBBBBB",size,size,8,6,0,0,0))
            +block(b"IDAT",zlib.compress(data))+block(b"IEND",b""))


def icon(master,key,colour,size):
    root=master._root()
    if not hasattr(root,"_line_images"):
        root._line_images={}
    token=(key,colour,min(128,max(8,size)))
    if token not in root._line_images:
        root._line_images[token]=tk.PhotoImage(master=root,data=png(key,token[2],colour),format="png")
    return root._line_images[token]


def decorate(button,key,px,colour,*,size=16):
    main=icon(button,key,colour,px(size))
    muted=icon(button,key,"#91a3b6" if colour.lower()=="#ffffff" else "#76899f",px(size))
    button.configure(image=(main, "disabled", muted),compound="left")
    return button
