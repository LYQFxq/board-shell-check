"""Exercise the public, local controls without a network, API or customer drawing."""
from dataclasses import replace
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import tkinter as tk
import unittest
from unittest.mock import patch

from board_shell.field_check import demo_case, read_case
from board_shell.field_pack import replay
from board_shell.ui import App
from board_shell.ui_landing import show_home


class FieldUI(unittest.TestCase):
    def setUp(self):
        self.errors = []
        hook = patch.object(sys, "unraisablehook", lambda event: self.errors.append(event.exc_value))
        hook.start()
        self.addCleanup(hook.stop)
        self.root = root = tk.Tk()
        root.withdraw()
        root.attributes("-alpha", 0.)
        root.report_callback_exception = lambda k, e, tb: self.errors.append(e)
        self.app = App(root, Path(__file__).resolve().parents[1])
        self.addCleanup(self.finish)
        show_home(self.app)
        root.geometry("1180x710+1+1")
        root.deiconify()
        root.update()
        self.app.quick_tools[4].invoke()
        self.pg = self.app.quick_page
        root.update()

    def finish(self):
        with patch("tkinter.messagebox.askokcancel", return_value=True):
            self.app.close()
        self.assertFalse(self.errors)

    def wait(self, condition):
        end = time.monotonic() + 18
        while time.monotonic() < end:
            self.root.update()
            self.assertFalse(self.errors)
            if not self.pg.busy and condition():
                return
            time.sleep(.005)
        self.fail("未及时更新")

    def enter(self, key="path", demo=True):
        pg = self.pg
        if demo:
            pg.demo_btn.invoke()
            self.wait(lambda: pg.plan.result)
        pg.plan.follow[key].invoke()
        self.wait(lambda: pg.field and pg.field.active == key)
        return pg.field, pg.field.panel

    def test_finished_file_operations_release_both_panels_before_worker_gc(self):
        import gc
        import weakref

        station, pane = self.enter()
        self.wait(lambda: pane.result)
        # If either panel depends on cyclic collection, a later background
        # calculation can become the thread that finalizes its Tk variables.
        enabled = gc.isenabled()
        gc.disable()
        try:
            with TemporaryDirectory() as td:
                root = Path(td)
                station.save(root/"装入.json")
                self.wait(lambda: (root/"装入.json").is_file())
                station.load(root/"装入.json")
                self.wait(lambda: pane.result)
                original = (root/"装入.json").read_bytes()
                station.save(root/"装入.json")
                self.wait(lambda: not self.pg.busy)
                self.assertEqual((root/"装入.json").read_bytes(), original)
                station.export(root)
                self.wait(lambda: pane.last)
                station.tabs["heat"].invoke()
                heat = station.panel
                station.save(root/"温升.csv")
                self.wait(lambda: (root/"温升.csv").is_file())
                station.load(root/"温升.csv")
                self.wait(lambda: heat.result)
                station.export(root)
                self.wait(lambda: heat.last)
                saved = heat.last
                (root/"错表.csv").write_text("unrelated", encoding="utf8")
                station.load(root/"错表.csv")
                self.wait(lambda: not self.pg.busy)
                self.assertEqual(heat.last, saved)
                probes = {name: weakref.ref(item) for name, item in (
                    ("装入", pane), ("温升", heat), ("装入行程", pane.stroke),
                    ("测温读数", heat.cells["A1"]["ambient"]))}
                station.back.invoke()
                del station, pane, heat
                self.root.update()
                self.assertIsNone(self.pg.field)
                self.assertEqual([k for k, r in probes.items() if r() is not None], [])
        finally:
            # Tk objects left by a regression must be collected on this thread.
            if enabled:
                gc.enable()
            gc.collect()

    def test_selected_plan_is_preserved_and_edits_invalidate_the_trial(self):
        station, pane = self.enter()
        original = self.pg.job()
        self.wait(lambda: pane.result)
        self.assertEqual(pane.case.identity, demo_case()[0].identity)
        self.assertTrue(pane.case.sample)
        self.assertEqual(pane.result["before"]["status"], "blocked")
        self.assertAlmostEqual(pane.view.travel, 21)
        self.assertEqual(pane.result["suggested_mm"], 1.9)
        self.assertIn("disabled", pane.adopt_btn.state())
        pane.amount.set("1.8")
        self.assertIsNone(pane.result)
        self.wait(lambda: pane.result)
        self.assertEqual(pane.result["after"]["status"], "blocked")
        pane.amount.set("2")
        self.wait(lambda: pane.result)
        pane.preview.invoke()
        self.assertTrue(pane.view.after)
        self.assertEqual(station.export_btn.cget("text"), "导出原状")
        self.assertNotIn("disabled", pane.adopt_btn.state())
        self.assertEqual(pane.view.scene.boxes[0].dx, 3.2)
        with TemporaryDirectory() as td:
            station.export(Path(td), adopt=True)
            self.wait(lambda: pane.last)
            self.assertEqual(replay(pane.last.parent)["selected_mm"], 2)
            self.assertEqual(read_case((pane.last.parent/"装入输入.json").read_bytes()).scene.boxes[0].dx, 5.2)
            pane.stroke.set("1")
            self.assertIsNone(pane.last)
            self.assertIn("disabled", pane.adopt_btn.state())
            self.wait(lambda: pane.result)
            self.assertIn("stroke", pane.result["before"]["missing"])
            self.assertIn("disabled", pane.adopt_btn.state())
            with patch("tkinter.messagebox.askokcancel", return_value=False):
                self.assertFalse(station.leave())
            pane.amount.set("")
            pane.stroke.set("32")
            self.wait(lambda: pane.result)
            station.save(Path(td)/"装入.json")
            self.wait(lambda: not pane.dirty)
        station.back.invoke()
        self.root.update()
        self.assertIsNone(self.pg.field)
        self.assertEqual(self.pg.tab, 4)
        self.assertEqual(self.pg.job(), original)
        self.assertTrue(self.pg.page.winfo_ismapped())

    def test_lid_example_opens_at_contact_and_keeps_the_two_exports_distinct(self):
        station, pane = self.enter()
        self.wait(lambda: pane.result)
        station.lid_btn.invoke()
        self.wait(lambda: pane.result)
        self.assertTrue(pane.case.sample)
        self.assertEqual(pane.view.stage, "lid")
        self.assertAlmostEqual(pane.view.travel, 25.698)
        self.assertTrue(pane.result["before"]["final_clear"])
        self.assertEqual(pane.result["suggested_mm"], 2.7)
        pane.preview.invoke()
        self.assertTrue(pane.can_adopt())
        self.assertEqual(station.export_btn.cget("text"), "导出原状")
        station.tabs["heat"].invoke()
        self.assertFalse(station.lid_btn.winfo_manager())
        self.assertEqual(station.export_btn.cget("text"), "导出报告")
        station.tabs["path"].invoke()
        self.assertEqual(station.export_btn.cget("text"), "导出原状")
        with TemporaryDirectory() as td:
            station.export(Path(td))
            self.wait(lambda: pane.last)
            self.assertFalse((pane.last.parent/"局部退让.dxf").exists())
            self.assertFalse((pane.last.parent/"试改输入.json").exists())
        pane.preview.invoke()
        self.assertEqual(station.export_btn.cget("text"), "导出报告")
        station.demo_btn.invoke()
        self.wait(lambda: pane.result)
        self.assertEqual(pane.view.stage, "board")
        self.assertAlmostEqual(pane.view.travel, 21.)

    def fill_form(self, action, values, invalid=None):
        from board_shell.ui_obstacle_form import Form
        done = []
        def edit():
            window = next((w for w in self.root.winfo_children() if isinstance(w, Form)), None)
            if not window:
                self.errors.append(AssertionError("没有打开输入窗口"))
                return
            try:
                for key, value in values.items():
                    window.inputs[key].set(value)
                if invalid:
                    key, value = invalid
                    prev = window.inputs[key].get()
                    window.inputs[key].set(value)
                    window.ok()
                    self.assertTrue(window.error.cget("text"))
                    window.inputs[key].set(prev)
                window.ok()
                self.assertEqual(window.inputs, {})
                done.append(True)
            except Exception as e:
                self.errors.append(e)
            finally:
                if window.winfo_exists():
                    window.cancel()
        self.root.after(90, edit)
        action.invoke()
        self.assertFalse(self.errors)
        self.assertEqual(done, [True])

    def test_caliper_input_edit_relock_and_reread(self):
        station, pane = self.enter(demo=False)
        self.assertFalse(pane.ready())
        self.fill_form(station.new_btn, dict(title="试盒", width="66", depth="56", height="6",
                       thickness="1.6", inner="27.3", clearance="0.7"), ("height", "0"))
        self.wait(lambda: pane.result)
        self.assertEqual(pane.result["before"]["status"], "pending")
        self.assertFalse(pane.case.sample)
        self.fill_form(pane.add, dict(name="左筋", group="壳内固定件", x="-4", y="10", z="15",
                       dx="5.2", dy="6", dz="2", source="手量"), ("dx", "-1"))
        self.wait(lambda: pane.result)
        self.assertEqual(pane.result["before"]["status"], "blocked")
        for v in pane.checks.values():
            v.set(True)
        self.wait(lambda: pane.result)
        self.fill_form(pane.allow, dict(face="X 大端", keep="3", maximum="2.5"), ("keep", "7"))
        self.wait(lambda: pane.result)
        self.assertEqual(pane.result["suggested_mm"], 1.9)
        self.fill_form(pane.edit, dict(dx="5.1"))
        self.wait(lambda: pane.result)
        self.assertIsNone(pane.case.limit)
        self.assertFalse(pane.checks["fixed"].get())
        self.assertIsNone(pane.result["after"])
        with TemporaryDirectory() as td:
            path = Path(td)/"记录.json"
            station.save(path)
            self.wait(lambda: not pane.dirty)
            station.demo_btn.invoke()
            self.wait(lambda: pane.result and pane.case.sample)
            station.load(path)
            self.wait(lambda: pane.result and not pane.case.sample)
            self.assertEqual(pane.case.scene.boxes[0].dx, 5.1)
            with patch("tkinter.messagebox.askokcancel", return_value=True):
                pane.remove.invoke()
            self.wait(lambda: pane.result)
            self.assertEqual(pane.case.scene.boxes, ())
            self.assertEqual(pane.result["before"]["status"], "pending")
            self.assertEqual(read_case(path.read_bytes()).scene.boxes[0].dx, 5.1)

    def test_real_blank_then_explicit_example_and_return_requires_confirmation(self):
        station, pane = self.enter("heat")
        self.wait(lambda: pane.result)
        self.assertEqual(pane.result["status"], "pending")
        self.assertFalse(pane.result["sample"])
        self.assertTrue(all(v["ambient"].get()=="" for v in pane.cells.values()))
        original = pane.expected
        station.demo_btn.invoke()
        self.wait(lambda: pane.result)
        self.assertEqual(pane.result["surface"]["mean_delta_k"], -6)
        self.assertIn("B2", pane.result["air"]["above_limit"])
        self.assertTrue(pane.result["sample"])
        with TemporaryDirectory() as td:
            root = Path(td)
            station.export(root)
            self.wait(lambda: pane.last)
            saved = pane.last.parent
            self.assertEqual(replay(saved)["status"], "compared")
            pane.cells["B2"]["power"].set("17")
            self.assertIsNone(pane.last)
            self.assertFalse(pane.confirmed.get())
            self.assertIsNone(pane.result)
            pane.confirmed.set(True)
            self.wait(lambda: pane.result)
            self.assertEqual(pane.result["status"], "recheck")
            self.assertIsNone(pane.result["surface"])
            self.assertIn("B2", pane.result["reasons"][0])
            station.tabs["path"].invoke()
            self.wait(lambda: station.panel.result)
            station.tabs["heat"].invoke()
            self.assertIs(station.panel, pane)
            self.assertEqual(pane.cells["B2"]["power"].get(), "17")
            with patch("tkinter.messagebox.askokcancel", return_value=True):
                station.load(saved/"温升记录.csv")
            self.wait(lambda: pane.result and not pane.confirmed.get())
            self.assertEqual(pane.result["status"], "pending")
            self.assertTrue(pane.result["sample"])
            pane.confirmed.set(True)
            self.wait(lambda: pane.result)
            self.assertEqual(pane.result["status"], "compared")
            with patch("tkinter.messagebox.askokcancel", return_value=True):
                station.new_btn.invoke()
            self.wait(lambda: pane.result)
            self.assertFalse(pane.result["sample"])
            self.assertNotEqual(pane.protocol.identity, original.identity)
            self.assertIsNone(pane.expected)
            self.assertFalse(pane.cells["B2"]["surface"].get())

    def test_empty_sheet_groups_prompts_and_uses_the_original_field_targets(self):
        station, pane = self.enter("heat", demo=False)
        self.wait(pane.ready)
        self.assertIn(pane.reasons.size(), (3, 4))
        self.assertGreater(len(pane.result["reasons"]), pane.reasons.size())
        self.assertFalse(pane.jump_error.winfo_manager())
        pane.reasons.selection_set(1)
        entry = pane.entries["A1"]["condition"]
        with patch.object(entry, "focus_set") as focus:
            pane.locate()
            focus.assert_called_once()
        pane.cells["A1"]["ambient"].set("23")
        self.wait(pane.ready)
        pending = [r for r in pane.result["reasons"] if "未确认稳定" in r]
        self.assertEqual(len(pending), 6)
        shown = pane.reasons.get(0, "end")
        self.assertEqual(sum("未确认稳定" in s for s in shown), 1)
        index = next(i for i, text in enumerate(shown) if "未确认稳定" in text)
        self.assertIs(pane.target(pane.reason_keys[index]), pane.entries["A1"]["stable"])

    def test_invalid_reading_has_one_explanation_and_a_jump_across_tabs(self):
        station, pane = self.enter("heat", demo=False)
        station.demo_btn.invoke()
        self.wait(pane.ready)
        pane.cells["B2"]["power"].set("abc")
        self.wait(lambda: not pane.timer)
        self.assertFalse(pane.ready())
        self.assertIn("B2", pane.caution.cget("text"))
        self.assertIn("发热", pane.caution.cget("text"))
        self.assertFalse(pane.reasons.winfo_ismapped())
        self.assertTrue(pane.jump_error.winfo_ismapped())
        self.assertNotIn(pane.caution.cget("text"), pane.message[0])
        self.assertTrue(station.save_btn.instate(["disabled"]))
        self.assertTrue(station.export_btn.instate(["disabled"]))
        pane.pages["mech"].invoke()
        entry = pane.entries["B2"]["power"]
        with patch.object(entry, "focus_set") as focus:
            pane.jump_error.invoke()
            focus.assert_called_once()
        self.assertEqual(pane.mode, "temp")
        self.assertTrue(entry.instate(["invalid"]))
        with patch("tkinter.messagebox.askokcancel", return_value=False) as confirm:
            station.back.invoke()
        self.assertIn("放弃", confirm.call_args.args[0])
        self.assertIn("温升", confirm.call_args.args[1])
        self.assertEqual(confirm.call_args.kwargs["default"], "cancel")
        self.assertIs(station.panel, pane)
        self.assertEqual(entry.get(), "abc")
        pane.cells["B2"]["power"].set("18")
        self.wait(pane.ready)
        self.assertFalse(entry.instate(["invalid"]))
        self.assertFalse(pane.jump_error.winfo_manager())
        self.assertFalse(pane.confirmed.get())
        self.assertTrue(station.save_btn.instate(["!disabled"]))
        pane.confirmed.set(True)
        self.wait(pane.ready)
        self.assertEqual(pane.result["status"], "compared")
        self.assertIn("B2", pane.result["air"]["above_limit"])

    def test_same_name_keeps_file_and_unsaved_input_until_new_destination(self):
        station, pane = self.enter("heat", demo=False)
        pane.cells["A1"]["ambient"].set("22")
        self.wait(pane.ready)
        with TemporaryDirectory() as td:
            existing, new = Path(td)/"旧记录.csv", Path(td)/"另存.csv"
            existing.write_bytes(b"original")
            with patch("tkinter.filedialog.asksaveasfilename", return_value=str(existing)) as choose:
                station.save_btn.invoke()
            self.wait(lambda: not self.pg.busy)
            self.assertFalse(choose.call_args.kwargs["confirmoverwrite"])
            self.assertEqual(existing.read_bytes(), b"original")
            self.assertTrue(pane.dirty)
            self.assertEqual(pane.cells["A1"]["ambient"].get(), "22")
            self.assertIn("已存在", station.status.cget("text"))
            station.save(new)
            self.wait(lambda: new.exists() and not pane.dirty)
            self.assertEqual(existing.read_bytes(), b"original")
            self.assertTrue(new.stat().st_size)

    def test_fill_only_shared_blanks_and_preserve_failed_assembly_fields(self):
        station, pane = self.enter("heat", demo=False)
        self.assertIsNone(pane.expected)
        pane.cells["A1"]["point"].set("外壳左上")
        pane.cells["A1"]["power"].set("18")
        pane.cells["B1"]["power"].set("17")
        pane.cells["A1"]["ambient"].set("25")
        pane.cells["A1"]["stable"].set("是")
        pane.copy_btn.invoke()
        self.assertEqual(pane.cells["B3"]["point"].get(), "外壳左上")
        self.assertEqual(pane.cells["B1"]["power"].get(), "17")
        self.assertEqual(pane.cells["B3"]["power"].get(), "18")
        self.assertFalse(pane.cells["A3"]["ambient"].get())
        self.assertFalse(pane.cells["A3"]["stable"].get())
        with patch("tkinter.messagebox.askokcancel", return_value=True):
            station.demo_btn.invoke()
        self.wait(lambda: pane.result)
        pane.cells["B3"]["aligned"].set("否")
        pane.confirmed.set(True)
        self.wait(lambda: pane.result)
        self.assertEqual(pane.result["status"], "recheck")
        self.assertIn("接口", pane.result["reasons"][0])
        pane.cells["B3"]["surface"].set("abc")
        self.wait(lambda: not pane.timer)
        self.assertFalse(pane.ready())
        self.assertIn("disabled", station.export_btn.state())
        self.assertIn("B3", pane.message[0])

    def test_fast_scrub_and_redraw_keep_one_snapshot_and_inspector_matches_preview(self):
        station, pane = self.enter()
        self.wait(lambda: pane.result)
        view, prior = pane.view, pane.result
        self.assertEqual(view.mode, "xz")
        view.end.invoke()
        self.assertEqual(view.travel, 32)
        view.locate.invoke()
        self.assertEqual(view.travel, 21)
        with patch("board_shell.ui_insertion.evaluate", side_effect=AssertionError("不应重算")):
            for i in range(40):
                view.seek(i*.7)
                view.select(("orbit", "yz", "xz")[i%3])
                view.navigation.zoom_at(150,180,1.01)
                self.root.update()
            self.assertIs(pane.result, prior)
            view.phase("lid")
            view.seek(11.25)
            pane.preview.invoke()
            self.assertEqual(view.stage,"lid")
            self.assertEqual(view.travel,11.25)
            self.assertIn("3.3", pane.grid.set("0","size"))
            self.assertIn("5.2", pane.grant.cget("text"))
            self.assertIn("3.3", pane.grant.cget("text"))
            pane.preview.invoke()
            self.assertIn("5.2", pane.grid.set("0","size"))
        for value in ("1.9","1.2","3","2.0","1.8","1.9","2"):
            pane.amount.set(value)
            self.root.update()
        self.wait(lambda:pane.result)
        self.assertEqual(pane.result["selected_mm"], 2)
        self.assertFalse(view.after)
        station.tabs["heat"].invoke()
        therm = station.panel
        self.assertEqual(therm.protocol.identity, pane.case.identity)
        therm.cells["A1"]["surface"].set("38")
        station.tabs["path"].invoke()
        self.assertTrue(pane.ready())
        with patch("tkinter.messagebox.askokcancel", return_value=False):
            self.assertFalse(station.leave())
        station.tabs["heat"].invoke()
        self.assertEqual(therm.cells["A1"]["surface"].get(),"38")

    def test_focus_the_pair_keeps_its_location_when_preview_changes(self):
        station, pane = self.enter()
        self.wait(lambda: pane.result and not pane.view.timer)
        view = pane.view
        self.assertTrue(view.canvas.find_withtag("target"))
        for key in ("xz", "yz", "orbit"):
            view.select(key)
            view.local.invoke()
            self.wait(lambda: not view.timer)
            self.assertGreater(view.zoom, 1.)
            transform = view.zoom, view.navigation.offset
            pane.preview.invoke()
            self.wait(lambda: not view.timer)
            self.assertEqual(transform, (view.zoom,view.navigation.offset))
            self.assertTrue(view.canvas.find_withtag("cut"))
            pane.preview.invoke()
            view.full.invoke()
            self.wait(lambda: not view.timer)
            self.assertEqual(view.zoom, 1)
            self.assertEqual(view.navigation.offset, (0.,0.))
        view.end.invoke()
        self.wait(lambda: not view.timer)
        self.assertFalse(view.canvas.find_withtag("target"))

    def test_tab_stacking_keeps_table_focus_out_of_inactive_sheets(self):
        station, path = self.enter()
        self.wait(lambda: path.result)
        station.tabs["heat"].invoke()
        heat = station.panel
        self.wait(lambda: heat.result)
        for key in ("path","heat")*4:
            station.tabs[key].invoke()
            self.root.update()
            off = heat if key=="path" else path
            cur = station.panel
            self.assertTrue(off.frame.winfo_ismapped())
            pos = cur.frame.winfo_rootx()+20, cur.frame.winfo_rooty()+20
            visible = self.root.winfo_containing(*pos)
            if visible:
                self.assertTrue(str(visible).startswith(str(cur.frame)))
            start = station.tabs[key]
            visit = start
            seen = set()
            for _ in range(175):
                visit = visit.tk_focusNext()
                name = str(visit)
                if visit is start or name in seen:
                    break
                self.assertFalse(name.startswith(str(off.frame)+"."))
                seen.add(name)
            self.assertTrue(any(n.startswith(str(cur.frame)+".") for n in seen))
