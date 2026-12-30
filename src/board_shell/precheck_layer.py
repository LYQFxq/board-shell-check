"""Bounded screen cache for dense apertures. Geometry checks always use the actual board."""
from __future__ import annotations

from collections import OrderedDict
import math
from queue import Empty,SimpleQueue
from threading import Thread
import struct
import tkinter as tk
import zlib


def _fill(data,board,scale,x0,y0,w,h):
    """Paint the substrate in the same opaque pass. A Win32 region per dot is quadratic."""
    spans=[[] for _ in range(h)]
    rim=[(x*scale-x0,-y*scale-y0) for x,y in board.outline]
    for i,p in enumerate(rim):
        (a,b),(c,d)=sorted((p,rim[i-1]),key=lambda q:q[1])
        if d==b:
            continue
        step=(c-a)/(d-b)
        for y in range(max(0,math.ceil(b-.5)),min(h,math.ceil(d-.5))):
            x=round(a+(y+.5-b)*step)
            spans[y].append(min(max(x,0),w))
    for i,row in enumerate(spans):
        row.sort()
        base=i*(w+1)+1
        for a,b in zip(row[::2],row[1::2]):
            data[base+a:base+b]=b"\3"*(b-a)


def tile(board,scale,window,*,substrate=False):
    """Indexed scan lines with PNG filter 0, y up in model space and down on screen."""
    x0,y0,w,h=window
    stride=w+1
    data=bytearray(stride*h)
    if substrate:
        _fill(data,board,scale,x0,y0,w,h)
    if board.index:
        group=board.index.window(x0/scale,-(y0+h)/scale,(x0+w)/scale,-y0/scale)
    else:
        group=enumerate(board.marks)
    for _,point in group:
        if point.kind=="孔口":
            continue
        x=point.x*scale-x0
        y=-point.y*scale-y0
        u,v,r=point.u*scale,point.v*scale,point.r*scale
        left,right=x-u-r,x+u+r
        top,bottom=y-v-r,y+v+r
        if left>=w or right<=0 or top>=h or bottom<=0:
            continue
        ink=b"\2" if point.kind in ("待核孔","定位孔","钻孔") else b"\1"
        lo=max(0,int(top+.5))
        hi=min(h,int(bottom+.5))
        if lo>=hi:
            lo=max(0,min(h-1,int(y)))
            hi=lo+1
        if r<=.5:
            a=max(0,int(left+.5))
            b=min(w,max(a+1,int(right+.5)))
            strip=ink*(b-a)
            for i in range(lo,hi):
                j=i*stride+1
                data[j+a:j+b]=strip
        else:
            for i in range(lo,hi):
                dist=max(0.,abs(i+.5-y)-v)
                dx=u+math.sqrt(max(0,r*r-dist*dist))
                a=max(0,int(x-dx+.5))
                b=min(w,max(a+1,int(x+dx+.5)))
                if b>a:
                    j=i*stride+1
                    data[j+a:j+b]=ink*(b-a)
    return data


def _chunk(name,d):
    return struct.pack(">I",len(d))+name+d+struct.pack(">I",zlib.crc32(name+d))


def png(board,scale,window):
    pixels=tile(board,scale,window,substrate=True)
    header=struct.pack(">IIBBBBB",window[2],window[3],8,3,0,0,0)
    return (b"\x89PNG\r\n\x1a\n"+_chunk(b"IHDR",header)+
            _chunk(b"PLTE",bytes.fromhex("f5f7fa4f687c865309e5f1ee"))+
            _chunk(b"IDAT",zlib.compress(pixels,1))+_chunk(b"IEND",b""))


def _window(eye,w,h,bounds,scale):
    x0,y0,x1,y1=bounds
    def interval(lo,hi,center,extent):
        a=math.floor(lo*scale)-4
        b=math.ceil(hi*scale)+4
        length=extent+256
        if b-a<=length:
            return a,b-a
        # Keep a short pan within the same viewport-sized bitmap.
        return round((center*scale-extent/2)/128)*128-128,length
    left,width=interval(x0,x1,eye.center_x,w)
    top,height=interval(-y1,-y0,-eye.center_y,h)
    return left,top,width,height


class Dense:
    """One outstanding job, one coalesced demand, a small cache and no Tk calls off-thread."""
    def __init__(self,graph):
        self.graph=graph
        self.cache=OrderedDict()
        self.tag=None
        self.failed=set()
        self.ready=SimpleQueue()
        self.working=None
        self.ask=None
        self.board=None
        self.active=None

    def clear(self):
        self.ask=self.active=self.board=None
        self.cache.clear()
        self.failed.clear()

    def _request(self,zoom):
        g=self.graph
        return (float(f"{zoom:.12g}"),_window(g.eye,g.w,g.h,self.bounds,zoom))

    def render(self):
        g=self.graph
        if self.board is not g.board:
            self.clear()
            self.board=g.board
            xs,ys=zip(*self.board.outline)
            self.bounds=(min(xs)-3,min(ys)-3,max(xs)+3,max(ys)+3)
        key=self.ask=self._request(g.eye.scale)
        if key in self.cache:
            if key!=self.active or not g.canvas.find_withtag("dense"):
                self.apply(key)
            else:
                g.project()
                g.side.loadinfo.configure(text="")
            return
        g.side.loadinfo.configure(text="绘制开窗…")
        self.start(key)

    def apply(self,key):
        g=self.graph
        g.project()
        self.active=key
        self.cache.move_to_end(key)
        x,y=g.at(0,0)
        left,top,_,_=key[1]
        c=g.canvas
        c.delete("dense")
        c.create_image(x+left,y+top,image=self.cache[key],anchor="nw",tags=("dense","world"))
        g.overlay()
        g.ruler()
        c.tag_raise("outline")
        c.tag_raise("hole")
        c.tag_raise("live")
        c.tag_raise("ruler")
        g.side.loadinfo.configure(text="")

    def start(self,key):
        if self.working is not None:
            return
        g=self.graph
        q=self.ready
        board=self.board
        self.working=key
        def build():
            try:
                q.put((board,key,png(board,*key)))
            except Exception:
                q.put((board,key,None))
        Thread(target=build,name="hesun-board-display",daemon=True).start()
        self.tag=g.canvas.after(8,self.poll)

    def poll(self):
        self.tag=None
        g=self.graph
        try:
            board,key,raw=self.ready.get_nowait()
        except Empty:
            self.tag=g.canvas.after(9,self.poll)
            return
        self.working=None
        if board is self.board and raw:
            try:
                self.cache[key]=tk.PhotoImage(master=g.canvas,data=raw,format="png")
            except tk.TclError:
                raw=None
        if board is self.board and raw:
            if self.ask==key:
                self.apply(key)
            while len(self.cache)>4:
                first=next(iter(self.cache))
                if first==self.active:
                    self.cache.move_to_end(first)
                else:
                    self.cache.popitem(last=False)
        if board is self.board and not raw:
            self.failed.add(key)
            if key==self.ask:
                self.clear()
                g.project()
                g.canvas.delete("dense")
                g.side.pg.say("密集开窗图像加载失败，已改用逐点绘制。")
                g.overlay()
                g.ruler()
                g.position=0
                g.batch()
                return
        if self.board and self.ask is not None and self.ask not in self.cache:
            self.start(self.ask)
        elif self.board and self.active and self.active==self.ask and g.canvas.winfo_ismapped():
            step=g.side.pg.root._wheel_steps[0]
            for ratio in (step,1/step):
                key=self._request(g.eye.scale*ratio)
                if key not in self.cache and key not in self.failed:
                    self.start(key)
                    return
