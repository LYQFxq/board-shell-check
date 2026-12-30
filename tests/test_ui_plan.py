"""Drive the real desktop controls and check that comparisons follow their snapshot."""
from pathlib import Path
import tkinter as tk
from tempfile import TemporaryDirectory
import time
import unittest

from board_shell.ui import App
from board_shell.ui_landing import show_home

ROOT = Path(__file__).resolve().parents[1]


class JointUI(unittest.TestCase):
    def setUp(self):
        self.errors = []
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.attributes("-alpha", 0.)
        self.root.report_callback_exception = lambda k, e, tb: self.errors.append(e)
        self.app = App(self.root, ROOT)
        self.addCleanup(self.finish)
        show_home(self.app)
        self.root.geometry("1180x710+1+1")
        self.root.deiconify()
        self.root.update()

    def finish(self):
        self.app.close()
        self.assertFalse(self.errors)

    def wait(self, cond):
        end = time.monotonic() + 16
        while time.monotonic() < end:
            self.root.update()
            self.assertFalse(self.errors)
            if cond():
                return
            time.sleep(.006)
        self.fail("未按时更新")

    def load(self):
        self.assertEqual(self.app.quick_tools[4].cget("text"), "方案对比")
        self.app.quick_tools[4].invoke()
        self.root.update()
        pg = self.app.quick_page
        self.assertEqual(pg.tab, 4)
        self.assertIn("disabled", pg.export_btn.state())
        pg.demo_btn.invoke()
        self.wait(lambda: pg.plan.result is not None)
        return pg, pg.plan

    def test_verifiable_export_after_preview_does_not_replace_open_inputs(self):
        from board_shell.plan_pack import replay_plan
        pg, pane = self.load()
        original = pg.job()
        self.assertEqual(len(pane.grid.get_children()), 3)
        self.assertEqual(pane.goal, "margin")
        self.assertEqual(pane.result["status"], "trial_only")
        pane.grid.selection_set("cooling")
        self.wait(lambda: pane.goal == "cooling")
        self.assertIn("16", pane.detail.cget("text"))
        with TemporaryDirectory() as d:
            pg.export(Path(d))
            self.wait(lambda: not pg.busy)
            self.assertEqual(pg.last.name, "方案对比.html")
            self.assertEqual(replay_plan(pg.last.parent)["selected"], "cooling")
            self.assertNotIn("disabled", pg.open_btn.state())
            pane.grid.selection_set("minimal")
            self.wait(lambda: pane.goal == "minimal")
            self.assertIsNone(pg.last)
            self.assertEqual(original, pg.job())
            self.assertIn("disabled", pg.open_btn.state())

    def test_camera_conventions_and_stale_data_under_rapid_edits(self):
        pg, pane = self.load()
        view = pane.view
        c = view.canvas
        self.wait(lambda: bool(c.find_withtag("travel")))
        original = pg.job()
        for key in ("plane", "orbit", "section"):
            view.tabs[key].invoke()
            self.wait(lambda: view.timer is None)
            view.full.invoke()
            self.wait(lambda: view.timer is None)
            self.assertEqual(view.zoom, 1.)
            self.assertTrue(c.find_withtag("top" if key == "section" else "support"))
            for _ in range(15):
                c.event_generate("<MouseWheel>", x=184, y=115, delta=-120 if key=="orbit" else 120)
                self.assertGreater(view.zoom, 1.)
                c.event_generate("<MouseWheel>", x=184, y=115, delta=120 if key=="orbit" else -120)
            self.assertAlmostEqual(view.zoom, 1.)
            self.assertAlmostEqual(view.navigation.offset[0], 0.)
            self.assertAlmostEqual(view.navigation.offset[1], 0.)
            c.event_generate("<ButtonPress-2>", x=166, y=105)
            c.event_generate("<B2-Motion>", x=197, y=127)
            c.event_generate("<ButtonRelease-2>", x=197, y=127)
            if key == "orbit":
                self.assertNotEqual(view.yaw, 20.)
                self.assertAlmostEqual(view.navigation.offset[0], 0.)
                self.assertAlmostEqual(view.navigation.offset[1], 0.)
            else:
                self.assertAlmostEqual(view.navigation.offset[0], 31.)
                self.assertAlmostEqual(view.navigation.offset[1], 22.)
            view.full.invoke()
            self.assertEqual(view.navigation.offset, (0., 0.))
        self.assertEqual(original, pg.job())
        for _ in range(4):
            pane.lengths[0].set("1")
            self.assertIsNone(pane.result)
            self.assertIn("disabled", pg.export_btn.state())
            pane.lengths[0].set("4")
        self.wait(lambda: pane.result is not None)
        self.assertEqual(pane.result["positions"]["tested"], 81)
        pane.sealed.set(True)
        self.wait(lambda: pane.result is not None)
        self.assertEqual(pane.result["status"], "measure")
        self.assertEqual(pg.export_btn.cget("text"), "导出报告")
        pane.sealed.set(False)
        pg.cal.heat.vars["watts"].set("36")
        self.wait(lambda: pane.result is not None)
        self.assertEqual(pane.result["status"], "blocked")
        self.assertIn("4.725", pane.air.cget("text"))
        pane.lengths[0].set("-1")
        self.wait(lambda: pane.timer is None and not pane.running)
        self.assertIsNone(pane.result)
        self.assertIn("disabled", pg.export_btn.state())
        pg.tabs[1].invoke()
        pg.tabs[0].invoke()
        pg.tabs[4].invoke()
        self.wait(lambda: pane.timer is None and not pane.running)
        self.assertIsNone(pane.result)
        self.assertIn("disabled", pg.export_btn.state())

    def test_wrong_distance_keeps_the_board_but_cannot_export_old_choices(self):
        from board_shell.ui_theme import RED
        pg, pane = self.load()
        v = pane.view
        self.wait(lambda: v.timer is None)
        c = v.canvas
        def red_marks():
            return [t for t in c.find_withtag("mark") if c.itemcget(t, "fill") == RED]
        self.assertFalse(red_marks())
        v.toggle.invoke()
        self.wait(lambda: v.timer is None)
        self.assertTrue(red_marks())
        self.assertIn("JP2.2", v.hint.cget("text"))
        self.assertIn("-2.033", v.hint.cget("text"))
        pane.grid.selection_set("minimal")
        self.wait(lambda: pane.goal == "minimal" and v.timer is None)
        self.assertFalse(v.before)
        self.assertTrue(c.find_withtag("travel"))
        self.assertIn("2.25", v.hint.cget("text"))
        pane.lengths[0].set("oops")
        self.wait(lambda: not pane.timer and not pane.running and not v.timer)
        self.assertTrue(c.find_withtag("profile"))
        self.assertFalse(c.find_withtag("travel"))
        self.assertFalse(pane.grid.get_children())
        self.assertIsNone(pane.result)
        self.assertIn("disabled", pg.export_btn.state())
        self.assertIn("行程", pane.advice.cget("text"))
        pane.lengths[0].set("4")
        self.wait(lambda: pane.result and not v.timer)
        self.assertTrue(c.find_withtag("travel"))

    def test_failing_read_and_startup_release_input_and_allow_recovery(self):
        from unittest.mock import patch
        pg, pane = self.load()
        orig = pg.job()
        with TemporaryDirectory() as d:
            with patch("board_shell.ui_precheck.Thread.start", side_effect=RuntimeError):
                pg.export(Path(d))
                self.wait(lambda: not pg.busy)
                self.assertIsNone(self.root.grab_current())
                self.assertIsNone(pg.last)
                self.assertIn("未启动", pg.status.cget("text"))
            pg.open_record(Path(d)/"gone.json")
            self.wait(lambda: not pg.busy)
            self.assertTrue(pg.stale)
            self.assertIsNone(pane.result)
            self.assertIn("disabled", pg.export_btn.state())
            pg.recover_btn.invoke()
            self.wait(lambda: pane.result is not None)
            self.assertEqual(orig, pg.job())
            pg.export(Path(d))
            self.wait(lambda: not pg.busy)
            self.assertTrue(pg.last.is_file())

    def test_outdated_worker_never_wins_over_reopen_or_an_edit(self):
        from threading import Event
        from unittest.mock import patch
        from board_shell.assembly_choices import demo_job, plan_job
        from board_shell.reuse_sheet import job_bytes
        pg, pane = self.load()
        entered, release = Event(), Event()
        calls = []
        def gated(*a, **kw):
            calls.append(a[0].thermal["watts"])
            if len(calls) == 1:
                entered.set()
                release.wait(5)
            return plan_job(*a, **kw)
        with patch("board_shell.ui_plan.plan_job", side_effect=gated):
            pg.cal.heat.vars["watts"].set("13")
            self.wait(entered.is_set)
            try:
                for watts in ("20", "12", "36"):
                    pg.cal.heat.vars["watts"].set(watts)
                self.wait(lambda: pane.pending)
                self.assertIsNone(pane.result)
                self.assertIn("disabled", pg.export_btn.state())
            finally:
                release.set()
            self.wait(lambda: pane.result and not pane.running)
            self.assertEqual(pane.result["status"], "blocked")
            self.assertEqual(calls, ["13", "36"])
        with TemporaryDirectory() as d:
            doc = Path(d)/"input.json"
            doc.write_bytes(job_bytes(demo_job()[0]))
            pg.open_record(doc)
            self.wait(lambda: not pg.busy and pane.result is not None)
            self.assertFalse(pg.demo_mode)
            self.assertFalse(pane.can_swap.get())
            self.assertEqual([r.get() for r in pane.refs], ["固定", "固定"])
            self.assertEqual(pane.result["positions"]["tested"], 1)
            self.assertEqual(pane.result["status"], "blocked")
            pane.refs[0].set("S2")
            pane.lengths[0].set("4")
            self.wait(lambda: pane.result is not None)
            self.assertEqual(pane.result["status"], "trial_only")
            self.assertFalse(any(c["sink_changed"] for c in pane.result["choices"]))
            self.assertEqual(doc.read_bytes(), job_bytes(demo_job()[0]))

    def test_one_click_focus_frames_the_problem_instead_of_losing_it_in_the_board(self):
        pg, pane = self.load()
        view = pane.view
        c = view.canvas
        view.tabs["orbit"].invoke()
        self.wait(lambda: not view.timer)
        view.locate.invoke()
        self.wait(lambda: not view.timer)
        self.assertEqual(view.mode, "plane")
        self.assertGreater(view.zoom, 1.1)
        box = c.bbox("travel")
        self.assertAlmostEqual((box[0]+box[2])/2, c.winfo_width()/2, delta=5)
        self.assertAlmostEqual((box[1]+box[3])/2, c.winfo_height()/2, delta=5)
        self.assertTrue(any("JP2.2" in c.itemcget(i,"text") for i in c.find_withtag("detail")))
        view.toggle.invoke()
        self.wait(lambda: not view.timer)
        self.assertFalse(c.find_withtag("travel"))
        self.assertTrue(c.find_withtag("detail"))
        for key in ("section", "orbit", "plane"):
            view.tabs[key].invoke()
            self.wait(lambda: not view.timer)
        self.assertGreater(view.zoom, 1.1)
        view.full.invoke()
        self.wait(lambda: not view.timer)
        self.assertEqual(view.zoom, 1.)
        self.assertEqual(view.navigation.offset, (0., 0.))

    def test_full_restores_original_vertices_without_accumulated_roundoff(self):
        pg, pane = self.load()
        v = pane.view
        for mode in ("plane","orbit"):
            v.tabs[mode].invoke()
            v.full.invoke()
            self.wait(lambda: v.timer is None)
            baseline = {tag:v.canvas.coords(tag) for tag in ("profile","bore","support","ref")}
            for factor in (32., .0046875, 6.6, 1.17):
                v.navigation.zoom_at(181, 123, factor)
                self.wait(lambda: v.timer is None)
            v.full.invoke()
            self.wait(lambda: v.timer is None)
            self.assertEqual((v.zoom, v.navigation.offset), (1., (0.,0.)))
            for tag, original in baseline.items():
                self.assertTrue(original)
                self.assertEqual(v.canvas.coords(tag), original, tag)

    def test_dense_hole_layer_tracks_camera_without_covering_references(self):
        from dataclasses import replace
        from board_shell.rear_map import Fixture

        pg, pane = self.load()
        v, job = pane.view, pg.job()
        c = v.canvas
        holes = tuple((8.+11*(i%50), 6.+11*(i//50), 2.6) for i in range(500))
        plate = replace(job.plate, holes=holes, marks=(),
                        outline=((0.,0.),(640.,0.),(640.,530.),(0.,530.)))
        dense = replace(job, plate=plate,
                        spots=(Fixture("S1",110,480,6), Fixture("S2",330,480,8)))

        def render():
            v.request_draw()
            self.wait(lambda: v.timer is None)

        for mode in ("plane","orbit"):
            v.tabs[mode].invoke()
            v.update(dense, None)
            v.full.invoke()
            render()
            self.assertLess(len(c.find_withtag("bore")), 125)
            self.assertGreater(len(c.find_withtag("bore")), 0)
            ids = c.find_withtag("bore")
            self.assertLess(c.find_withtag("profile")[-1], min(ids))
            self.assertLess(max(ids), min(c.find_withtag("ref")))
            first = c.coords(ids[0])
            for _ in range(4):
                for factor in (1.25, .8):
                    v.navigation.zoom_at(92, 121, factor)
                    render()
            self.assertEqual(ids, c.find_withtag("bore"))
            for x,y in zip(first, c.coords(ids[0]), strict=True):
                self.assertAlmostEqual(x, y, places=6)
            v.navigation.restore(32., (42., -23.))
            render()
            self.assertEqual(len(c.find_withtag("bore")), 500)
            self.assertEqual(c.type("bore"), "oval")
            self.assertEqual(v.job.plate.holes, holes)
            v.full.invoke()
            render()
            self.assertLess(len(c.find_withtag("bore")), 125)
            v.tabs["section"].invoke()
            render()
            self.assertFalse(c.find_withtag("bore"))
        v.tabs["plane"].invoke()
        v.update(job, None)
        render()
        self.assertEqual(len(c.find_withtag("bore")), len(job.plate.holes))
        self.assertEqual(c.type("bore"), "oval")

    def test_hole_projection_stays_on_the_board_through_orbit_pan_and_zoom(self):
        import math
        pg, pane = self.load()
        v = pane.view
        c = v.canvas
        for mode in ("plane","orbit"):
            v.tabs[mode].invoke()
            self.wait(lambda: v.timer is None)
            original = c.coords("bore")
            self.assertEqual(c.type("bore"), "oval")
            holes = c.find_withtag("bore")
            self.assertEqual(len(c.find_withtag("bore")), len(pg.plate.holes))
            for direction in (1,-1):
                for _ in range(4):
                    v.navigation.zoom_at(135, 185, 1.1 ** direction)
                    self.wait(lambda: v.timer is None)
                    self.assertEqual(holes, c.find_withtag("bore"))
                    x0,y0,x1,y1 = c.coords("bore")
                    self.assertAlmostEqual((y1-y0)/(x1-x0),
                                           1 if mode=="plane" else abs(math.sin(math.radians(v.pitch))))
                    for p, actual in zip(original, (x0,y0,x1,y1)):
                        self.assertTrue(math.isfinite(actual))
            for a, b in zip(original, c.coords("bore")):
                self.assertAlmostEqual(a,b,places=6)
            v.navigation.restore(1., (24., -18.))
            v.request_draw()
            self.wait(lambda: v.timer is None)
            for j, (a,b) in enumerate(zip(original,c.coords("bore"))):
                self.assertAlmostEqual(b-a,24. if j%2==0 else -18.)

    def test_hidden_rear_does_not_submit_a_second_search_during_plan_export(self):
        from unittest.mock import patch
        with patch("board_shell.ui_rear.Thread") as worker:
            pg, pane = self.load()
            self.assertIsNone(pg.rear.queued)
            self.assertIsNone(pg.rear.in_flight)
            self.assertIsNone(pg.rear.throttle)
            worker.assert_not_called()
            pg.select(0)
            pg.select(4)
            self.wait(lambda: pane.result is not None)
            self.assertIsNone(pg.rear.queued)
            self.assertIsNone(pg.rear.throttle)
            worker.assert_not_called()
        pg.select(0)
        self.wait(lambda: pg.rear.shift is not None)
        self.assertEqual(pg.rear.shift, ("下", 2.25))

    def test_rear_worker_refused_can_be_retried_without_losing_the_post(self):
        from unittest.mock import patch
        self.app.quick_tools[0].invoke()
        pg = self.app.quick_page
        side = pg.rear
        with patch("board_shell.ui_rear.Thread") as worker:
            worker.return_value.start.side_effect = RuntimeError("thread unavailable")
            pg.demo_btn.invoke()
            self.wait(lambda: worker.called)
            self.assertIsNone(side.in_flight)
            self.assertIsNone(side.timer)
            self.assertIsNone(side.queued)
            self.assertIn("未启动", side.apply_info.cget("text"))
            self.assertIn("disabled", side.try_btn.state())
        side.pick(1)
        self.wait(lambda: side.shift is not None)
        self.assertEqual(side.shift, ("下", 2.25))
        self.assertEqual(pg.spots[1].y, 34.)

    def test_keyboard_demo_leaves_focus_on_the_visible_view_and_retains_edit_focus(self):
        self.app.quick_tools[4].invoke()
        self.root.update()
        pane = self.app.quick_page.plan
        view = pane.view
        view.try_btn.focus_set()
        self.assertIs(self.root.focus_lastfor(), view.try_btn)
        view.try_btn.invoke()
        self.wait(lambda: pane.result is not None)
        self.assertFalse(view.try_btn.winfo_ismapped())
        self.assertIs(self.root.focus_lastfor(), view.tabs["plane"])
        self.assertIs(view.tabs["plane"].tk_focusNext(), view.tabs["section"])
        pane.other_entry.focus_set()
        pane.other.set("16.7")
        self.wait(lambda: pane.result is not None)
        self.assertIs(self.root.focus_lastfor(), pane.other_entry)

    def test_first_open_skips_unused_panels_and_keeps_each_once(self):
        from unittest.mock import patch
        from board_shell import ui_plan, ui_reuse
        with patch.object(ui_reuse, "ReusePanel", wraps=ui_reuse.ReusePanel) as reuse, \
             patch.object(ui_reuse, "KitPanel", wraps=ui_reuse.KitPanel) as kit, \
             patch.object(ui_plan, "PlanPanel", wraps=ui_plan.PlanPanel) as plan:
            self.app.quick_tools[0].invoke()
            page = self.app.quick_page
            page.demo_btn.invoke()
            self.root.update()
            first = page.job()
            page.back.invoke()
            self.root.update()
            self.assertEqual([f.call_count for f in (reuse, kit, plan)], [0, 0, 0])
            self.app.quick_tools[4].invoke()
            self.wait(lambda: page.plan.result is not None)
            self.assertEqual([f.call_count for f in (reuse, kit, plan)], [0, 0, 1])
            self.assertEqual([ref.get() for ref in page.plan.refs], ["固定", "固定"])
            for i in (1, 2, 3, 4, 0, 2, 3, 4):
                page.tabs[i].invoke()
                self.root.update()
                self.assertEqual(page.tab, i)
                self.assertEqual(page.job(), first)
            self.assertEqual([f.call_count for f in (reuse, kit, plan)], [1, 1, 1])

    def test_direct_plan_does_not_build_reuse_for_unrelated_edits(self):
        from unittest.mock import patch
        from board_shell import ui_reuse
        with patch.object(ui_reuse, "ReusePanel", wraps=ui_reuse.ReusePanel) as reuse, \
             patch.object(ui_reuse, "KitPanel", wraps=ui_reuse.KitPanel) as kit:
            page, plan = self.load()
            page.cal.heat.vars["watts"].set("36")
            self.assertIsNone(plan.result)
            self.wait(lambda: plan.result is not None)
            self.assertEqual(plan.result["status"], "blocked")
            page.back.invoke()
            self.root.update()
            self.assertFalse(reuse.called or kit.called)

    def test_opening_empty_plan_waits_for_input_before_building_editors(self):
        from unittest.mock import patch
        from board_shell import ui_rear, ui_caliper
        with patch.object(ui_rear, "BoardPanel", wraps=ui_rear.BoardPanel) as rear, \
             patch.object(ui_caliper, "CaliperPanel", wraps=ui_caliper.CaliperPanel) as cal:
            self.app.quick_tools[4].invoke()
            page = self.app.quick_page
            self.root.update()
            self.assertEqual([rear.call_count, cal.call_count], [0, 0])
            self.assertIn("disabled", page.export_btn.state())
            page.shell.set("另一个空壳")
            self.root.update()
            self.assertIn("disabled", page.save_btn.state())
            page.back.invoke()
            self.root.update()
            self.assertEqual([rear.call_count, cal.call_count], [0, 0])
            self.app.quick_tools[1].invoke()
            self.root.update()
            self.assertEqual([rear.call_count, cal.call_count], [0, 1])
            page.tabs[4].invoke()
            page.plan.view.try_btn.invoke()
            self.wait(lambda: page.plan.result is not None)
            self.assertEqual([rear.call_count, cal.call_count], [1, 1])
            self.assertEqual(page.plan.result["status"], "trial_only")
            self.assertEqual(page.job().thermal["watts"], "18")

    def test_hidden_caliper_validates_without_constructing_its_inputs(self):
        from board_shell.core import ValidationError
        pg, plan = self.load()
        job = pg.job()
        self.assertEqual(pg.cal.pair.chosen.height, float(job.installed))
        self.assertFalse(pg.cal.frame.winfo_ismapped())
        self.assertFalse(pg.cal.frame.winfo_children())
        pg.cal.heat.vars["rise"].set("bad")
        self.assertIsNone(plan.result)
        self.assertIn("disabled", pg.export_btn.state())
        with self.assertRaises(ValidationError):
            pg.job()
        pg.cal.heat.vars["rise"].set(job.thermal["rise"])
        pg.cal.vars["head"].set("bad")
        self.assertFalse(pg.cal.valid)
        self.assertFalse(pg.cal.frame.winfo_children())
        pg.put(job)
        self.assertEqual(pg.job(), job)
        pg.tabs[1].invoke()
        self.root.update()
        self.assertEqual(pg.cal.inputs["head"].get(), job.dims["head"])
        pg.cal.cool_btn.invoke()
        self.root.update()
        self.assertTrue(pg.cal.heat.frame.winfo_ismapped())
        self.assertEqual(pg.cal.heat.vars["rise"].get(), job.thermal["rise"])
        self.assertEqual(pg.job(), job)
