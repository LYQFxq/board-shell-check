"""Responsive inspection of the actual study and derived mesh on a Tk canvas."""
import queue
import threading
import tkinter as tk
from tkinter import ttk
from .service_view import scene,projection,render,edges,STYLES
from .ui_theme import BLUE,RED,FACE,INK,MUTED,GREEN,WHITE
from .ui_service_form import button
from .ui_navigation import choice
from .orbit import orbit_angles

NORMAL=1.52


def view_controls(w):
    w.volume=w.painting=False
    w.model3d=w.rendered_image=w.frame_timer=w.grabbed=None
    w.draw_sequence=0
    w.frame_stop=None
    w.scale3d=NORMAL
    w.angles=(20.,28.)
    w.view_mode="xray"
    w.display_btn=button(w,w.tabs,"装配 3D",w.toggle_view,"Tint","right")
    w.viewbar=f=ttk.Frame(w.panel)
    w.view_styles={}
    for key,caption in STYLES.items():
        b=button(w,f,caption,lambda name=key:w.select_style(name))
        w.view_styles[key]=b
        choice(b,key==w.view_mode)
    w.show_source=tk.BooleanVar(w.top,False)
    w.original_view=ttk.Checkbutton(f,variable=w.show_source,text="仅对照原壳",command=w.draw)
    w.original_view.pack(side="left",padx=w.px(7))
    w.controls.append(w.original_view)
    button(w,f,"复位",w.reset_scene,"Compact","right")
    ttk.Label(f,text="中键旋转　Ctrl + 中键平移",style="Muted.TLabel").pack(side="right",padx=w.px(7))
    w.canvas.bind("<ButtonPress-1>",w.grab_scene)
    w.canvas.bind("<B1-Motion>",w.drag_scene)
    w.canvas.bind("<ButtonRelease-1>",w.release_scene)
    from .view_controls import Navigation
    from .ui_service_plot import navigate
    w.scale_plan=1.
    w.navigation=Navigation(w.canvas,w,lambda:"scale3d" if w.volume else "scale_plan",lambda:navigate(w),
                            spatial=lambda:w.volume,enabled=lambda:bool(w.result and not w.busy),
                            rotate=(w.grab_scene,w.drag_scene,w.release_scene))
    w.canvas.bind("<Double-Button-3>",lambda e:w.reset_scene())


class Inspector:
    def view_sync(self,ready):
        if not ready or not self.result or self.tab!="check":
            self.display_btn.state(["disabled"])
        if self.tab=="check":
            if not self.display_btn.winfo_manager():
                self.display_btn.pack(side="right",padx=(self.px(3),0))
        else:
            self.display_btn.pack_forget()
        if not (ready and self.job and self.job.proposal) or self.view_mode=="body":
            self.original_view.state(["disabled"])
            self.show_source.set(False)

    def revoke_frame(self):
        if self.frame_stop:
            self.frame_stop.set()
        self.draw_sequence+=1
        self.rendered_image=self.model3d=None
        if self.frame_timer and (not self.painting or not self.active):
            self.top.after_cancel(self.frame_timer)
            self.frame_timer=None

    def toggle_view(self):
        self.volume=not self.volume
        self.navigation.normal=NORMAL if self.volume else 1.
        self.navigation.clear()
        if self.volume:
            self.viewbar.pack(fill="x",before=self.canvas,pady=(0,self.px(1)))
        else:
            self.viewbar.pack_forget()
            self.revoke_frame()
            self.show_source.set(False)
        self.display_btn.configure(text="剖面与开口" if self.volume else "装配 3D")
        self.draw()

    def select_style(self,key):
        self.view_mode=key
        if key=="body":
            self.show_source.set(False)
        self.sync()
        for name,b in self.view_styles.items():
            choice(b,name==key)
        self.draw()

    def reset_scene(self):
        if self.volume:
            self.angles=(20.,28.)
            self.navigation.clear()
            self.draw()

    def grab_scene(self,e):
        if self.volume and self.result:
            self.grabbed=e.x,e.y,*self.angles

    def drag_scene(self,e):
        if self.grabbed and self.volume:
            x,y,yaw,pitch=self.grabbed
            self.angles=orbit_angles(yaw,pitch,e.x-x,e.y-y,sense=-1)
            self.draw()

    def release_scene(self,e=None):
        if self.grabbed:
            self.grabbed=None
            self.draw()

    def camera(self):
        w,h=self.canvas.winfo_width(),self.canvas.winfo_height()
        # An unmapped automation window has no client size. Still validate its mesh and pose.
        width,height=(min(1550,w),min(1000,h)) if w>30 and h>30 else (510,320)
        return projection(self.model3d,width,height,*self.angles,self.scale3d,self.navigation.offset)

    def request_frame(self):
        if not self.volume or not self.result or self.tab!="check":
            return
        self.draw_sequence+=1
        if self.frame_stop:
            self.frame_stop.set()
        if self.frame_timer and not self.painting:
            self.top.after_cancel(self.frame_timer)
            self.frame_timer=None
        self.rendered_image=None
        current=self.job.proposal.window if self.job and self.job.proposal and not self.show_source.get() else self.study
        self.model3d=scene(current,self.result,self.index)
        self.wire(self.camera(),quick=True)
        if self.grabbed:
            return
        if not self.painting and not self.frame_timer:
            self.frame_timer=self.top.after(85,self.paint_model)

    def wire(self,camera,quick=False):
        cv,p,m=self.canvas,self.px,self.model3d
        w,h=cv.winfo_width(),cv.winfo_height()
        dx,dy=(w-camera.width)/2,(h-camera.height)/2

        def draw_box(box,color,weight,dash=None,rim=None):
            for a,b in edges(box,rim):
                x,y,_=camera.point(a)
                u,v,_=camera.point(b)
                cv.create_line(x+dx,y+dy,u+dx,v+dy,fill=color,width=weight,dash=dash)
        if quick:
            draw_box(m.bounds,"#cbd9e2",1)
            for b in m.members:
                tone={"selected":BLUE,"conflict":RED,"board":GREEN}.get(b["role"],"#8697ad")
                draw_box(b["box"],tone,p(1) if b["role"] in ("selected","conflict") else 1,rim=b.get("outline_mm"))
        draw_box(m.sweep,"#b3630d",p(1),(p(4),p(3)),rim=m.sweep_rim)
        if not quick and w>p(340) and h>p(190):
            self.mark_axes(camera,w,h)
            if self.view_mode!="shell":
                self.mark_parts(m,camera,dx,dy,w,h)
        tag="原壳对照 · 结果表仍为副本" if self.show_source.get() else (
             "开窗副本" if self.job and self.job.proposal else "当前壳体")
        if self.view_mode=="body":
            tag="隐藏壳体"
        board=(m.board+" 版") if m.board else (
                "共用 · 两版叠显" if any(i["board"] for i in m.members) else "共用")
        title=f"{tag}　/　{board}　{m.ref}"
        cv.create_text(p(12),p(12),anchor="nw",text=title,font=(FACE,10,"bold"),fill=INK)
        cv.create_text(w-p(12),p(12),anchor="ne",text=f"{self.scale3d/NORMAL*100:.0f}%",fill=MUTED,font=(FACE,9))
        tip="拖动中 · 包络预览" if self.grabbed else "正在渲染…" if quick else "蓝色为选中件　橙色虚线为通道　红色为冲突件"
        cv.create_text(p(12),h-p(10),anchor="sw",text=tip,fill=INK,font=(FACE,9))

    def mark_axes(self,camera,w,h):
        p,cv=self.px,self.canvas
        origin=(w-p(55),h-p(51))
        center=camera.point((0.,0.,0.))
        for i,(name,color) in enumerate(zip("XYZ",(RED,GREEN,BLUE))):
            unit=[float(i==j) for j in range(3)]
            point=camera.point(unit)
            u,v=((point[j]-center[j])/camera.scale for j in (0,1))
            if abs(u)+abs(v)<.15:
                continue
            cv.create_line(*origin,origin[0]+u*p(29),origin[1]+v*p(29),fill=color,arrow="last",width=p(1))
            cv.create_text(origin[0]+u*p(38),origin[1]+v*p(38),text=name,fill=color,font=(FACE,9,"bold"))

    def mark_parts(self,m,camera,dx,dy,w,h):
        cv,p=self.canvas,self.px
        ranked=sorted((b for b in m.members if b["role"] in ("selected","conflict")),
                      key=lambda b:b["role"]!="selected")
        for i,b in enumerate(ranked[:3]):
            focus=b["box"]
            loc=b.get("contact_mm")
            x,y,_=camera.point(loc or [(lo+hi)/2 for lo,hi in zip(focus,focus[3:])])
            x+=dx
            y+=dy
            if not (0<=x<w and 0<=y<h):
                continue
            color=BLUE if b["role"]=="selected" and not loc else RED
            tx,ty=(w*.8 if i==1 else w*.2),(h*.32 if i!=2 else h*.67)
            if tx==x and ty==y:
                continue
            d=1 if tx>x else -1
            cv.create_line(x,y,tx-d*p(18),ty,tx,ty,width=p(1),fill=color)
            if loc:
                cv.create_oval(x-p(9),y-p(9),x+p(9),y+p(9),outline=WHITE,width=p(3))
                cv.create_oval(x-p(9),y-p(9),x+p(9),y+p(9),outline=RED,width=p(1))
            cv.create_oval(x-p(3),y-p(3),x+p(3),y+p(3),fill=color,outline=WHITE,width=p(1))
            caption=b["ref"][:12]+("　干涉点" if loc else "　冲突" if i else "")
            cv.create_text(tx,ty-p(5),text=caption,anchor="se" if d>0 else "sw",
                           fill=color,font=(FACE,10,"bold"))

    def paint_model(self):
        self.frame_timer=None
        if not self.active or self.tab!="check" or not self.volume or not self.model3d or self.grabbed or self.painting:
            return
        self.painting=True
        stop=self.frame_stop=threading.Event()
        camera,model,mode,ticket=self.camera(),self.model3d,self.view_mode,self.draw_sequence
        result=queue.Queue()
        def compute():
            try:
                result.put(render(model,camera,mode,cancelled=stop))
            except Exception as exc:
                result.put(str(exc) or "无法绘制当前壳体。")

        def complete():
            self.frame_timer=None
            if not self.active:
                return
            try:
                frame=result.get_nowait()
            except queue.Empty:
                self.frame_timer=self.top.after(35,complete)
                return
            self.painting=False
            self.frame_stop=None
            if not self.volume or self.tab!="check" or not self.model3d:
                return
            if ticket!=self.draw_sequence:
                self.frame_timer=self.top.after(60,self.paint_model)
                return
            if isinstance(frame,str):
                self.note(frame,RED)
                return
            self.rendered_image=tk.PhotoImage(master=self.canvas,data=frame,format="png")
            cv=self.canvas
            cv.delete("all")
            cv.create_image(cv.winfo_width()/2,cv.winfo_height()/2,image=self.rendered_image)
            self.wire(camera)
        try:
            threading.Thread(target=compute,daemon=True).start()
        except (OSError,RuntimeError) as exc:
            result.put(str(exc))
        self.frame_timer=self.top.after(28,complete)
