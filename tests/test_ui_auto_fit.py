"""Actual Tk events: guided run, linked views and explicit export."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import time
import tkinter as tk
import unittest

from board_shell.ui import App
from board_shell.ui_retrofit import open_retro

ROOT = Path(__file__).resolve().parents[1]


class AutoEditor(unittest.TestCase):
    def setUp(self):
        self.errors = []
        self.root=tk.Tk()
        self.root.withdraw()
        self.root.attributes("-alpha",0.)
        self.root.report_callback_exception=lambda kind,e,tb:self.errors.append(e)
        self.app=App(self.root,ROOT)
        self.root.geometry("1240x790+0+0")
        self.root.deiconify()
        self.addCleanup(self.finish)
        self.root.update()

    def until(self,test,seconds=50):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            self.root.update()
            if test():
                return
            time.sleep(.01)
        self.fail(str(self.errors) or "界面未在限时内完成")

    def finish(self):
        if not self.app._closing:
            self.until(lambda:not self.app.retro_page or not self.app.retro_page.busy)
            self.app.close()
        self.assertFalse(self.errors)

    def ready(self, pg):
        self.until(lambda:not pg.busy and not pg.paint_id)
        self.assertIsNotNone(pg.stock_report,pg.status.cget("text"))

    def test_demo_has_three_different_answers_and_export_follows_selection(self):
        pg=open_retro(self.app,"plans")
        self.ready(pg)
        self.assertEqual(pg.view,"assembly")
        self.assertEqual([x["spacer_mm"] for x in pg.plans],[4.5,4.,5.])
        self.assertTrue(pg.canvas.find_withtag("board-body"))
        self.assertTrue(pg.canvas.find_withtag("cover-contour"))
        self.assertTrue(pg.canvas.find_withtag("sink-body"))
        self.assertEqual(len(pg.plan_buttons),3)
        pg.plan_buttons[2].invoke()
        self.ready(pg)
        self.assertEqual(pg.active_scene["spacer_mm"],5.)
        self.assertAlmostEqual(pg.active_scene["items"][0]["box"][5],5.5)
        pg.show_view("cutaway")
        self.ready(pg)
        self.assertTrue(pg.canvas.find_withtag("cut-plane"))
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)/"手选"
            pg.export_choice(dest)
            self.ready(pg)
            self.assertEqual(pg.last,dest/"试装与复测.html",pg.status.cget("text"))
            self.assertEqual(json.loads((dest/"compare.json").read_text("utf8"))["selected_mm"],5.)
        pg.stock_table.selection_set("0")
        self.ready(pg)
        self.assertEqual(pg.view,"cutaway")
        self.assertTrue(pg.active_scene["blocked"])
        self.assertTrue(pg.choice_button.instate(["disabled"]))
        self.assertIsNone(pg.last)
        pg.vars["sw"].set("19")
        self.assertIsNone(pg.stock_report)
        self.assertIsNone(pg.active_scene)
        self.assertFalse(pg.canvas.find_withtag("board-body"))
        self.assertNotIn("assembly",pg.views)

    def test_issue_and_assembly_spin_zoom_follow_stock_without_reloading(self):
        pg=open_retro(self.app,"plans-b")
        self.ready(pg)
        self.assertEqual(pg.plans[0]["status"],"blocked")
        self.assertEqual(len(pg.active_scene["changes"]),1)
        pg.show_view("before")
        self.ready(pg)
        self.assertTrue(pg.canvas.find_withtag("issue-marker"))
        c=pg.canvas
        self.assertTrue(any("干涉" in c.itemcget(i,"text") or "受阻" in c.itemcget(i,"text")
                            for i in c.find_all() if c.type(i)=="text"))
        c.event_generate("<MouseWheel>",x=130,y=100,delta=-120)
        c.event_generate("<ButtonPress-2>",x=140,y=124)
        c.event_generate("<B2-Motion>",x=187,y=127)
        c.event_generate("<ButtonRelease-2>",x=187,y=127)
        self.ready(pg)
        self.assertGreater(pg.zoom,1.)
        saved = pg.zoom,pg.yaw,pg.pitch,pg.navigation.offset
        pg.show_view("assembly")
        self.ready(pg)
        self.assertEqual(saved,(pg.zoom,pg.yaw,pg.pitch,pg.navigation.offset))
        self.assertTrue(c.find_withtag("changed-zone"))
        pg.stock_table.selection_set("0")
        self.ready(pg)
        self.assertEqual(pg.active_scene["spacer_mm"],2.)
        self.assertTrue(pg.active_scene["blocked"])
        self.assertEqual(saved,(pg.zoom,pg.yaw,pg.pitch,pg.navigation.offset))
        pg.stock_return.invoke()
        self.assertIsNone(pg.stock_panel)
        self.assertNotIn("assembly",pg.views)
        self.assertFalse(c.find_withtag("changed-zone"))

    def test_nominal_section_and_plan_show_the_current_stock_not_a_previous_height(self):
        pg=open_retro(self.app,"plans")
        self.ready(pg)
        def labels():
            return " ".join(pg.canvas.itemcget(k,"text") for k in pg.canvas.find_withtag("view-caption")
                            if pg.canvas.type(k)=="text")
        pg.plan_buttons[2].invoke()
        pg.show_view(None)
        self.ready(pg)
        self.assertIn("5 mm",labels())
        self.assertTrue(pg.canvas.find_withtag("stock-witness"))
        pg.show_view("section")
        self.ready(pg)
        self.assertIn("5 mm",labels())
        self.assertIn("底隙 1.200",labels())
        self.assertNotIn("计入偏差",labels())
        pg.stock_table.selection_set("1")
        self.ready(pg)
        self.assertIn("4 mm",labels())
        self.assertIn("底隙 2.200",labels())
        pg.tabs.select(0)
        self.ready(pg)
        self.assertNotIn("底隙 2.200",labels())
        self.assertFalse(self.errors)

    def test_home_has_one_main_action_and_keeps_advanced_workspace(self):
        from board_shell.ui_landing import show_home
        app=self.app
        show_home(app)
        self.root.update()
        self.assertTrue(app.launch_panel.winfo_ismapped())
        self.assertFalse(app.start_panel.winfo_ismapped())
        self.assertEqual(len(app.module_buttons),8)
        self.assertLessEqual(sum(b.winfo_ismapped() for b in app.module_buttons.values()),1)
        self.assertIsNone(app.result)
        app.workspace_button.invoke()
        self.root.update()
        self.assertTrue(app.start_panel.winfo_ismapped())
        app.launch_button.invoke()
        self.root.update()
        self.assertTrue(app.launch_panel.winfo_ismapped())
        self.assertIsNone(app.project_path)
        app.quick_demo.invoke()
        self.ready(app.retro_page)
        app.retro_page.close()
        self.root.update()
        self.assertTrue(app.launch_panel.winfo_ismapped())

    def test_guided_import_requires_user_data_and_starts_without_choosing_export_directory(self):
        from board_shell.ui_landing import show_home
        from unittest.mock import patch
        app=self.app
        show_home(app)
        app.begin_fit.invoke()
        self.root.update()
        pg=app.retro_page
        dialog=pg.plan_form
        self.assertFalse(pg.busy)
        self.assertFalse(dialog.fields["floor_z"].get())
        self.assertFalse(dialog.fields["power"].get())
        self.assertFalse(dialog.fields["board"].get())
        self.assertFalse(dialog.fields["shell"].get())
        def readable():
            width=dialog.note.winfo_width()
            self.assertGreater(width,200)
            self.assertLessEqual(dialog.note.winfo_pixels(dialog.note.cget("wraplength")),width)
            self.assertGreaterEqual(dialog.note.winfo_height(),dialog.note.winfo_reqheight())
            self.assertTrue(dialog.go.winfo_ismapped())
            self.assertLessEqual(dialog.go.winfo_rooty()+dialog.go.winfo_height(),
                                 dialog.window.winfo_rooty()+dialog.window.winfo_height())
        readable()
        dialog.accept()
        self.root.update()
        self.assertIn("上盖",dialog.note.cget("text"))
        self.assertEqual(dialog.note.cget("text").count("补填"),1)
        self.assertIn("底盖",dialog.note.cget("text"))
        self.assertIn("发热",dialog.note.cget("text"))
        self.assertNotIn("。。",dialog.note.cget("text"))
        readable()
        self.assertFalse(pg.busy)
        folder=ROOT/"samples"/"curved"
        for key,val in dict(board=folder/"jlc-b-registered.json",shell=folder/"dome.stl",
                            floor_z="0",spacers="4 4.5",power="8",rise="12",flow="2.4",
                            hot="C4",max_edits="1").items():
            dialog.fields[key].set(str(val))
        with patch("tkinter.filedialog.askdirectory",side_effect=AssertionError("自动分析不应要求另存")):
            dialog.accept()
            self.ready(pg)
        self.assertIsNone(pg.last)
        self.assertEqual(pg.active_scene["spacer_mm"],4.)
        self.assertEqual(pg.stock_report["parameters"]["max_edits"],1)
        self.assertIsNone(pg.plan_form)
        self.assertEqual(pg.source,("board",folder/"jlc-b-registered.json"))
        pg.auto_btn.invoke()
        self.root.update()
        self.assertEqual(pg.plan_form.fields["spacers"].get(),"4 4.5")
        pg.plan_form.close()
        self.assertEqual(pg.active_scene["spacer_mm"],4.)

    def test_basic_trial_can_locate_issue_in_3d_without_heat_or_stock_data(self):
        pg=open_retro(self.app,"jlc-b")
        self.until(lambda:not pg.busy and not pg.paint_id)
        self.assertIn("assembly",pg.views)
        pg.show_view("before")
        self.until(lambda:not pg.paint_id)
        j2=next(i for i in pg.table.get_children() if pg.table.set(i,"ref")=="J2")
        pg.tabs.select(0)
        pg.table.selection_set(j2)
        self.until(lambda:not pg.paint_id)
        self.assertEqual(pg.fit_focus,"J2")
        self.assertTrue(pg.canvas.find_withtag("issue-marker"))
        pg.link_buttons["assembly"].invoke()
        self.until(lambda:not pg.paint_id)
        self.assertTrue(pg.canvas.find_withtag("changed-zone"))
        self.assertTrue(pg.canvas.find_withtag("board-body"))
        pg.vars["hot"].set("")
        pg.vars["power"].set("")
        pg.vars["flow"].set("")
        pg.run_btn.invoke()
        self.until(lambda:not pg.busy and not pg.paint_id)
        self.assertEqual(pg.view,"assembly")
        self.assertFalse(pg.canvas.find_withtag("free-volume"))

    def test_demo_assumptions_do_not_cross_into_user_inputs(self):
        pg=open_retro(self.app,"plans")
        self.ready(pg)
        pg.auto_btn.invoke()
        dialog=pg.plan_form
        self.assertEqual(dialog.fields["power"].get(),"8")
        dialog.fields["board"].set(str(ROOT/"samples/curved/jlc-b-registered.json"))
        self.root.update()
        for k in ("power","hot","floor_z","flow","sh","spacers","shell"):
            self.assertFalse(dialog.fields[k].get(),k)
        self.assertFalse(dialog.entries["mount"].winfo_ismapped())
        self.assertFalse(dialog.entries["thick"].winfo_ismapped())
        dialog.close()
        self.assertEqual(pg.source,("demo","cool"))
        self.assertTrue(pg.scenes)

    def test_active_height_follows_linked_views_and_component_margins(self):
        from board_shell.retro_report import state
        pg=open_retro(self.app,"plans")
        self.ready(pg)
        heights=[]
        boxes=[]
        for i in (2,1,0):
            pg.plan_buttons[i].invoke()
            self.ready(pg)
            sc=pg.active_scene
            self.assertTrue(pg.plan_buttons[i].instate(["selected"]))
            boxes.append(tuple((b.winfo_x(),b.winfo_width(),b.winfo_height()) for b in pg.plan_buttons))
            pg.tabs.select(0)
            self.ready(pg)
            self.assertIn(f'{sc["spacer_mm"]:g} mm',pg.table.heading("new","text"))
            for j,row in enumerate(sc["rows"]):
                self.assertEqual(pg.table.set(str(j),"new"),state(row))
            heights.append(pg.table.set("1","new"))
        self.assertEqual(len(set(boxes)),1)
        self.assertGreater(len(set(heights)),1)
        pg.stock_return.invoke()
        self.assertEqual(pg.table.heading("new","text"),"方案 mm")
        for i,row in enumerate(pg.result.report["after"]["rows"]):
            self.assertEqual(pg.table.set(str(i),"new"),state(row))

    def test_lock_cover_resets_budget_without_choosing_modifications(self):
        pg=open_retro(self.app,"plans-b")
        self.ready(pg)
        pg.vars["allow"].set(False)
        self.assertEqual(str(pg.inventory["max_edits"]),"0")
        pg.auto_btn.invoke()
        self.assertEqual(pg.plan_form.fields["max_edits"].get(),"0")
        pg.plan_form.close()
        pg.run_btn.invoke()
        self.ready(pg)
        self.assertFalse(any(pg.plans[i]["spacer_mm"] for i in range(3)))
        self.assertTrue(pg.choice_button.instate(["disabled"]))
