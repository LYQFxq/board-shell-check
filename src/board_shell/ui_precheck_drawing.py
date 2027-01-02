"""Front-facing drawing. Pan/zoom transform screen items only, never board coordinates."""
from __future__ import annotations

import math
import tkinter as tk
from time import perf_counter

from .viewport import Viewport
from .view_controls import wheel_factor
from .ui_theme import (BLUE, RED, GREEN, AMBER, WASH, INK, MUTED, WHITE, BOLD, SMALL, UNIT)


class Drawing:
    def __init__(self,side,host):
        self.side=side
        self.p=side.pg.p
        self.canvas=c=tk.Canvas(host,background=WASH,highlightthickness=0,width=1,height=1,
                                takefocus=True,cursor="crosshair")
        from .precheck_layer import Dense
        self.eye=Viewport()
        self.dense=Dense(self)
        self.anchor=None
        self.w=self.h=1
        self.drag=self.board=self.timer=self.layout=None
        self.position=0
        self.min_scale=.01
        self.reset=True
        self.shown=()
        c.bind("<Configure>",self.resize)
        c.bind("<MouseWheel>",self.wheel)
        c.bind("<ButtonPress-2>",self.start)
        c.bind("<B2-Motion>",self.move)
        c.bind("<ButtonRelease-2>",self.stop)
        c.bind("<Double-Button-2>",self.fit)
        c.bind("<Button-1>",self.click)
        c.bind("<Motion>",self.cursor)
        c.bind("<Key-f>",self.fit)
        c.bind("<Home>",self.fit)

    def point(self,x,y):
        return self.eye.world(x,y,self.w,self.h)

    def at(self,x,y):
        return self.eye.screen(x,y,self.w,self.h)

    def start(self,e):
        self.drag=(e.x,e.y)
        self.canvas.configure(cursor="fleur")
        return "break"

    def move(self,e):
        if self.drag and self.board:
            dx,dy=e.x-self.drag[0],e.y-self.drag[1]
            self.eye.pan(dx,dy)
            self.drag=(e.x,e.y)
            if self.dense.board:
                if self.dense.active and self.dense.active==self.dense.ask:
                    self.project()
                self.dense.render()
            else:
                self.canvas.move("world",dx,dy)
        return "break"

    def stop(self,e):
        self.drag=None
        self.canvas.configure(cursor="crosshair")
        if self.board and self.board.holes and len(self.board.holes)<=24:
            self.overlay()
        return "break"

    def wheel(self,e):
        if self.board:
            factor=wheel_factor(e.delta,step=self.side.pg.root._wheel_steps[0],fine=bool(e.state&1))
            before=self.eye.scale
            scale=min(max(before*factor,self.min_scale/8),min(10000,self.min_scale*300))
            self.eye.zoom_at(scale/before,e.x,e.y,self.w,self.h)
            if self.dense.board:
                self.dense.render()
            else:
                self.canvas.scale("world",e.x,e.y,self.eye.scale/before,self.eye.scale/before)
                self.overlay()
                self.ruler()
            self.cursor(e)
        return "break"

    def project(self):
        x,y=self.at(0,0)
        zoom=self.eye.scale
        if self.anchor:
            a,b,s=self.anchor
            if s!=zoom:
                self.canvas.scale("world",a,b,zoom/s,zoom/s)
            self.canvas.move("world",x-a,y-b)
        self.anchor=(x,y,zoom)

    def click(self,e):
        if self.dense.board and self.dense.ask!=self.dense.active:
            self.side.pg.say("正在更新密集开窗，请稍后再取点。")
            return
        self.canvas.focus_set()
        if not self.board:
            self.side.pg.choose_plate()
            return
        x,y=self.point(e.x,e.y)
        spots=self.side.pg.spots
        found=next((i for i,s in enumerate(spots) if math.hypot(x-s.x,y-s.y)<=max(5/self.eye.scale,s.d/2)),None)
        if found is not None:
            self.side.pick(found)
        else:
            self.side.draft(x,y)

    def cursor(self,e):
        if self.board and not self.drag:
            x,y=self.point(e.x,e.y)
            self.side.xy.configure(text=f"X {x:.2f}    Y {y:.2f}")

    def suspend(self):
        for t in (self.timer,self.layout):
            if t:
                self.canvas.after_cancel(t)
        self.timer=self.layout=None

    def resize(self,e):
        if self.layout:
            self.canvas.after_cancel(self.layout)
        self.layout=self.canvas.after(16,self.show)

    def locate(self,item):
        """Use the same millimetre transform as wheel zoom and recenter on the selected head."""
        self.drag=None
        self.eye.center_x,self.eye.center_y=item.x,item.y
        self.eye.auto_fit=False
        self.eye.scale=min(10000,self.min_scale*300,
                           max(self.min_scale,min(self.w,self.h)/max(8.,item.d*3.5)))
        self.reset=True
        self.canvas.configure(cursor="crosshair")
        self.show()
        self.canvas.focus_set()

    def fit(self,e=None):
        self.drag=None
        self.canvas.configure(cursor="crosshair")
        self.eye.auto_fit=True
        self.reset=True
        self.show()
        return "break"

    def show(self):
        self.suspend()
        c,b,p=self.canvas,self.side.pg.plate,self.p
        w,h=c.winfo_width(),c.winfo_height()
        if w<30 or h<30:
            return
        changed=b is not self.board
        if changed:
            self.dense.clear()
        same=(self.w,self.h)==(w,h)
        self.w,self.h=w,h
        self.board=b
        if not b:
            self.side.loadinfo.configure(text="")
            c.delete("all")
            c.create_text(w/2,h/2-p(16),text="打开板图",font=BOLD,fill=BLUE)
            c.create_text(w/2,h/2+p(16),text="嘉立创 .eprj3、Gerber ZIP 或 board.json",font=SMALL,fill=MUTED)
            return
        if not self.reset and not changed and same and self.position==len(b.marks):
            self.overlay()
            return
        self.reset=False
        if self.eye.auto_fit or changed:
            self.eye.auto_fit=True
            coords=list(zip(*b.outline))
            bounds=(min(coords[0]),min(coords[1]),max(coords[0]),max(coords[1]))
            self.eye.fit(bounds,w,h,p(38))
            self.min_scale=self.eye.scale
        c.delete("all")
        pts=[self.at(*v) for v in b.outline]
        c.create_polygon(pts,fill=("" if len(b.marks)>480 else "#e5f1ee"),outline="#386958",width=p(2),tags=("world","outline"))
        for x,y,d in b.holes:
            a,z=self.at(x,y)
            r=d/2*self.eye.scale
            c.create_oval(a-r,z-r,a+r,z+r,fill=WHITE,outline=BLUE,width=p(2),tags=("world","hole"))
        self.position=0
        self.anchor=(*self.at(0,0),self.eye.scale)
        self.overlay()
        self.ruler()
        if len(b.marks)>480:
            self.position=len(b.marks)
            self.side.loadinfo.configure(text="绘制开窗…")
            self.dense.render()
        else:
            self.batch()

    def batch(self):
        self.timer=None
        deadline=perf_counter()+.005
        c,b=self.canvas,self.board
        zoom=self.eye.scale
        while self.position<len(b.marks):
            q=b.marks[self.position]
            self.position+=1
            if q.kind=="孔口":
                continue
            self.mark(q,zoom)
            if self.position%32==0 and perf_counter()>deadline:
                self.timer=c.after(7,self.batch)
                break
        if self.position==len(b.marks):
            self.side.loadinfo.configure(text="")
        else:
            self.side.loadinfo.configure(text=f"绘制 {self.position} / {len(b.marks)}")
        c.tag_raise("live")
        c.tag_raise("ruler")

    def mark(self,q,scale,hot=False):
        c=self.canvas
        a,z=self.at(q.x,q.y)
        u,v,r=q.u*scale,q.v*scale,q.r*scale
        l,t,h,b=a-u-r,z-v-r,a+u+r,z+v+r
        color=AMBER if q.kind in ("钻孔","待核孔","定位孔") else "#4f687c"
        kw=dict(fill=hot if hot else color,outline="",tags=("world","live" if hot else "mark"))
        if u==v==0:
            c.create_oval(l,t,h,b,**kw)
        elif r<.35:
            c.create_rectangle(l,t,h,b,**kw)
        else:
            pts=[]
            for x,y,start in ((a+u,z+v,0),(a-u,z+v,90),(a-u,z-v,180),(a+u,z-v,270)):
                for j in range(5):
                    angle=math.radians(start+j*22.5)
                    pts.extend((x+r*math.cos(angle),y+r*math.sin(angle)))
            c.create_polygon(*pts,**kw)

    def ruler(self):
        c,p=self.canvas,self.p
        c.delete("ruler")
        if not self.board:
            return
        s=self.eye.scale
        base=10**math.floor(math.log10(p(120)/s))
        length=base*max(v for v in (1,2,5) if v*base*s<=p(120)+1e-6)
        x,y=p(18),self.h-p(20)
        end=x+length*s
        c.create_rectangle(0,self.h-p(38),end+p(86),self.h,fill=WASH,outline="",tags="ruler")
        c.create_line(x,y-p(3),x,y+p(3),x,y,end,y,end,y-p(3),end,y+p(3),fill=MUTED,tags="ruler")
        c.create_text(end+p(8),y,text=f"{length:g} mm",fill=MUTED,font=SMALL,anchor="w",tags="ruler")
        x,y=self.w-p(54),self.h-p(22)
        c.create_line(x,y,x,y-p(28),fill=MUTED,arrow="last",tags="ruler")
        c.create_line(x,y,x+p(28),y,fill=MUTED,arrow="last",tags="ruler")
        c.create_text(x,y-p(39),text="Y",font=SMALL,fill=INK,tags="ruler")
        c.create_text(x+p(38),y,text="X",font=SMALL,fill=INK,tags="ruler")

    def labels(self,spots,occupied):
        """Keep support and hole references outside their common ring at every zoom."""
        c,p=self.canvas,self.p
        frame=c.bbox("outline")
        if not frame:
            return
        l,t,r,b=frame
        cx,cy=(l+r)/2,(t+b)/2
        inset=p(3)
        reserved=[(0,self.h-p(40),p(226),self.h),
                  (self.w-p(62),self.h-p(72),self.w,self.h),*occupied]
        def place(name,x,y,radius,ink,is_hole):
            d=radius+p(4)
            lr=((x+d,y,"w"),(x-d,y,"e"))
            ud=((x,y+d,"n"),(x,y-d,"s"))
            if x>cx:
                lr=lr[::-1]
            if y>cy:
                ud=ud[::-1]
            # Near a legend, the free patch may be diagonal to the ring.
            diagonal=tuple((a,b,v+h) for _,b,v in ud for a,_,h in lr)
            choices=(lr+ud if is_hole else ud+lr)+diagonal
            if not (-d<y<self.h+d and -d<x<self.w+d):
                return
            tag=c.create_text(0,0,text=name,fill=ink,font=SMALL if is_hole else BOLD,
                              tags=("world","live","ref"))
            best=None
            for a,z,anchor in choices:
                c.coords(tag,a,z)
                c.itemconfigure(tag,anchor=anchor)
                box=c.bbox(tag)
                x0,y0,x1,y1=box
                if x0<0 or y0<0 or x1>self.w or y1>self.h:
                    continue
                if any(x0<right+1 and y0<bottom+1 and x1>left-1 and y1>top-1
                       for left,top,right,bottom in reserved):
                    continue
                if l+inset<x0 and t+inset<y0 and r-inset>x1 and b-inset>y1:
                    reserved.append(box)
                    return
                if best is None and (x1<l-inset or x0>r+inset or y1<t-inset or y0>b+inset):
                    best=(a,z,anchor,box)
            if best:
                a,z,anchor,box=best
                c.coords(tag,a,z)
                c.itemconfigure(tag,anchor=anchor)
                reserved.append(box)
            else:
                c.delete(tag)

        holes=self.board.holes
        rings=[]
        for s,ring,col,visible in spots:
            x,y=self.at(s.x,s.y)
            if s.mounted and len(holes)<=24:
                ring=max([ring]+[d*self.eye.scale/2 for a,z,d in holes if math.hypot(a-s.x,z-s.y)<=.002])
            rings.append((s,ring))
            reserved.append((x-ring,y-ring,x+ring,y+ring))
        for (s,ring),(_,_,col,visible) in zip(rings,spots):
            if visible:
                place(s.ref,*self.at(s.x,s.y),ring,col,False)
        if len(holes)<=24:
            for i,(x,y,d) in enumerate(holes,1):
                clear=max([d*self.eye.scale/2]+[rad for s,rad in rings if math.hypot(x-s.x,y-s.y)<=.002])
                place(f"H{i}",*self.at(x,y),clear,BLUE,True)

    def overlay(self):
        c,side,p=self.canvas,self.side,self.p
        if self.dense.board and self.dense.active!=self.dense.ask and c.find_withtag("dense"):
            return
        c.delete("live")
        if not self.board or self.board is not side.pg.plate:
            return
        if not side.valid:
            self.labels([],[])
            return
        spots,occupied=[],[]
        focus=side.index
        offset,extra=side.tolerances()
        if focus is not None and focus<len(side.results):
            q=side.results[focus]
            s=side.pg.spots[focus]
            if self.board.marks:
                mark=min((m for m in self.board.marks if m.ref==q.nearest),default=None,
                         key=lambda m:m.distance(s.x,s.y))
                if mark:
                    ink=RED if not q.clear else AMBER if q.pending or not self.board.complete else BLUE
                    self.mark(mark,self.eye.scale,ink)
                    a,z=self.at(mark.x,mark.y)
                    ref=c.create_text(a,z-(mark.v+mark.r)*self.eye.scale-p(4),text=mark.ref[:26],
                                      anchor="s",font=BOLD,fill=ink,tags=("world","live"))
                    occupied.append(c.bbox(ref))
        for i,(s,q) in enumerate(zip(side.pg.spots,side.results)):
            a,z=self.at(s.x,s.y)
            r=s.d/2*self.eye.scale
            col=RED if not q.clear else AMBER if q.pending or not self.board.complete else GREEN
            tag=("world","live")
            ring=r+(offset+extra)*self.eye.scale
            c.create_oval(a-ring,z-ring,a+ring,z+ring,outline=col,width=1,dash=(4,3),tags=tag)
            c.create_oval(a-r,z-r,a+r,z+r,outline=col,width=p(3 if focus==i else 2),tags=tag)
            c.create_line(a-p(4),z,a+p(4),z,fill=col,tags=tag)
            c.create_line(a,z-p(4),a,z+p(4),fill=col,tags=tag)
            spots.append((s,ring,col,focus==i or (self.eye.scale>=self.min_scale*.68 and ring>=p(6))))
        self.labels(spots,occupied)
        if side.dirty:
            try:
                x,y,d=side.numbers()
            except ValueError:
                return
            a,z=self.at(x,y)
            r=d/2*self.eye.scale
            c.create_oval(a-r,z-r,a+r,z+r,outline=BLUE,width=p(2),dash=(3,2),tags=("world","live"))
        c.tag_raise("ruler")
