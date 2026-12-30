"""Non-blocking Windows update status. No project metadata is passed to the client."""
from __future__ import annotations

from queue import Empty, Queue
from threading import Thread
import sys
import tkinter as tk
from tkinter import ttk

from . import APP_NAME, DESKTOP_BUILD
from .ui_theme import GREEN, MUTED, RED
from .windows_update import (home_for,automatic,configure,rollback,check,remember,due,REPOSITORY)


def controller(app):
    if not getattr(app,"updates",None):
        app.updates=Updates(app)
    return app.updates


def _request(events,home,portable,background):
    try:
        info=check(home,DESKTOP_BUILD,install=portable,background=background,
                   progress=lambda s:events.put(("progress",s)))
        if portable:
            remember(home,info["state"],info["version"])
        events.put(("done",info))
    except Exception as err:
        if portable:
            try:
                remember(home,"error",DESKTOP_BUILD)
            except (ValueError,OSError):
                pass
        events.put(("error",str(err)))


class Updates:
    def __init__(self,app):
        self.app,self.root=app,app.root
        self.home=home_for(app.project_root)
        self.portable=bool(getattr(sys,"frozen",False))
        self.status=tk.StringVar(self.root,"可随时检查新版，断网不影响本地校核。")
        self.enabled=tk.BooleanVar(self.root,self.portable and automatic(self.home))
        self.busy=False
        self.dialog=self.timer=None
        self.events=Queue()
        self.color=MUTED

    def open(self):
        if self.dialog:
            self.dialog.lift()
            return
        p=self.app._px
        w=self.dialog=tk.Toplevel(self.root)
        w.title(APP_NAME+" · 软件更新")
        w.transient(self.root)
        w.resizable(False,False)
        w.protocol("WM_DELETE_WINDOW",self.close)
        w.bind("<Escape>",lambda e:self.close())
        box=ttk.Frame(w,padding=p(20))
        box.pack(fill="both",expand=True)
        ttk.Label(box,text=APP_NAME+"  "+DESKTOP_BUILD,style="Subhead.TLabel").pack(anchor="w")
        ttk.Label(box,text="GitHub   /   "+REPOSITORY,style="Muted.TLabel").pack(anchor="w",pady=(p(4),p(16)))
        self.switch=ttk.Checkbutton(box,variable=self.enabled,text="启动后自动检查并下载新版",command=self.toggle)
        self.switch.pack(anchor="w")
        message=("只请求公开清单与便携包，不发送工程。签名和文件校验通过后，下次启动使用新版。"
                 "回退会停用自动下载，保留已下载文件。" if self.portable else
                 "源码运行只检查版本。自动切换与回退请在 Windows 便携版中使用。")
        ttk.Label(box,text=message,wraplength=p(400),justify="left",style="Muted.TLabel").pack(
            anchor="w",pady=(p(6),p(14)))
        self.note=ttk.Label(box,textvariable=self.status,foreground=self.color,wraplength=p(400),justify="left")
        self.note.pack(fill="x",pady=(0,p(16)))
        row=ttk.Frame(box)
        row.pack(fill="x")
        self.check_btn=ttk.Button(row,text="检查并下载" if self.portable else "检查版本",command=self.start,
                                  style="Action.TButton")
        self.check_btn.pack(side="left")
        self.back=ttk.Button(row,text="回到内置版本",command=self.restore,style="Tint.TButton")
        self.back.pack(side="left",padx=p(8))
        ttk.Button(row,text="关闭",command=self.close,style="Compact.TButton").pack(side="right")
        self.sync()
        w.update_idletasks()
        x=max(0,self.root.winfo_rootx()+(self.root.winfo_width()-w.winfo_reqwidth())//2)
        y=max(0,self.root.winfo_rooty()+(self.root.winfo_height()-w.winfo_reqheight())//2)
        w.geometry(f"+{x}+{y}")
        self.check_btn.focus_set()

    def close(self):
        if self.dialog:
            self.dialog.destroy()
            self.dialog=None

    def shutdown(self):
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer=None
        self.close()

    def sync(self):
        if self.dialog:
            self.check_btn.state(["disabled" if self.busy else "!disabled"])
            self.switch.state(["!disabled" if self.portable else "disabled"])
            self.back.state(["disabled" if self.busy or not self.portable else "!disabled"])
            self.note.configure(foreground=self.color)

    def notice(self,message,color=MUTED):
        self.color=color
        self.status.set(str(message)[:300])
        self.sync()

    def toggle(self):
        try:
            configure(self.home,self.enabled.get())
            self.notice("已启用自动下载。" if self.enabled.get() else "已暂停自动下载，可手动检查。")
        except (ValueError,OSError) as e:
            self.enabled.set(automatic(self.home))
            self.notice(e,RED)

    def restore(self):
        try:
            rollback(self.home)
            self.enabled.set(False)
            self.app.update_btn.configure(text="v"+DESKTOP_BUILD+" 更新")
            self.notice("下次请从原便携目录启动。已停用自动下载，工程和设置保留。")
        except (ValueError,OSError) as e:
            self.notice(e,RED)

    def start(self,background=False):
        if self.busy or background and not (self.portable and due(self.home)):
            return
        self.busy=True
        self.notice("正在检查公开版本…")
        try:
            Thread(target=_request,args=(self.events,self.home,self.portable,background),
                   name="release-check",daemon=True).start()
        except RuntimeError as e:
            self.events.put(("error",str(e)))
        self.timer=self.root.after(80,self.poll)

    def poll(self):
        self.timer=None
        while True:
            try:
                kind,msg=self.events.get_nowait()
            except Empty:
                self.timer=self.root.after(80,self.poll)
                return
            if kind=="progress":
                self.notice(msg)
                continue
            self.busy=False
            if kind=="error":
                self.notice(msg,RED)
            elif msg["state"]=="ready":
                self.app.update_btn.configure(text="重启用新版")
                self.notice(f'已验证 v{msg["version"]}。请保存工程并重新启动，当前窗口可继续使用。',GREEN)
            elif msg["state"]=="available":
                self.notice(f'发现 v{msg["version"]}，当前为源码运行。')
            elif msg["state"]=="paused":
                self.notice("自动更新已暂停。")
            else:
                self.notice("当前已是最新发布版。",GREEN)
            return
