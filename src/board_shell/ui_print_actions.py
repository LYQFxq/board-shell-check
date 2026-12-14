"""Native selection, orbit and manual point input for the print page."""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk

from .core import ValidationError,_number
from .stl import BASES
from .trial import Hole
from .trial_report import view_angles
from .orbit import orbit_angles,zoom_step
from .ui_theme import BLUE, FACE, RED, WHITE
from . import ui_print_canvas as drawing


class CanvasActions:
    def projection(self):
        if self.mode == "frame":
            return self.part.axes[:2] if self.part else (0,1)
        return tuple("XYZ".index(ch) for ch in self.view)

    def home_view(self):
        self.center,self.zoom_scale = None,1.
        self.paint_plan()
        self.home_mesh()

    def home_mesh(self,event=None):
        self.mesh_zoom=1.
        self.orient(None)

    def zoom_mesh(self,event):
        if self.trial and not self.drag3 and not self.busy:
            self.mesh_zoom=zoom_step(self.mesh_zoom,event.delta)
            self.request_mesh()
        return "break"

    def zoom(self,event):
        if not self.part or not self.transform or not event.delta:
            return
        scale = min(max(1., self.zoom_scale * (1.3 if event.delta > 0 else 1/1.3)), 12.)
        point = drawing.world(self,event.x,event.y)
        old_center = drawing.world(self,self.plan.winfo_width()/2,self.plan.winfo_height()/2)
        self.center = (tuple(p+(old-p)*self.zoom_scale/scale for p,old in zip(point,old_center))
                       if scale > 1.0001 else None)
        self.zoom_scale = scale
        self.paint_plan()

    def paint_plan(self,_=None):
        if self.active:
            drawing.plan(self)

    def request_mesh(self,_=None):
        if self.active and not self.paint_id:
            self.paint_id = self.top.after(24,self.paint_mesh)

    def paint_mesh(self):
        self.paint_id = None
        if self.active:
            drawing.model(self)

    def orient(self,angle):
        self.drag3=None
        self.yaw,self.pitch = view_angles(self.trial.report) if self.trial else (205,38)
        if angle is not None:
            face = self.current_side() if self.mode=="frame" and angle==0 else None
            self.yaw,self.pitch = {"front":0,"back":180,"left":270,"right":90}.get(face,0),angle
        self.request_mesh()

    def start_orbit(self,event):
        self.drag3 = (event.x,event.y,self.yaw,self.pitch) if self.trial and not self.busy else None

    def orbit(self,event):
        if not self.drag3 or not self.trial:
            return
        x,y,yaw,pitch = self.drag3
        self.yaw,self.pitch=orbit_angles(yaw,pitch,event.x-x,event.y-y,sense=-1,slop=self.px(3))
        self.request_mesh()

    def end_orbit(self,event):
        self.orbit(event)
        self.drag3=None

    def start_pick(self,event):
        self.drag2 = None
        if self.busy or not self.part or not self.transform or self.pending_scan:
            return
        self.drag2 = (event.x,event.y)

    def drag_pick(self,event):
        if not self.drag2 or self.busy:
            return
        self.plan.delete("rubber")
        self.plan.create_rectangle(*self.drag2,event.x,event.y,outline=BLUE,dash=(6,2),
                                   width=self.px(2),tags="rubber")

    def finish_pick(self,event):
        self.plan.delete("rubber")
        if not self.drag2 or self.busy:
            return
        x,y = self.drag2
        self.drag2 = None
        if max(abs(x-event.x),abs(y-event.y)) < self.px(5):
            if self.mode=="frame":
                targets = [(math.hypot(x-a,y-b),label) for a,b,r,label in self.hit if math.hypot(x-a,y-b) <= r]
                if targets:
                    self.toggle(min(targets)[1])
            return
        left,right = sorted((x,event.x))
        bottom,top = sorted((y,event.y))
        if self.mode=="frame":
            self.active_set.clear()
            self.active_set.update(label for a,b,_,label in self.hit if left <= a <= right and bottom <= b <= top)
            self.selection_changed()
        else:
            i,j = self.projection()
            a,b = drawing.world(self,left,top)
            c,d = drawing.world(self,right,bottom)
            limits = self.part.bounds
            try:
                box = list(self.get_box())
            except ValidationError:
                box = list(limits)
            box[i],box[j] = max(limits[i],round(a,3)),max(limits[j],round(b,3))
            box[i+3],box[j+3] = min(limits[i+3],round(c,3)),min(limits[j+3],round(d,3))
            if box[i]>=box[i+3] or box[j]>=box[j+3]:
                self.warn("框选需与模型重叠。")
            else:
                self.use_box(box)

    def manual_at(self,event):
        self.drag2=None
        if self.part and self.mode=="frame" and self.transform and not self.upper:
            self.manual_dialog(*drawing.world(self,event.x,event.y))
        return "break"

    def manual_dialog(self,u=None,v=None):
        if self.busy or not self.part or self.pending_scan:
            return
        form = tk.Toplevel(self.top)
        form.transient(self.top)
        form.title("手工加孔　·　mm")
        form.resizable(False,False)
        form.configure(bg=WHITE)
        pad=ttk.Frame(form,padding=self.px(18))
        pad.pack()
        ttk.Label(pad,text="指定圆心和直径",style="Section.TLabel").grid(row=0,column=0,columnspan=2,sticky="w")
        basis = BASES[self.part.axis]
        vals=[]
        for i,(label,value) in enumerate(zip((basis["u"],basis["v"],"孔径"),(u,v,3.2)),1):
            ttk.Label(pad,text=label).grid(row=i,column=0,sticky="w",padx=(0,10),pady=6)
            entry = ttk.Entry(pad,width=22)
            if value is not None:
                entry.insert(0,f"{value:.4f}".rstrip("0").rstrip("."))
            entry.grid(row=i,column=1,pady=5,sticky="ew")
            vals.append(entry)
        msg=ttk.Label(pad,text="手工点不继承 PCB 配对。",style="Muted.TLabel",wraplength=self.px(254))
        msg.grid(row=4,column=0,columnspan=2,sticky="w",pady=self.px(6))
        def submit(event=None):
            try:
                self.add_manual(*[a.get() for a in vals])
            except ValueError as exc:
                msg.configure(text=str(exc),foreground=RED)
                return
            form.destroy()
        ttk.Button(pad,text="加入孔组",command=submit,style="Action.TButton").grid(row=5,column=0,columnspan=2,sticky="ew")
        form.bind("<Return>",submit)
        form.bind("<Escape>",lambda _:form.destroy())
        form.update_idletasks()
        x=self.top.winfo_rootx()+(self.top.winfo_width()-form.winfo_reqwidth())//2
        y=self.top.winfo_rooty()+(self.top.winfo_height()-form.winfo_reqheight())//2
        form.geometry(f"{x:+d}{y:+d}")
        form.grab_set()
        vals[0].focus_set()

    def add_manual(self,u,v,diameter):
        u,v,d = (_number(n,"手工孔参数") for n in (u,v,diameter))
        if max(abs(u),abs(v))>1e7 or not .4 <= d <= 50:
            raise ValidationError("请输入有效坐标和 0.4 至 50 mm 孔径。")
        if any(math.dist((u,v),h.xy) <= .001 for h in self.points):
            raise ValidationError("此处已有孔。可直接点选已识别的孔。")
        label = f"M{len(self.manual)+1}"
        self.manual.append(Hole(label,u,v,d))
        if len(self.selected) < 4:
            self.selected.add(label)
        self.center,self.zoom_scale=None,1.
        self.selection_changed()
        self.table.see(label)
        self.status.set(f"已加入 {label}。手工点只核验输入坐标，不继承 PCB 配对。")

    def undo_manual(self):
        if self.manual and not self.busy:
            self.selected.discard(self.manual.pop().label)
            self.selection_changed()

    def table_pick(self,event):
        iid=self.table.identify_row(event.y)
        if iid and not self.busy:
            self.toggle(iid)
            self.table.focus(iid)
            self.table.focus_set()
            return "break"

    def table_toggle(self,_):
        item=self.table.focus()
        if item:
            self.toggle(item)
        return "break"
