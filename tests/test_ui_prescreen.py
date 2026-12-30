"""Drive native Tk widgets with a real event loop and an isolated project root."""
from pathlib import Path
import time
import tkinter as tk
from tempfile import TemporaryDirectory
import unittest

from board_shell.ui import App
from test_prescreen_gerber import manufacture

ROOT=Path(__file__).resolve().parents[1]


class MechanicalUI(unittest.TestCase):
    def setUp(self):
        self.failures=[]
        self.root=tk.Tk()
        self.root.withdraw()
        self.root.attributes("-alpha",0.)
        self.root.report_callback_exception=lambda k,e,tb:self.failures.append(e)
        self.app=App(self.root,ROOT)
        from board_shell.ui_landing import show_home
        show_home(self.app)
        self.root.geometry("1180x710+1+1")
        self.root.deiconify()
        self.addCleanup(self.finish)
        self.root.update()

    def wait(self,test,seconds=25):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            self.root.update()
            if self.failures:
                self.fail(str(self.failures))
            if test():
                return
            time.sleep(.008)
        self.fail("预检界面超时")

    def finish(self):
        self.app.close()
        self.assertFalse(self.failures)

    def launch(self,i=0):
        self.app.quick_tools[i].invoke()
        self.root.update()
        page=self.app.quick_page
        self.assertEqual(page.tab,i)
        return page

    def test_matching_file_labels_expose_changes_and_jump_to_the_conflict(self):
        from dataclasses import replace
        from board_shell.reuse_sheet import practice
        pg=self.launch(2)
        a,b=practice()
        a=replace(a,plate=replace(a.plate,name="同名工程",digest="1"*64))
        b=replace(b,plate=replace(b.plate,name="同名工程",digest="2"*64))
        pg.put(b,a)
        self.root.update()
        u=pg.reuse
        self.assertIn("同名",u.title.cget("text"))
        self.assertNotIn("ΔY",u.reason.cget("text"))
        u.check.invoke()
        self.root.update()
        self.assertEqual(u.grid.selection(),("S2",))
        self.assertIn("JP2.2",u.reason.cget("text"))
        self.assertIn("ΔY -4.000",u.reason.cget("text"))
        self.assertIn("净距",u.line.cget("text"))
        self.assertIn("-2.033 mm",u.line.cget("text"))
        self.assertNotIn("…",u.line.cget("text"))
        u.jump_btn.invoke()
        self.root.update()
        self.assertEqual(pg.tab,0)
        self.assertEqual(pg.rear.index,1)
        pg.put(b)
        pg.select(2)
        self.root.update()
        self.assertNotIn("同名",u.title.cget("text"))

    def test_long_native_read_reports_elapsed_time_while_waiting(self):
        from threading import Event
        from unittest.mock import patch
        from board_shell.reuse_sheet import practice
        pg=self.launch()
        finish=Event()
        def ready(*args):
            finish.wait(7)
            return practice()[0].plate
        pg.app.exe_var.set("演示程序")
        def labels(frame):
            for w in frame.winfo_children():
                if w.winfo_class()=="TLabel" and w.winfo_ismapped():
                    yield str(w.cget("text"))
                yield from labels(w)
        try:
            with patch("board_shell.ui_precheck._read_plate",ready):
                pg.read_plate("示例.eprj3")
                self.wait(lambda:pg.busy and pg.page.grab_current(),seconds=3)
                shade=pg.page.grab_current()
                self.wait(lambda:any("已用" in s and "秒" in s for s in labels(shade)),seconds=3)
                self.assertIn("打开记录"," ".join(labels(shade)))
        finally:
            finish.set()
            self.wait(lambda:not pg.busy)
        self.assertFalse(pg.stale)
        self.assertFalse(pg.page.grab_current())

    def test_plate_load_place_view_and_preserve(self):
        pg=self.launch()
        side=pg.rear
        with TemporaryDirectory() as name:
            path=manufacture(Path(name)/"测试板.zip")
            pg.read_plate(path)
            self.wait(lambda:not pg.busy)
            self.assertEqual(pg.plate.source,"Gerber")
            self.assertFalse(pg.spots)
            self.assertEqual(len(pg.plate.holes),1)
            side.inputs["x"].set("49")
            side.inputs["y"].set("32")
            side.inputs["d"].set("5.7")
            side.commit_btn.invoke()
            self.wait(lambda:bool(side.results))
            self.assertAlmostEqual(side.results[0].gap,-.0417,places=4)
            c=side.graph.canvas
            p=side.graph.point(149,159)
            c.event_generate("<MouseWheel>",x=149,y=159,delta=120)
            self.root.update()
            self.assertEqual([round(x,6) for x in p],[round(x,6) for x in side.graph.point(149,159)])
            bad=Path(name)/"无效.zip"
            bad.write_bytes(b"not an archive")
            pg.read_plate(bad)
            self.wait(lambda:not pg.busy)
            self.assertIn("ZIP",pg.status.cget("text"))
            self.assertEqual(pg.plate.name,path.name)
            self.assertTrue(pg.stale)
            self.assertFalse(pg.export_btn.instate(["!disabled"]))
            pg.recover_btn.invoke()
            self.assertFalse(pg.stale)
            pg.close()
            self.root.update()
            self.assertIsNone(self.app.quick_page)
            self.assertEqual(len(self.launch().spots),1)

    def test_change_inventory_compare_save_and_reopen(self):
        pg=self.launch(1)
        pg.demo_btn.invoke()
        self.root.update()
        self.assertEqual(pg.cal.pair.chosen.height,4.6)
        pg.cal.vars["stack"].set("")
        self.wait(lambda:pg.cal.pair is not None and pg.cal.pair.options.high is None)
        pg.cal.vars["head"].set("bad")
        self.wait(lambda:pg.cal.pair is None)
        self.assertTrue(pg.export_btn.instate(["disabled"]))
        pg.cal.vars["head"].set("1.2")
        pg.cal.vars["stack"].set("18.2")
        self.wait(lambda:pg.cal.pair is not None)
        pg.tabs[2].invoke()
        self.root.update()
        self.assertEqual(pg.tab,2)
        self.assertIn("需换件",[x.action for x in pg.reuse.rows])
        with TemporaryDirectory() as name:
            pg.export(name)
            self.wait(lambda:not pg.busy)
            self.assertTrue(pg.last.is_file())
            self.assertTrue((pg.last.parent/"复用清单.csv").is_file())
            pg.open_record(pg.last.parent/"原版预检.json")
            self.wait(lambda:not pg.busy)
            self.assertEqual(pg.cal.pair.chosen.height,5)
            self.assertIsNone(pg.original)

    def test_assembly_stock_to_reuse_and_back_retains_the_active_geometry(self):
        from board_shell.ui_retrofit import open_retro
        page=open_retro(self.app,"plans")
        self.wait(lambda:not page.busy and not page.paint_id,55)
        page.plan_buttons[1].invoke()
        self.root.update()
        page.reuse_btn.invoke()
        self.root.update()
        pg=self.app.quick_page
        self.assertEqual(pg.tab,3)
        self.assertEqual(pg.kits.now.height,4.)
        pg.kits.pin_btn.invoke()
        pg.close()
        self.root.update()
        self.assertIs(page,self.app.retro_page)
        page.plan_buttons[2].invoke()
        self.root.update()
        page.reuse_btn.invoke()
        self.root.update()
        pg=self.app.quick_page
        self.assertEqual(pg.kits.now.height,5.)
        self.assertEqual(pg.kits.result.print_new,4)
        pg.close()
        self.assertEqual(page.active_scene["spacer_mm"],5.)
        page.close()

    def test_jump_from_decision_to_fastener_and_preview_change(self):
        pg=self.launch()
        pg.demo_btn.invoke()
        self.wait(lambda:not pg.rear.queued and not pg.rear.in_flight)
        side=pg.rear
        self.assertEqual(side.index,1)
        pg.select(2)
        pg.reuse.grid.selection_set("S2")
        self.root.update()
        pg.reuse.jump_btn.invoke()
        self.root.update()
        self.assertEqual((pg.tab,side.index),(0,1))
        g=side.graph
        self.assertEqual(g.point(g.w/2,g.h/2),(49.,34.))
        self.assertGreater(g.eye.scale,g.min_scale)
        self.wait(lambda:side.shift==("下",2.25))
        side.try_btn.invoke()
        self.root.update()
        self.assertTrue(side.results[1].clear)
        self.assertEqual(pg.spots[1].y,31.75)
        self.assertEqual(pg.original.spots[1].y,34.)
        pg.select(2)
        self.root.update()
        self.assertEqual(pg.reuse.grid.set("S2","decision"),"需改壳")
        pg.reuse.grid.selection_set("sink")
        self.root.update()
        pg.reuse.jump_btn.invoke()
        self.assertEqual(pg.tab,1)

    def test_mounted_labels_clear_the_head_rings_frame_and_scale(self):
        from board_shell.reuse_sheet import Job
        from board_shell.rear_map import example
        pg=self.launch()
        pg.put(Job("试排",example("B"),(),.25,.2,{}))
        side=pg.rear
        self.root.update()
        side.holes_btn.invoke()
        self.wait(lambda:len(side.results)==4)
        g=side.graph
        c=g.canvas
        graph_frame=c.bbox("outline")
        for n,item in enumerate(pg.spots,1):
            x,y=g.at(item.x,item.y)
            ring=(item.d/2+sum(side.tolerances()))*g.eye.scale
            for name in (item.ref,f"H{n}"):
                keys=[k for k in c.find_all() if c.type(k)=="text" and c.itemcget(k,"text")==name
                      and c.itemcget(k,"state")!="hidden"]
                self.assertEqual(len(keys),1,name)
                l,t,r,b=c.bbox(keys[0])
                self.assertLess(graph_frame[0],l,name)
                self.assertLess(graph_frame[1],t,name)
                self.assertGreater(graph_frame[2],r,name)
                self.assertGreater(graph_frame[3],b,name)
                self.assertGreaterEqual(max(x-r,l-x,y-b,t-y),ring,name)
                self.assertFalse(set(c.find_overlapping(l,t,r,b)) & set(c.find_withtag("ruler")),name)

    def test_trial_all_holes_is_explicit_revocable_and_blocks_stale(self):
        from board_shell.reuse_sheet import Job
        from board_shell.rear_map import example
        pg=self.launch()
        pg.put(Job("试用",example("B"),(),.25,.2,{}))
        side=pg.rear
        self.root.update()
        self.assertFalse(pg.spots)
        side.holes_btn.invoke()
        self.assertEqual(len(pg.spots),4)
        self.assertTrue(all(s.mounted for s in pg.spots))
        self.assertEqual([(s.x,s.y) for s in pg.spots],[h[:2] for h in pg.plate.holes])
        side.undo_btn.invoke()
        self.assertFalse(pg.spots)
        with TemporaryDirectory() as tmp:
            pg.read_plate(Path(tmp)/"不存在.zip")
            self.wait(lambda:not pg.busy)
            self.assertTrue(pg.stale)
            before=pg.spots
            side.holes_btn.invoke()
            self.assertEqual(pg.spots,before)
            pg.select(1)
            self.root.update()
            self.assertIn("上次",pg.status.cget("text"))
            pg.recover_btn.invoke()
            pg.select(0)
            self.root.update()
            self.assertTrue(side.holes_btn.instate(["!disabled"]))

    def test_reopening_after_a_draft_keeps_it_visible_and_out_of_reports(self):
        pg=self.launch()
        pg.demo_btn.invoke()
        pg.rear.inputs["x"].set("47")
        pg.close()
        self.app.quick_tools[1].invoke()
        self.root.update()
        self.assertIs(pg,self.app.quick_page)
        self.assertEqual(pg.tab,0)
        self.assertTrue(pg.rear.frame.winfo_ismapped())
        self.assertTrue(pg.rear.dirty)
        self.assertTrue(pg.export_btn.instate(["disabled"]))
        pg.rear.cancel_btn.invoke()
        self.assertEqual(pg.rear.inputs["x"].get(),"49")
        pg.tabs[1].invoke()
        self.assertEqual(pg.tab,1)

    def test_dense_zoom_pan_to_fresh_location_remains_registered(self):
        from board_shell.reuse_sheet import Job
        from board_shell.rear_map import Plate,Opening,Fixture
        pg=self.launch()
        marks=tuple(Opening("R"+str(i),2+(i%20)*3,3+(i//20)*3,.42) for i in range(500))
        b=Plate("薄板",((0,0),(65,0),(65,80),(0,80)),(),marks)
        pg.put(Job("1",b,(Fixture("S1",20,15,5),),.15,.1,{}))
        side=pg.rear
        g=side.graph
        c=g.canvas
        self.wait(lambda:g.dense.active and not g.dense.working)
        for i in range(10):
            c.event_generate("<MouseWheel>",x=180,y=180,delta=120)
        side.focus_btn.invoke()
        self.wait(lambda:g.dense.ask==g.dense.active and not g.dense.working)
        self.assertEqual(g.point(g.w/2,g.h/2),(20,15))
        self.assertLessEqual(len(g.dense.cache),4)
        for tag in ("dense","outline","live"):
            self.assertTrue(c.find_withtag(tag))
        self.assertLess(max(abs(a-b) for a,b in zip(g.at(0,0),c.coords("outline")[:2])),.001)
        x,y=g.at(0,0)
        left,top,_,_=g.dense.active[1]
        ix,iy=c.coords("dense")
        self.assertLess(max(abs(x+left-ix),abs(y+top-iy)),.001)
        g.fit()
        self.wait(lambda:g.dense.active==g.dense.ask and not g.dense.working)
        self.assertAlmostEqual(g.min_scale,g.eye.scale)

    def test_an_incomplete_reading_never_masks_the_other_cooling_result(self):
        pg=self.launch(1)
        pg.cal.cool_btn.invoke()
        heat=pg.cal.heat
        heat.set_data(dict(watts="8",rise="12",flow="1.6"))
        heat.vars["point"].set("上盖中心")
        air=heat.result.cget("text")
        for number in ("1.986","0.386","14.90"):
            self.assertIn(number,air)
        self.assertIn("环境温度",heat.measured.cget("text"))
        self.assertFalse(heat.valid)
        self.assertIsNone(heat.value)
        self.assertTrue(pg.export_btn.instate(["disabled"]))
        heat.vars["ambient"].set("24.5")
        self.assertIn("表面温度",heat.measured.cget("text"))
        heat.vars["surface"].set("44")
        self.assertIn("19.5",heat.measured.cget("text"))
        self.assertTrue(pg.export_btn.instate(["!disabled"]))
        heat.vars["rise"].set("")
        self.assertIn("请补齐",heat.result.cget("text"))
        self.assertIn("19.5",heat.measured.cget("text"))
        self.assertTrue(pg.export_btn.instate(["disabled"]))
        heat.vars["ambient"].set("")
        self.assertIn("请补齐",heat.result.cget("text"))
        self.assertIn("环境温度",heat.measured.cget("text"))

    def test_record_ventilation_and_surface_without_dimensions(self):
        pg=self.launch(1)
        cal=pg.cal
        cal.cool_btn.invoke()
        self.root.update()
        self.assertTrue(cal.heat.frame.winfo_ismapped())
        cal.heat.vars["watts"].set("8")
        self.assertTrue(pg.export_btn.instate(["disabled"]))
        cal.heat.vars["rise"].set("12")
        self.assertTrue(pg.export_btn.instate(["!disabled"]))
        self.assertIn("有效风量",cal.heat.result.cget("text"))
        cal.heat.vars["flow"].set("1")
        self.assertIn("不足",cal.heat.result.cget("text"))
        pg.pin_btn.invoke()
        for k,v in dict(ambient="25",surface="43.5",point="盖中心").items():
            cal.heat.vars[k].set(v)
        pg.tabs[0].invoke()
        pg.tabs[1].invoke()
        self.root.update()
        self.assertIn("18.5",cal.heat.measured.cget("text"))
        self.assertEqual(pg.job().thermal["surface"],"43.5")
        cal.heat.clear()
        self.assertFalse(cal.heat.values())
        cal.cool_btn.invoke()
        self.root.update()
        self.assertTrue(cal.canvas.winfo_ismapped())


    def test_suspended_inputs_keep_workspace_context(self):
        from board_shell.reuse_sheet import practice
        pg=self.launch(2)
        a,b=practice()
        pg.put(b,a,aligned=True)
        pg.select(0)
        pg.rear.new()
        pg.rear.inputs["x"].set("12")
        pg.rear.inputs["y"].set("11")
        pg.close()
        from board_shell.ui_retrofit import open_retro
        page=open_retro(self.app,"plans")
        self.wait(lambda:not page.busy and not page.paint_id,55)
        page.reuse_btn.invoke()
        self.root.update()
        self.assertEqual(pg.tab,3)
        pg.close()
        page.close()
        self.app.quick_tools[1].invoke()
        self.root.update()
        self.assertEqual(pg.tab,0)
        self.assertEqual(pg.rear.inputs["x"].get(),"12")
        self.assertTrue(pg.rear.dirty)
        self.assertTrue(pg.rear.frame.winfo_ismapped())

    def test_bottom_mask_and_probe_result_remain_distinct_from_old_kit_report(self):
        pg=self.launch(1)
        pg.demo_btn.invoke()
        with TemporaryDirectory() as name:
            pg.export(name)
            self.wait(lambda:not pg.busy)
            self.assertIsNotNone(pg.last)
            pg.select(3)
            self.assertIsNone(pg.last)
            self.assertTrue(pg.open_btn.instate(["disabled"]))
            pg.select(1)
            pg.cal.inputs["leg"].delete(0,"end")
            pg.select(2)
            self.assertTrue(pg.export_btn.instate(["disabled"]))
            self.assertIn("卡尺",pg.status.cget("text"))

    def test_repeat_read_keeps_my_post_and_makes_changed_pcb_go_back_to_eda(self):
        from unittest.mock import patch
        from test_precheck_session import fixture
        pg=self.launch()
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/"board.eprj3"
            path.write_text("test")
            cli=root/"test.exe"
            cli.write_bytes(b"model")
            pg.app.exe_var.set(str(cli))
            other=root/"pcb"/"A.epcb2"
            other.parent.mkdir()
            other.write_bytes(b"placeA")
            def opened(*args,**kwargs):
                return fixture(path)
            with patch("board_shell.eda.read_project",side_effect=opened) as read:
                pg.read_plate(path)
                self.wait(lambda:not pg.busy)
                for k,v in (("x","2"),("y","11"),("d","2")):
                    pg.rear.inputs[k].set(v)
                pg.rear.commit_btn.invoke()
                self.wait(lambda:len(pg.spots)==1)
                pg.shell.set("自己的外壳")
                current=pg.job()
                self.assertEqual(read.call_count,1)
                pg.read_plate(path)
                self.wait(lambda:not pg.busy)
                self.assertEqual(read.call_count,1)
                self.assertEqual(pg.job(),current)
                self.assertIn("复用",pg.status.cget("text"))
                other.write_bytes(b"placeB")
                pg.read_plate(path)
                self.wait(lambda:not pg.busy)
                self.assertEqual(read.call_count,2)
                self.assertNotEqual(pg.plate.digest,current.plate.digest)
                self.assertFalse(pg.stale)
