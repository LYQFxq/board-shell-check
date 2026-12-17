"""One-part search and fixed-datum inspection for the layout inspector."""
from .design_moves import explore, probe
from .design_review import format_mm
from .layout import FACES, LABELS
from .layout_reuse import LABELS as REUSE, changed_services
from .thermal import FLAGS
from .ui_theme import BLUE, RED, AMBER, MUTED, INK


def _axis(name, axis):
    ranges = [f"{a:g}–{b:g}" if a != b else f"{a:g}" for a, b in axis["bands"]]
    txt = "、".join(ranges[:2]) or "无合格采样点"
    if len(ranges) > 2:
        txt += f" 等 {len(ranges)} 段"
    return f'{name}   {txt}   /   步长 {axis["step"]:g}'


def _shift(item):
    if not item["delta"]:
        return item["note"]
    u, v = item["delta"]
    def signed(value):
        number=format_mm(value)
        return number if number.startswith("-") else "+"+number
    return (f'{item["note"]}  ·  U {signed(u)}   V {signed(v)} mm'
            f'  ·  余量 {signed(item["reserve"])} mm')


def _field(value):
    return "—" if value is None else format_mm(value)


class MoveActions:
    def update_service_changes(self):
        changes=changed_services(self.report or {})
        self.wire_button.state(["!disabled" if changes and not self.dirty else "disabled"])
        if changes and not self.dirty:
            self.wire_button.configure(text=f"接线变化 {len(changes)}")
            if not self.wire_button.winfo_manager():
                self.wire_button.pack(side="right",padx=self.px(2),before=self.reuse_label)
        else:
            self.wire_button.pack_forget()
        self.service_index=-1

    def next_service_change(self):
        items=changed_services(self.report or {})
        if not items or self.dirty or self.busy:
            return
        self.cancel_preview()
        self.service_index=(self.service_index+1)%len(items)
        i=self.service_index
        item=items[i]
        self.show_old.set(True)
        self.focused=""
        self.select_reference(item["id"])
        self.notebook.select(self.inspector)
        self.face.set(FACES[(item["new"] or item["old"])["face"]])
        if self.iso:
            self.switch_view()
        self.paint()
        def desc(part):
            return FACES[part["face"]]+" "+str(len(part["service"]))+" 区" if part else "无此件"
        self.note(f'{i+1}/{len(items)}  {item["id"]} 接线预留   {desc(item["old"])} → {desc(item["new"])}'
                  '   ·   请复核线长和弯曲半径。轴测可看深度。', AMBER)

    def choose_trial_position(self, action):
        """Resolve the dashed position once, before taking a snapshot or changing pages."""
        if not self.proposal:
            return True
        if self.busy or self.editor or self.dirty or self.plan is not self.study_plan:
            return False
        from tkinter import messagebox
        def label(row):
            u, v = row["uv"]
            return f'U {u:g}  V {v:g} mm  ·  {row["turn"]}°'
        target = self.proposal["plan"]
        current = self.selected_row()
        trial = next(r for r in target["placements"] if r["id"] == self.selected)
        answer = messagebox.askyesnocancel(
            "试排尚未应用",
            f'{action}前，要应用 {self.selected} 的试排位置吗？\n\n'
            f'是　应用预览　{label(trial)}\n'
            f'否　保留原位　{label(current)}\n'
            '取消　返回试排，继续比较',
            parent=self.top, default="cancel")
        if answer is None:
            return False
        if answer:
            self.apply_move()
            return self.plan == target and not self.proposal
        self.cancel_preview()
        return True

    def reset_moves(self):
        had_preview=bool(self.proposal)
        self.proposal = self.study = self.study_plan = None
        if had_preview:
            self.review.refresh()
            self.reuse_summary()
        self.move_list.delete(*self.move_list.get_children())
        self.accept_move.state(["disabled"])
        self.dismiss_move.state(["disabled"])
        self.axes_text.set("沿 U 和 V 分别找可用采样点，再搜索二维位置和允许的转角。单位 mm。")
        self.advice.set("选择候选可预览占位和孔窗。点击应用后才改动位置，可撤销。")
        self.move_hint.configure(foreground=MUTED)
        self.canvas.delete("preview")

    def cancel_preview(self):
        if self.busy or not self.proposal:
            return
        self.proposal = None
        self.review.refresh()
        self.reuse_summary()
        self.move_list.selection_remove(*self.move_list.selection())
        self.accept_move.state(["disabled"])
        self.dismiss_move.state(["disabled"])
        self.advice.set("已取消预览，位置未变。再选一行可以恢复预览。")
        self.move_hint.configure(foreground=MUTED)
        self.note("已取消预览，位置未变。")
        self.paint()

    def design_tab_changed(self, event=None):
        if self.notebook.select() != str(self.moves):
            self.cancel_preview()
        self.paint()

    def clip_binding(self):
        row=self.selected_row()
        return self.parts[row["part"]].get("fixed_clip") if row else None

    def enable_moves(self):
        row = self.selected_row()
        locked = bool(row and row["locked"])
        for button in (self.explore_button, self.start_moves):
            button.state(["!disabled" if row and not locked else "disabled"])
        if self.clip_binding():
            self.advice.set("此件已连接机壳线夹。请在走线试验重新计算并导出排布副本。")
        elif locked:
            self.advice.set("此件已锁定。先在位置页取消锁定并应用。")

    def explore(self):
        if self.editor or not self.apply() or not self.selected_row() or not self.guard():
            return
        self.reset_moves()
        key, plan, scene = self.selected, self.plan, self.scene
        self.notebook.select(self.moves)
        self.face.set(FACES[self.selected_row()["face"]])
        if self.iso:
            self.switch_view()
        self.paint()

        def done(result):
            if self.stop.is_set() or self.dirty or self.plan is not plan or self.selected != key:
                return self.warn("试排已取消或输入有变化，请重新试排。")
            if not self.guard():
                return
            self.study_plan, self.study = plan, result
            axes = result["axes"]
            turn=self.selected_row()["turn"]
            strings = [f"固定 {turn}° · 单轴平移 / mm"]
            strings.extend(_axis(k, axes[k]) for k in "UV")
            limits = list(dict.fromkeys(x for a in axes.values() for x in a["limits"]))
            if limits:
                strings.append("受限于 " + "、".join(limits[:3]))
            self.axes_text.set("\n".join(strings))
            summary = f'{key}  ·  试算 {result["tested"]} 次，单轴结果仅代表采样点。'
            if result["coarsened"] or any(a["coarsened"] for a in axes.values()):
                summary += "大范围已调粗网格。"
            if result["vent_sampled"]:
                summary += "风口按 128 点抽样。"
            if not result["offers"]:
                self.advice.set("未找到其他合适位置。可缩小步长、核对中心范围或在位置页允许旋转。")
                self.move_hint.configure(foreground=AMBER)
                return self.note(summary+"原位置保留。", AMBER)
            for j, o in enumerate(result["offers"]):
                margin = o["reserve"]
                pos = " / ".join(f"{d:g}" for d in o["uv"])
                self.move_list.insert("", "end", iid=str(j), values=(o["goal"],pos,f"{margin:.2f}"),
                                      tags=("tight" if margin < .1 else "neutral",))
            self.move_list.selection_set("0")
            self.preview_move()
            self.note(summary+"虚线为预览，保存或导出时可选择要用的位置。", BLUE)
        self.run(lambda: explore(scene, plan, key, self.stop.is_set), done, "正在试排 "+key+"，固定其他元件…")

    def preview_move(self, event=None):
        pick = self.move_list.selection()
        if not self.study or self.busy or not pick or self.dirty or self.plan is not self.study_plan:
            return
        option = self.study["offers"][int(pick[0])]
        self.proposal = probe(self.scene, self.plan, self.selected, option["uv"], option["turn"])
        self.review.refresh()
        self.reuse_summary()
        report = self.proposal["report"]
        near = next(d for d in report["closest"] if d["part"] == self.selected)
        count = len(report["issues"])
        mm = near["reserve"]
        angle = f'{self.selected_row()["turn"]}° → {option["turn"]}°'
        motion = "原地转动" if option["travel"]==0 else f'平移 {format_mm(option["travel"])} mm'
        lines = [f'预览   {angle}  ·  {motion}',
                 f'距 {near["against"]} 余量 {format_mm(mm)} mm' + (" · 到限" if mm < .0005 else ""),
                 f"此件可放，全局仍有 {count} 项冲突" if count else "全局占位无冲突"]
        reuse = report.get("reuse")
        if reuse:
            lines.append("旧壳孔窗" + REUSE[reuse["status"]]+f'，需改 {reuse["blocking"]} 处')
        air = report.get("cooling")
        if air:
            lines.append("投影遮挡  " + "  ".join(f"{k} {v:.1f}%" for k, v in option["coverage"].items()))
            if max(option["coverage"].values()) >= 99.95:
                lines.append("投影全遮挡，需复核风路")
            if option["thermal"]:
                lines.append("风量估算  "+FLAGS[option["thermal"]])
                if air["thermal"].get("slow_risk"):
                    lines.append("85% 转速有超温风险")
            elif air["status"] == "insufficient":
                lines.append("自由风量上限不足")
            else:
                lines.append("工作点和温升待验证")
        self.advice.set("\n".join(lines))
        self.move_hint.configure(foreground=AMBER if count or mm < .1 or air and (
                                 air["obstructions"] or option["thermal"] != "estimate") or
                                 reuse and reuse["status"] not in ("ok","empty") else INK)
        self.accept_move.state(["!disabled"])
        self.dismiss_move.state(["!disabled"])
        self.paint()

    def apply_move(self):
        if self.busy or self.dirty or self.editor or not self.proposal or self.plan is not self.study_plan:
            return
        if not self.guard():
            return
        plan = self.proposal["plan"]
        self.record()
        self.set_plan(plan)
        self.notebook.select(self.inspector)
        self.note(f"只移动了 {self.selected}。已重算机械占位、孔窗及已设置的通风条件，可撤销。", BLUE)

    def switch_results(self):
        if self.dirty or not (self.report or {}).get("reuse"):
            return
        self.show_review = not self.show_review
        self.focused_cut = None
        keep = self.view_face()
        self.refresh_view()
        self.face.set(FACES[keep])
        self.paint()

    def fill_results(self):
        tree = self.results
        tree.delete(*tree.get_children())
        view = (self.report or {}).get("reuse")
        if not view or not view["rows"]:
            self.show_review = False
        self.toggle_review.configure(text="看占位" if self.show_review else "查孔窗")
        self.toggle_review.state(["!disabled" if view and view["rows"] and not self.dirty else "disabled"])
        if self.show_review:
            headers = ("基准 / 现件", "安装面", "结论", "偏心", "余量")
            self.readout = sorted(view["rows"], key=lambda r: ("change","review","ok").index(r["status"]))
            for j, r in enumerate(self.readout):
                mark = r["new"] or r["old"]
                if r["old"] and r["new"] and r["old"] != r["new"]:
                    mark = r["old"]+" → "+r["new"].split("/")[-1]
                values = (mark, FACES[r["face"]], REUSE[r["status"]], _field(r["shift"]), _field(r["reserve"]))
                tree.insert("", "end", iid=str(j), values=values,
                            tags=({"change":"bad","review":"tight","ok":"ok"}[r["status"]],))
        else:
            headers = ("位置 / 问题", "版本", "约束", "实距", "余量")
            issues = self.report["issues"] if self.report else []
            self.readout = issues or (self.report["closest"] if self.report else [])
            for j, r in enumerate(self.readout):
                name = r["feature"]+(" · "+LABELS[r["code"]] if issues else "")
                tree.insert("", "end", iid=str(j), values=(name, r["board"] or "—", r["against"],
                            _field(r["actual"]), _field(r["reserve"])),
                            tags=("bad" if issues else "tight" if r["reserve"] < .1 else "ok",))
        for key, label in zip(tree["columns"], headers):
            tree.heading(key, text=label)

    def locate_cut(self, row):
        self.show_old.set(True)
        self.select_reference(row["part"])
        self.focused_cut = row
        self.face.set(FACES[row["face"]])
        if self.iso:
            self.switch_view()
        self.paint()
        self.note((row["new"] or row["old"])+"   /   "+_shift(row),
                  {"change":RED, "review":AMBER, "ok":INK}[row["status"]])

    def detail_changes(self, key):
        rows = (self.report.get("reuse") or {}).get("rows", [])
        other = [r for r in rows if r["part"] == key and r["status"] != "ok"]
        if other:
            item = min(other, key=lambda i: i["status"] != "change")
            return _shift(item)
        impact = next((x for x in self.report.get("impact", []) if x["part"] == key), None)
        if impact and impact["service_changed"] and impact["current"]:
            x = impact["current"]
            return f'接线预留变化 · 最紧余量 {x["reserve"]:.3f} mm'
        n = sum(r["feature"].split("/")[0] == key for r in self.report["changes"])
        return f"此件相对基准变更 {n} 处孔窗" if self.plan.get("baseline") else "设为旧壳基准后可核对孔窗。"
