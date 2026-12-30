"""Mouse navigation for drawings and assemblies. All distances here are screen pixels."""
from __future__ import annotations

import math


DEFAULT_STEPS = (1.25, 1.13)


def wheel_factor(delta, *, spatial=False, step=None, fine=False):
    """One Windows detent is 120. Retain partial touchpad steps."""
    base = 1.05 if fine else (DEFAULT_STEPS[int(spatial)] if step is None else step)
    return base**max(-4.,min(4.,(-delta if spatial else delta)/120.))


def offset(canvas):
    nav=getattr(canvas,"_view_control",None)
    return nav.offset if nav else (0.,0.)


def magnification(canvas):
    nav=getattr(canvas,"_view_control",None)
    return nav.value if nav else 1.


def fixed_label(canvas, px, *coords, **options):
    """Keep screen annotations readable when a drawing passes underneath."""
    item=canvas.create_text(*coords, tags=("view-caption",), **options)
    bounds=canvas.bbox(item)
    if bounds:
        left,top,right,bottom=bounds
        bg=canvas.create_rectangle(left-px(4),top-px(2),right+px(4),bottom+px(2),
                                   fill=canvas.cget("background"),outline="",tags=("view-caption",))
        canvas.tag_lower(bg,item)
    return item


def fit_hint(canvas, px):
    """Show a way back when all detail is out of view. Never change the camera."""
    nav=getattr(canvas,"_view_control",None)
    if not nav or (nav.value==nav.normal and max(map(abs,nav.offset))<.1):
        return
    w,h=canvas.winfo_width(),canvas.winfo_height()
    if w<px(116) or h<px(65):
        return
    visible=set(canvas.find_overlapping(1,1,w-1,h-1))
    visible.difference_update(canvas.find_withtag("view-guide"))
    if len(visible)>3:
        return
    for item in visible:
        if canvas.type(item) not in ("rectangle","polygon","oval"):
            return
        x,y,u,v=canvas.bbox(item)
        if not (x<=0 and y<=0 and u>=w and v>=h):
            return
    from .ui_theme import BLUE, FACE
    label="按 F 或双击中键回全图" if w>=px(250) else "F 回全图"
    msg=canvas.create_text(w/2,h/2,fill=BLUE,font=(FACE,10,"bold"),text=label,tags=("fit-hint",))
    x,y,u,v=canvas.bbox(msg)
    bg=canvas.create_rectangle(x-px(10),y-px(6),u+px(10),v+px(6),fill="#f5faff",
                               outline="#abc9e5",tags=("fit-hint",))
    canvas.tag_lower(bg,msg)


def move_drawing(canvas, tag, old, new):
    """Apply an absolute pan/zoom to already projected world geometry in one Tk call per axis."""
    x, y, scale = old
    u, v, current = new
    if current != scale:
        ratio = current/scale
        canvas.scale(tag, x, y, ratio, ratio)
    if (x, y) != (u, v):
        canvas.move(tag, u-x, v-y)


class MiddleClicks:
    """Let Tk decide double-click timing, but require two plain clicks, not drags."""
    def __init__(self,canvas):
        self.cancel()
        canvas.bind("<Unmap>",self.cancel,add="+")

    def cancel(self,event=None):
        self.first=self.second=False
        self.point=None

    @staticmethod
    def plain(event):
        return (event is not None and getattr(event,"num",2)==2
                and not (getattr(event,"state",0) & (1|4|8|0x20000)))

    def press(self,event,second=False):
        self.second=second and self.first
        self.first=False
        self.point=(event.x,event.y) if self.plain(event) else None

    def move(self,event):
        if self.point and (abs(event.x-self.point[0])>3 or abs(event.y-self.point[1])>3):
            self.cancel()

    def release(self,event):
        if not self.plain(event):
            self.cancel()
            return False
        self.move(event)
        fit=self.point is not None and self.second
        self.first=self.point is not None and not fit
        self.second=False
        self.point=None
        return fit


class Navigation:
    """Bind a local camera without replacing a drawing's left-button commands.

    A 2D drawing pans on middle-drag. A 3D view orbits on middle-drag,
    pans with Ctrl and zooms with Shift. Neither path edits a part.
    """
    def __init__(self,canvas,owner,scale,draw,*,spatial=False,enabled=None,rotate=None,
                 reset=None,normal=1.,center=None,changed=None,step=None):
        self.canvas=canvas
        self.owner=owner
        self.scale=scale
        self.draw=draw
        self.spatial=spatial if callable(spatial) else lambda:spatial
        self.enabled=enabled or (lambda:True)
        self.rotate=rotate
        self.reset=reset
        self.normal=normal
        self.center=center or (lambda:(canvas.winfo_width()/2,canvas.winfo_height()/2))
        self.changed=changed
        self.step=step
        self.offset=(0.,0.)
        self.drag=None
        self._zoom=normal
        canvas._view_control=self
        canvas.bind("<Destroy>",self.detach,add="+")
        canvas.bind("<MouseWheel>",self.wheel)
        canvas.bind("<ButtonPress-2>",self.begin)
        canvas.bind("<B2-Motion>",self.move)
        canvas.bind("<ButtonRelease-2>",self.end)
        self.clicks=MiddleClicks(canvas)
        canvas.bind("<Double-Button-2>",lambda e:self.begin(e,second=True))
        for key in ("f","F"):
            canvas.bind("<KeyPress-"+key+">",self.fit)

    def detach(self,event):
        # Break bound callback cycles on the Tk thread before a mesh worker
        # can become the one to run finalizers for the discarded page.
        self.canvas._view_control=None
        self.owner=self.draw=self.enabled=self.reset=self.rotate=self.changed=None
        self.spatial=self.scale=self.center=self.drag=self.step=None

    @property
    def field(self):
        return self.scale() if callable(self.scale) else self.scale

    @property
    def value(self):
        return getattr(self.owner,self.field) if self.field else self._zoom

    @value.setter
    def value(self,v):
        if self.field:
            setattr(self.owner,self.field,v)
        else:
            self._zoom=v

    def clear(self):
        self.restore(self.normal,(0.,0.))

    def restore(self,value,position):
        self.clicks.cancel()
        if self.drag:
            self.canvas.configure(cursor=self.drag[-1])
        self.drag=None
        self.value=value
        self.offset=position
        if self.changed:
            self.changed(self.value)

    def fit(self,event=None):
        self.clear()
        if self.reset:
            self.reset()
        self.draw()
        return "break"

    def zoom_at(self,x,y,factor):
        self.clicks.cancel()
        old=self.value
        new=min(32.*self.normal,max(.15*self.normal,old*factor))
        if not math.isfinite(new) or not old or new==old:
            return
        cx,cy=self.center()
        dx,dy=self.offset
        q=new/old
        self.offset=(x-cx+(dx-x+cx)*q, y-cy+(dy-y+cy)*q)
        self.value=new
        if self.changed:
            self.changed(new)
        self.draw()

    def wheel(self,event):
        if self.enabled() and event.delta and not self.drag:
            self.canvas.focus_set()
            spatial=bool(self.spatial())
            steps=getattr(self.canvas._root(), "_wheel_steps", DEFAULT_STEPS)
            rate=self.step() if self.step else steps[int(spatial)]
            self.zoom_at(event.x,event.y,wheel_factor(event.delta,spatial=spatial,step=rate,
                                                       fine=bool(getattr(event,"state",0) & 1)))
        return "break"

    def begin(self,event,*,second=False):
        if not self.enabled():
            self.clicks.cancel()
            return "break"
        self.clicks.press(event,second)
        self.canvas.focus_set()
        action="pan"
        if self.spatial() and not (event.state & 4):
            if event.state & 1:
                action="zoom"
            elif self.rotate:
                action="rotate"
                self.rotate[0](event)
        self.anchor=event.x,event.y
        self.drag=(event.x,event.y,action,self.canvas.cget("cursor"))
        if action=="pan":
            self.canvas.configure(cursor="fleur")
        return "break"

    def move(self,event):
        self.clicks.move(event)
        if self.drag and self.enabled():
            x,y,action,cursor=self.drag
            if action=="rotate":
                self.rotate[1](event)
            elif action=="zoom":
                self.zoom_at(*self.anchor,2.**max(-3,min(3,(y-event.y)/125)))
                self.drag=x,event.y,action,cursor
            else:
                dx,dy=self.offset
                self.offset=(dx+event.x-x,dy+event.y-y)
                self.drag=event.x,event.y,action,cursor
                self.draw()
        return "break"

    def end(self,event):
        if self.drag:
            _,_,action,cursor=self.drag
            self.drag=None
            if action=="rotate" and len(self.rotate)>2:
                self.rotate[2](event)
            self.canvas.configure(cursor=cursor)
            if self.clicks.release(event) and self.enabled():
                self.fit()
        return "break"
