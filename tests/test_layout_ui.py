"""Withdrawn Windows controls. No screenshots or live desktop acceptance implied."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import tkinter as tk
import unittest

from board_shell.module_store import Shelf
from board_shell.module_import import inspect_module
from board_shell.ui import App

ROOT=Path(__file__).resolve().parents[1]
SAMPLES=ROOT/"samples/layout"


class LayoutControls(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name)
        old=os.environ.get("BOARDSHELL_LIBRARY")
        os.environ["BOARDSHELL_LIBRARY"]=str(self.folder/"库")
        def restore():
            if old is None:
                os.environ.pop("BOARDSHELL_LIBRARY",None)
            else:
                os.environ["BOARDSHELL_LIBRARY"]=old
        self.addCleanup(restore)
        try:
            self.root=tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.root.withdraw()
        self.app=App(self.root,ROOT)
        self.addCleanup(self.app.close)
        self.addCleanup(self.root.update_idletasks)

    def wait(self,w):
        end=time.monotonic()+30
        while w.busy and time.monotonic()<end:
            self.root.update()
            time.sleep(.008)
        self.assertFalse(w.busy)
        self.root.update()

    def test_opening_a_large_sample_yields_to_tk_before_the_controls_are_ready(self):
        from board_shell.ui_layout import open_layout
        from types import SimpleNamespace
        observations=[]
        def during_open():
            w=self.app.layout_page
            observations.append((w.busy,len(self.root.winfo_children()),w.scene is None,
                                 self.app._page_shortcut(SimpleNamespace(keysym="Return")),
                                 w.status.get()))
        self.root.after(0,during_open)
        w=open_layout(self.app,sample="thermal")
        self.assertIs(open_layout(self.app),w)
        self.wait(w)
        self.assertEqual(len(observations),1)
        busy,children,pending,event,message=observations[0]
        self.assertTrue(busy and pending and children)
        self.assertEqual(event,"break")
        self.assertIn("准备",message)
        self.assertEqual(w.notebook.select(),str(w.air))
        self.assertIsNotNone(w.report,w.status.get())
        self.assertTrue(w.close())
        self.assertIsNone(self.app.layout_page)

    def test_close_immediately_detaches_controls_and_allows_reentry_without_an_idle(self):
        from board_shell.ui_layout import open_layout
        errors=[]
        self.root.report_callback_exception=lambda kind,e,tb:errors.append(e)
        old=open_layout(self.app,sample="thermal")
        self.wait(old)
        old.switch_view()
        self.assertTrue(old.close())
        self.assertFalse(old.page.winfo_exists())
        self.assertFalse(old.page.children)
        self.assertFalse(old.v["watts"].trace_info())
        self.assertFalse(old.query.trace_info())
        other=open_layout(self.app,sample="lid")
        old.v["watts"].set("299")
        self.wait(other)
        self.assertNotEqual(other.v["watts"].get(),"299")
        self.assertFalse(other.dirty)
        self.assertTrue(other.close())
        self.root.update()
        self.assertFalse(errors)

    def test_user_can_mark_lens_and_four_bolts_without_editing_a_file(self):
        from board_shell.ui_module_editor import Editor
        shelf=Shelf(SAMPLES/"modules.json")
        saved=[]
        e=Editor(self.root,self.app._px,shelf,saved.append,lambda:None)
        e.load_scan(inspect_module(SAMPLES/"camera-44.stl"))
        e.vars["id"].set("MYCAM44")
        e.vars["name"].set("偏心镜头")
        e.vars["kind"].set("摄像头")
        e.save_button.invoke()
        self.assertEqual(saved,[])
        self.assertIn("待确认",e.status.get())
        e.all_holes.invoke()
        e.table.selection_set("2")
        e.to_window.invoke()
        e.save_button.invoke()
        self.assertEqual(saved,["MYCAM44"],e.status.get())
        p=Shelf(SAMPLES/"modules.json").all["MYCAM44"]
        self.assertEqual(p["cuts"],[[3,0,12]])
        self.assertEqual(len(p["holes"]),4)
        e.frame.destroy()

    def test_corners_and_revision_update_the_saved_part(self):
        from board_shell.ui_module_editor import Editor
        shelf=Shelf(SAMPLES/"modules.json")
        saved=[]
        e=Editor(self.root,self.app._px,shelf,saved.append,lambda:None)
        e.vars["id"].set("MC01")
        e.vars["name"].set("自建模组")
        e.array_button.invoke()
        e.save_button.invoke()
        self.assertEqual(saved,["MC01"],e.status.get())
        part=shelf.all["MC01"]
        self.assertEqual(len(part["holes"]),4)
        e.frame.destroy()
        other=Editor(self.root,self.app._px,shelf,saved.append,lambda:None,part,True)
        other.vars["d"].set("18")
        other.save_button.invoke()
        self.assertEqual(Shelf(SAMPLES/"modules.json").all["MC01"]["size"],[40,40,18])
        other.frame.destroy()

    def test_workbench_to_two_boards_to_auto_and_export_and_undo(self):
        from board_shell.ui_layout import open_layout
        from board_shell.layout_export import replay_bundle
        w=open_layout(self.app)
        self.wait(w)
        self.assertEqual(w.scene["kind"],"dual",w.status.get())
        self.assertFalse(w.report["passed"])
        self.assertEqual(w.rows[0]["id"],"FAN1")
        w.solve_button.invoke()
        self.wait(w)
        self.assertEqual(len(w.options),3,w.status.get())
        self.assertTrue(w.report["passed"])
        self.assertEqual(len(w.report["changes"]),5)
        w.pick(1)
        self.assertEqual(w.rows,w.options[1]["placements"])
        w.export_to(self.folder/"能复验",["panel","frame"])
        self.wait(w)
        self.assertTrue(replay_bundle(self.folder/"能复验",SAMPLES/"dual")["passed"])
        w.undo()
        self.assertFalse(w.report["passed"])
        self.assertFalse(w.options)
        w.close()
        self.assertIsNone(self.app.layout_page)

    def test_thermal_edit_keeps_geometry_and_invalidates_incomplete_readouts(self):
        from board_shell.ui_layout import open_layout
        from board_shell.layout_export import replay_bundle
        w=open_layout(self.app)
        self.wait(w)
        w.examples.invoke("散热案例")
        self.wait(w)
        self.assertIn("AFB0412VA",w.pick_part.get())
        self.assertEqual(w.notebook.select(),str(w.air))
        w.solve_button.invoke()
        self.wait(w)
        self.assertEqual(len(w.options),3,w.status.get())
        w.opt_buttons[2].invoke()
        self.assertIn("0.25",w.choice_label.get())
        w.switch_view()
        w.yaw,w.iso_zoom=120,1.2
        w.thermal_button.invoke()
        e=w.editor
        self.assertEqual(e.result["status"],"short")
        self.assertEqual(e.cap,2640)
        e.values["watts_b"].set("nan")
        self.assertFalse(e.result)
        self.assertTrue(e.save_button.instate(["disabled"]))
        self.assertFalse(e.cards[0][0].cget("text"))
        e.values["watts_b"].set("16.8")
        e.values["area_mm2"].set("2700")
        self.assertEqual(e.result["status"],"opening")
        self.assertTrue(e.save_button.instate(["disabled"]))
        e.cap_button.invoke()
        self.assertEqual(float(e.values["area_mm2"].get()),2640.)
        e.size_button.invoke()
        self.assertEqual(e.values["area_mm2"].get(),"2383")
        self.assertEqual(e.result["status"],"border")
        e.variant_buttons["150"].invoke()
        self.assertEqual(e.result["settings"]["media"],"150")
        self.assertEqual(e.result["settings"]["area_mm2"],2383)
        e.variant_buttons["350"].invoke()
        e.values["factor"].set("1.5")
        self.assertEqual(e.result["status"],"short")
        e.save_button.invoke()
        self.assertIsNone(w.editor)
        self.assertEqual(len(w.options),3)
        self.assertEqual((w.yaw,w.iso_zoom),(120,1.2))
        self.assertIn("8.75",w.air_text.get())
        w.opt_buttons[1].invoke()
        self.assertEqual(w.plan["cooling"]["system"]["factor"],1.5)
        w.home_button.invoke()
        self.assertEqual((w.yaw,w.iso_zoom),(32,1.))
        w.v["u"].set("40")
        self.assertNotIn("8.75",w.air_text.get())
        self.assertTrue(w.apply())
        self.assertEqual(w.plan["cooling"]["system"]["area_mm2"],2383)
        w.export_to(self.folder/"热工况")
        self.wait(w)
        self.assertEqual(replay_bundle(self.folder/"热工况",SAMPLES/"dual")["cooling"]["thermal"]["status"],"short")
        w.undo()
        w.undo()
        self.assertEqual(w.plan["cooling"]["system"]["area_mm2"],900)
        w.redo()
        self.assertEqual(w.plan["cooling"]["system"]["area_mm2"],2383)
        w.close()

    def test_speed_warning_and_editor_reopen_do_not_compound_speed_or_reset_the_layout(self):
        from board_shell.ui_layout import open_layout
        w=open_layout(self.app)
        self.wait(w)
        w.examples.invoke("散热案例")
        self.wait(w)
        w.solve_button.invoke()
        self.wait(w)
        w.opt_buttons[2].invoke()
        w.thermal_button.invoke()
        e=w.editor
        e.variant_buttons["150"].invoke()
        for k,v in dict(area_mm2=2400,factor=1.5,loss_pa_b=6).items():
            e.values[k].set(str(v))
        e.chart.winfo_width=lambda:940
        e.chart.winfo_height=lambda:410
        e.plot()
        self.assertEqual(len(e.chart.find_withtag("curve")),2)
        self.assertEqual(len(e.chart.find_withtag("intersection")),1)
        self.assertEqual(len(e.chart.find_withtag("demand")),2)
        self.assertEqual(len(e.chart.find_withtag("actual")),2)
        self.assertEqual(str(e.entries["speed_pct"].cget("justify")),"right")
        self.assertIn("85%",e.verdict.cget("text"))
        e.values["loss_pa_b"].set("9")
        self.assertEqual(len(e.chart.find_withtag("curve")),3)
        self.assertEqual(len(e.chart.find_withtag("intersection")),2)
        e.values["watts_b"].set("75")
        self.assertEqual(len(e.chart.find_withtag("demand")),1)
        self.assertEqual(len(e.chart.find_withtag("off_scale")),1)
        e.values["watts_b"].set("nan")
        for key in ("curve","intersection","actual","demand","off_scale"):
            self.assertFalse(e.chart.find_withtag(key))
        e.values["loss_pa_b"].set("6")
        e.values["watts_b"].set("16.8")
        self.assertIn("93.9%",e.cards[1][2].cget("text"))
        e.values["ambient_c"].set("30.123456789")
        e.save_button.invoke()
        self.assertIn("85% 转速有超温风险",w.air_text.get())
        w.thermal_button.invoke()
        e=w.editor
        self.assertEqual(e.values["ambient_c"].get(),"30.123456789")
        e.values["speed_pct"].set("0")
        self.assertTrue(e.save_button.instate(["disabled"]))
        self.assertFalse(e.cards[1][2].cget("text"))
        e.speed_buttons[85].invoke()
        self.assertIn("15.04 W",e.cards[1][2].cget("text"))
        self.assertIn("8.93",e.cards[1][0].cget("text"))
        e.save_button.invoke()
        self.assertEqual(len(w.options),3)
        self.assertIn("8.93",w.air_text.get())
        w.opt_buttons[1].invoke()
        self.assertEqual(w.plan["cooling"]["system"]["speed_pct"],85)
        w.thermal_button.invoke()
        e=w.editor
        self.assertIn("8.93",e.cards[1][0].cget("text"))
        e.load_curve(SAMPLES/"AFB0412VA.csv")
        self.assertEqual(e.values["speed_pct"].get(),"100")
        self.assertIn("7.46",e.cards[1][0].cget("text"))
        w.cancel_editor()
        self.assertIn("8.93",w.air_text.get())
        w.close()

    def test_fan_pressure_does_not_cross_models_and_cancel_has_no_side_effect(self):
        from board_shell.ui_layout import open_layout
        w=open_layout(self.app)
        self.wait(w)
        w.thermal_button.invoke()
        e=w.editor
        self.assertEqual(e.result["status"],"missing")
        self.assertTrue(e.save_button.instate(["disabled"]))
        e.load_curve(SAMPLES/"AFB0412VA.csv")
        self.assertNotIn("pq",e.part)
        own=self.folder/"测试曲线.csv"
        own.write_text("flow_m3h,pressure_pa\n0,20\n4,12\n8.2,0\n",encoding="utf-8-sig")
        e.load_curve(own)
        self.assertEqual(len(e.part["pq"]),3)
        w.cancel_editor()
        self.assertNotIn("pq",w.parts["F40"])
        w.thermal_button.invoke()
        w.editor.load_curve(own)
        w.editor.save_button.invoke()
        self.assertIn("pq",w.parts["F40"])
        self.assertNotIn("pq",w.shelf.builtin["F40"])
        self.assertNotIn(str(self.folder),w.parts["F40"]["pq_source"])
        w.undo()
        self.assertNotIn("pq",w.parts["F40"])
        w.close()

    def test_from_real_menu_allows_new_part_and_immediate_recheck_on_edit(self):
        self.app.layout_button.invoke()
        w=self.app.layout_page
        self.wait(w)
        from board_shell.layout import manual_scene
        w.load(manual_scene([96,86,36]),None,"空内腔")
        w.new_button.invoke()
        e=w.editor
        e.vars["id"].set("SLOT")
        e.vars["name"].set("试装件")
        e.array_button.invoke()
        e.save_button.invoke()
        self.assertIsNone(w.editor)
        w.add_button.invoke()
        self.assertTrue(w.report["passed"],w.status.get())
        w.freeze()
        w.edit_button.invoke()
        e=w.editor
        e.vars["d"].set("47")
        e.save_button.invoke()
        self.assertFalse(w.report["passed"])
        self.assertEqual(len(w.report["revisions"]),1)
        self.assertEqual(w.parts["SLOT"]["size"][2],47)
        w.undo()
        self.assertTrue(w.report["passed"])
        self.assertEqual(w.parts["SLOT"]["size"][2],10)
        self.assertEqual(w.shelf.all["SLOT"]["size"][2],47)
        self.assertIn("快照",w.details.get())
        w.close()

    def test_live_workflow_link_freezes_both_sources_and_returns_to_joint_page(self):
        from board_shell.ui_cohousing import open_study
        from board_shell.cohousing import load_study,bind_pair
        from test_cohousing_flow import STUDY,boards
        joint=open_study(self.app,visible=False)
        self.assertTrue(joint.layout_button.instate(["disabled"]))
        joint.output_parent=self.folder/"双版"
        a,b,_=boards()
        joint.accept_pair(bind_pair(load_study(STUDY),a,b))
        self.wait(joint)
        self.assertTrue(joint.layout_button.instate(["!disabled"]))
        joint.layout_button.invoke()
        self.wait(joint)
        w=self.app.layout_page
        self.assertIsNotNone(w,joint.status.get())
        self.wait(w)
        self.assertEqual(w.scene["kind"],"dual",w.status.get())
        self.assertEqual(w.scene.proof.path.parent,joint.last)
        self.assertEqual(self.root.state(),"withdrawn")
        self.assertFalse(w.report["passed"])
        w.close()
        self.assertTrue(joint.active)
        joint.close()

    def test_unapplied_feature_is_not_lost_during_save(self):
        from board_shell.ui_module_editor import Editor
        saved=[]
        shelf=Shelf(SAMPLES/"modules.json")
        e=Editor(self.root,self.app._px,shelf,saved.append,lambda:None)
        e.vars["id"].set("BELL")
        e.vars["name"].set("圆孔模组")
        e.value.set("0,0,6")
        e.save_button.invoke()
        self.assertFalse(saved)
        self.assertIn("新增",e.status.get())
        e.add_button.invoke()
        e.save_button.invoke()
        self.assertEqual(saved,["BELL"])
        self.assertEqual(shelf.users["BELL"]["holes"],[[0,0,6]])
        e.frame.destroy()
