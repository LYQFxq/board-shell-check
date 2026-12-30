"""Opt-in, local responsiveness log. Never store paths, field values or input events."""
from datetime import datetime
from time import monotonic
from tkinter import ttk

from . import APP_NAME, DESKTOP_BUILD


PAGES = (("retro_page", "旧壳换板"), ("shell_page", "生成底壳"), ("print_page", "局部试打"), ("bench_page", "装配复核"),
         ("service_page", "联动验证"), ("curve_page", "曲面试装"), ("layout_page", "设计工程"))


def location(app):
    for name, label in PAGES:
        page = getattr(app, name, None)
        if page:
            if name == "retro_page":
                views={"section":"热源剖面","assembly":"当前装配","before":"改前原壳","cutaway":"三维剖开"}
                label += " / "+views.get(page.view,"立体" if page.view else "俯视")
            elif name == "shell_page":
                label += " / " + {"solid":"立体", "plan":"对位", "flat":"展开"}.get(page.mode, "切换")
            elif name == "service_page" and page.tab == "zones":
                label += " / 试件变更"
            return label, getattr(page, "busy", False)
    if app.joint_window and app.joint_window.active:
        return "共壳设计", app.joint_window.busy
    if getattr(app,"launch_panel",None) and app.launch_panel.winfo_manager():
        return "首页", app.busy
    tab = app.tabs.select()
    if tab == str(app.model_tab):
        return "模型与截面", app.busy
    if tab == str(app.assembly_tab):
        return "装配净空", app.busy
    if tab == str(app.hole_tab):
        return "孔位与板框", app.busy
    return "主窗口其他页", app.busy


class LocalTrace:
    """Only diagnostic launches probe short gaps. Page/busy polling remains at 80 ms."""
    PERIOD_MS = 20
    GAP_MS = 100

    def __init__(self, app):
        self.app = app
        folder = app.runtime_dir / "交互记录"
        folder.mkdir(exist_ok=True)
        self.path = folder / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".txt")
        with self.path.open("x", encoding="utf-8-sig") as f:
            f.write(f"{APP_NAME} {DESKTOP_BUILD}    本机交互记录    {self.PERIOD_MS}/{self.GAP_MS} ms\n时间\t页面\t事件\t毫秒\n")
        self.busy_since = self.tip_id = None
        self.page, _ = location(app)
        self.tip = ttk.Label(app.root, style="Status.TLabel", padding=8)
        self.failed = False
        self.note("启动")
        app.root.bind("<F12>", self.mark, add="+")
        self.last = monotonic()
        self.probe_id = app.root.after(self.PERIOD_MS, self._probe)

    def note(self, event, elapsed=None):
        if self.failed:
            return
        time = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        span = "" if elapsed is None else str(round(elapsed * 1000))
        try:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(f"{time}\t{self.page}\t{event}\t{span}\n")
        except OSError:
            self.failed = True

    def _gap(self, now, *, pulse=False):
        # F12 or the normal queue can run before an overdue timer fires.
        # Count the gap once; a regular UI poll must not mask a short stall.
        if now >= self.last + self.GAP_MS / 1000:
            self.note("界面延迟", now - self.last - self.PERIOD_MS / 1000)
            self.last = now
        elif pulse:
            self.last = now

    def _probe(self):
        self.probe_id = None
        self._gap(monotonic(), pulse=True)
        if not self.failed:
            self.probe_id = self.app.root.after(self.PERIOD_MS, self._probe)

    def tick(self):
        now = monotonic()
        self._gap(now)
        page, busy = location(self.app)
        if self.busy_since is not None and (not busy or page != self.page):
            self.note("后台结束" if not busy else "离开处理中页面", now - self.busy_since)
            self.busy_since = None
        if page != self.page:
            self.page = page
            self.note("切换页面")
        if busy and self.busy_since is None:
            self.busy_since = now
            self.note("后台开始")

    def mark(self, event=None):
        self.tick()
        self.note("手动标记")
        self.tip.configure(text="记录写入失败，请检查目录权限" if self.failed else "已标记当前页面和时间")
        self.tip.place(relx=.5, rely=.94, anchor="s")
        self.tip.lift()
        if self.tip_id:
            self.app.root.after_cancel(self.tip_id)
        self.tip_id = self.app.root.after(1200, self.hide_tip)
        return "break"

    def hide_tip(self):
        self.tip.place_forget()
        self.tip_id = None

    def close(self):
        for timer in (self.probe_id, self.tip_id):
            if timer:
                self.app.root.after_cancel(timer)
        self.probe_id = self.tip_id = None
        self._gap(monotonic())
        self.note("退出")
