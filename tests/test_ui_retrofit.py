"""Drive the real editor against the shipped curved mesh."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import time
import tkinter as tk
import unittest

from board_shell.ui import App

ROOT = Path(__file__).resolve().parents[1]


class SwapEditor(unittest.TestCase):
    def setUp(self):
        self.root=tk.Tk()
        self.root.withdraw()
        self.errors=[]
        self.root.report_callback_exception=lambda kind,e,tb:self.errors.append(e)
        self.app=App(self.root,ROOT)
        self.addCleanup(self.finish)

    def finish(self):
        if not self.app._closing:
            self.wait()
        if not self.app._closing:
            self.app.close()
        self.assertFalse(self.errors)

    def wait(self):
        end=time.monotonic()+35
        while time.monotonic()<end:
            self.root.update()
            if not getattr(self.app,"retro_page",None) or not self.app.retro_page.busy:
                return
            time.sleep(.012)
        self.fail("换板页面没有结束")

    def test_preview_dirty_state_and_reopen(self):
        self.app.origin_x.set("99.2")
        self.app.start_retro.invoke()
        page=self.app.retro_page
        self.wait()
        self.assertIsNotNone(page.result,page.status.cget("text"))
        self.assertEqual(page.result.report["decision"],"relieve")
        page.vars["gap"].set("0")
        self.assertIsNone(page.result)
        self.assertTrue(page.save_btn.instate(["disabled"]))
        page.run_btn.invoke()
        self.wait()
        self.assertIsNone(page.result)
        self.assertIn("预留",page.status.cget("text"))
        page.vars["gap"].set("1")
        page.example("round")
        self.wait()
        self.assertEqual(page.result.report["decision"],"adapter")
        with TemporaryDirectory() as folder:
            place=Path(folder)/"new"
            page.save(place)
            self.wait()
            self.assertTrue((place/"adapter.stl").exists(),page.status.cget("text"))
            page.recheck(place/"retrofit.json")
            self.wait()
            self.assertEqual(page.result.report["decision"],"adapter")
        self.app._page_shortcut(SimpleNamespace(keysym="F2"))
        self.assertIsNone(self.app.retro_page)
        self.assertEqual(self.app.origin_x.get(),"99.2")

    def test_edit_and_immediate_shortcut_runs_latest_inputs(self):
        self.app.home_cooling.invoke()
        page=self.app.retro_page
        self.assertTrue(page.busy)
        page.vars["sh"].set("14")
        page.vars["flow"].set("2.4")
        page.shortcut(SimpleNamespace(keysym="Return"))
        self.wait()
        self.assertIsNotNone(page.result, page.status.cget("text"))
        report=page.result.report
        self.assertFalse(report["readiness"]["blockers"])
        self.assertEqual(report["air"]["measured_m3h"],2.4)
        self.assertEqual(report["options"]["sink_size"][-1],14)

    def test_only_explicit_recompute_survives_another_edit(self):
        self.app.home_cooling.invoke()
        page=self.app.retro_page
        page.vars["sh"].set("14")
        page.run_btn.invoke()
        self.assertIn("排队",page.status.cget("text"))
        page.vars["flow"].set("2.4")
        self.wait()
        self.assertIsNone(page.result)
        self.assertIsNone(page.last)
        self.assertTrue(page.save_btn.instate(["disabled"]))
        page.run_btn.invoke()
        page.vars["sh"].set("22")
        for _ in range(6):
            page.shortcut(SimpleNamespace(keysym="Return"))
        self.wait()
        self.assertEqual(page.result.report["options"]["sink_size"][-1],22)
        self.assertIn("散热片过高",page.head.cget("text"))

    def test_queued_recompute_never_reopens_page_after_back(self):
        self.app.home_cooling.invoke()
        page=self.app.retro_page
        page.vars["sh"].set("14")
        page.run_btn.invoke()
        page.close()
        self.wait()
        self.assertIsNone(self.app.retro_page)
        self.assertFalse(self.app._closing)

    def test_3d_changes_part_without_leaking_frames(self):
        self.root.deiconify()
        self.app.home_retro.invoke()
        page=self.app.retro_page
        self.wait()
        self.assertIn("cover.stl",page.meshes)
        page.show_view("gauge.stl")
        self.until(lambda:page.preview.photo is not None)
        previous=page.preview.photo
        page.show_view("section-after.stl")
        self.assertIsNone(page.preview.photo)
        self.until(lambda:page.preview.photo is not None)
        self.assertIsNot(page.preview.photo,previous)
        page.show_view("cover.stl")
        page.show_view(None)
        self.assertFalse(page.preview.running)
        page.run_btn.invoke()
        self.root.after(60,lambda:page.vars["wall"].set("2.0"))
        self.wait()
        self.assertIsNone(page.result)
        self.assertFalse(page.meshes)
        self.assertTrue(page.save_btn.instate(["disabled"]))

    def until(self,predicate):
        end=time.monotonic()+12
        while not predicate() and time.monotonic()<end:
            self.root.update()
            time.sleep(.01)
        self.assertFalse(self.errors)
        self.assertTrue(predicate())

    def test_update_check_stays_responsive_and_can_retry_offline(self):
        from unittest.mock import patch
        from board_shell.windows_update import ValidationError
        with TemporaryDirectory() as isolated:
            with patch("board_shell.ui_updates.home_for",return_value=Path(isolated)), \
                 patch("board_shell.ui_updates.check",side_effect=[ValidationError("离线"),dict(state="current",version="0.10.2")]):
                self.app.update_btn.invoke()
                ui=self.app.updates
                ui.check_btn.invoke()
                self.until(lambda:not ui.busy)
                self.assertIn("离线",ui.status.get())
                ui.check_btn.invoke()
                self.until(lambda:not ui.busy)
                self.assertIn("当前",ui.status.get())
                ui.close()
                self.assertIsNone(ui.dialog)

    def test_f12_identifies_retrofit_views_without_model_paths(self):
        from board_shell.ui_trace import location
        self.app.home_retro.invoke()
        self.assertEqual(location(self.app),("旧壳换板 / 俯视",True))
        self.wait()
        page=self.app.retro_page
        page.show_view("cover.stl")
        self.assertEqual(location(self.app),("旧壳换板 / 立体",False))
        self.assertNotIn("stl",str(location(self.app)))

    def test_local_model_diameter_edit_rechecks_sources_and_blocks_late_save(self):
        from unittest.mock import patch
        from board_shell.retro_print import circle,solid
        self.app.home_retro.invoke()
        self.wait()
        page=self.app.retro_page
        with TemporaryDirectory() as folder:
            root=Path(folder)
            path=root/"板样.stl"
            path.write_bytes(solid([[[0,0],[80,0],[80,60],[0,60]],
                                     *[circle(x,y,3.2) for x in (5,75) for y in (5,55)]],1.6))
            with patch.object(page,"_choose",return_value=path):
                page.choose_model()
            self.wait()
            self.assertFalse(page.result.board.holes)
            self.assertTrue(page.entries["mount"].instate(["!disabled"]))
            self.assertTrue(page.entries["thick"].instate(["disabled"]))
            page.vars["mount"].set("3.2")
            self.assertIsNone(page.result)
            page.compute()
            self.wait()
            self.assertEqual(len(page.result.board.holes),4,page.status.cget("text"))
            path.write_bytes(path.read_bytes()[:-3])
            page.save(root/"result")
            self.wait()
            self.assertFalse((root/"result").exists())
            self.assertIn("变化",page.status.cget("text"))
            page.example("rect")
            self.wait()
            self.assertTrue(page.entries["mount"].instate(["disabled"]))

    def test_heat_alert_and_selected_component_do_not_hide_in_preview(self):
        self.root.deiconify()
        self.root.geometry("960x640+0+0")
        self.app.home_retro.invoke()
        self.wait()
        page=self.app.retro_page
        for key,value in (("power","8"),("rise","12"),("flow","1")):
            page.vars[key].set(value)
        page.compute()
        self.wait()
        self.assertIn("风量不足",page.head.cget("text"))
        page.table.selection_set("1")
        page.repaint()
        self.until(lambda:bool(page.canvas.find_withtag("callout")))
        text=" ".join(page.canvas.itemcget(n,"text") for n in page.canvas.find_withtag("callout"))
        self.assertIn(page.result.board.items[1]["ref"],text)
        self.assertIn("原壳",text)
        self.assertIn("方案",text)
        page.vars["flow"].set("3")
        self.assertFalse(page.canvas.find_withtag("callout"))

    def test_exit_while_solving_finishes_the_application_even_after_back(self):
        self.app.home_retro.invoke()
        page=self.app.retro_page
        self.assertTrue(page.busy)
        page.close()
        self.app.close()
        self.app.close()
        self.assertTrue(page.cancel.is_set())
        self.wait()
        self.assertTrue(self.app._closing)
        self.assertIsNone(self.app.retro_page)

    def test_busy_back_returns_to_home_without_exiting_application(self):
        self.app.home_retro.invoke()
        page=self.app.retro_page
        self.assertTrue(page.busy)
        page.close()
        self.wait()
        self.assertIsNone(self.app.retro_page)
        self.assertFalse(self.app._closing)
        self.assertTrue(self.root.winfo_exists())

    def test_pending_exit_finishes_a_save_but_surfaces_write_failure(self):
        self.app.home_retro.invoke()
        self.wait()
        page=self.app.retro_page
        with TemporaryDirectory() as folder:
            place=Path(folder)/"方案"
            place.mkdir()
            (place/"keep.txt").write_text("original",encoding="utf8")
            page.save(place)
            self.app.close()
            self.wait()
            self.assertFalse(self.app._closing)
            self.assertIs(self.app.retro_page,page)
            self.assertEqual((place/"keep.txt").read_text("utf8"),"original")
            self.assertTrue(page.status.cget("text"))
            place=Path(folder)/"另存"
            page.save(place)
            self.app.close()
            self.assertFalse(page.cancel.is_set())
            self.wait()
            self.assertTrue((place/"换板报告.html").is_file())
            self.assertTrue((place/"retrofit.json").is_file())
            self.assertTrue(self.app._closing)

    def test_mechanical_cooling_example_shows_both_blockers_and_reopens(self):
        self.root.deiconify()
        self.root.geometry("1040x660+0+0")
        self.app.home_cooling.invoke()
        self.wait()
        page=self.app.retro_page
        self.assertIn("散热片过高",page.head.cget("text"))
        self.assertIn("风量不足",page.head.cget("text"))
        self.assertIn("15.9",page.status.cget("text"))
        self.assertEqual(page.view,"section")
        self.until(lambda:bool(page.canvas.find_withtag("shell-cut")))
        self.assertEqual(len(page.canvas.find_withtag("sink-box")),1)
        self.assertNotIn("sink-gauge.stl",page.views)
        page.vars["sh"].set("14")
        self.assertFalse(page.result)
        self.assertFalse(page.canvas.find_withtag("shell-cut"))
        page.run_btn.invoke()
        self.wait()
        self.assertIn("风量不足",page.head.cget("text"))
        self.assertIn("sink-gauge.stl",page.views)
        page.vars["flow"].set("2.4")
        page.compute()
        self.wait()
        self.assertIn("待实测",page.head.cget("text"))
        self.assertFalse(page.result.report["readiness"]["blockers"])
        with TemporaryDirectory() as tmp:
            place=Path(tmp)/"热试装"
            page.save(place)
            self.wait()
            self.assertTrue((place/"sink-gauge.stl").is_file(),page.status.cget("text"))
            page.example("rect")
            self.wait()
            self.assertNotIn("section",page.views)
            page.recheck(place/"retrofit.json")
            self.wait()
            self.assertEqual(page.view,"section")
            self.assertEqual(float(page.vars["sh"].get()),14.)
            self.assertIn("复查一致",page.status.cget("text"))
        page.vars["sw"].set("")
        page.compute()
        self.wait()
        self.assertIn("填齐",page.status.cget("text"))
        self.assertFalse(page.result)

    def test_mechanical_frame_and_obstruction_stop(self):
        self.root.deiconify()
        self.app.home_retro.invoke()
        self.wait()
        page=self.app.retro_page
        page.example("bump")
        self.wait()
        self.assertIsNotNone(page.result,page.status.cget("text"))
        self.assertEqual(page.result.report["decision"],"frame")
        self.assertTrue(page.allow.instate(["disabled"]))
        self.assertFalse(page.vars["allow"].get())
        self.until(lambda:bool(page.canvas.find_withtag("beam")))
        page.frame_view.invoke()
        self.assertEqual(page.view,"frame.stl")
        page.vars["avoid"].set("38，22，11，10")
        self.assertIsNone(page.result)
        self.assertTrue(page.frame_view.instate(["disabled"]))
        page.compute()
        self.wait()
        self.assertIn("frame.stl",page.views)
        self.until(lambda:bool(page.canvas.find_withtag("reserve")))
        with TemporaryDirectory() as tmp:
            place=Path(tmp)/"支架"
            page.save(place)
            self.wait()
            page.recheck(place/"retrofit.json")
            self.wait()
            self.assertTrue(page.vars["frame"].get())
            self.assertIn("38",page.vars["avoid"].get())
        page.vars["avoid"].set("21,21,8,8")
        page.run_btn.invoke()
        self.wait()
        self.assertNotIn("frame.stl",page.views)
        self.assertIn("支座 1",page.status.cget("text"))
        self.assertTrue(page.frame_view.instate(["disabled"]))
        page.vars["avoid"].set("1,2")
        page.compute()
        self.wait()
        self.assertIn("禁入区",page.status.cget("text"))
        self.assertFalse(page.result)
        page.example("round")
        self.wait()
        self.assertFalse(page.allow.instate(["disabled"]))
        self.assertEqual(page.result.report["decision"],"adapter")

    def test_mechanical_contact_switch_and_unsupported_tolerance(self):
        self.root.deiconify()
        self.app.home_retro.invoke()
        self.wait()
        page=self.app.retro_page
        page.example("contact")
        self.wait()
        self.assertIsNotNone(page.result,page.status.cget("text"))
        self.assertEqual(page.result.report["contact"]["status"],"profile")
        self.assertIn("随形",page.head.cget("text"))
        self.assertIn("平顶不适用",page.status.cget("text"))
        self.assertTrue(page.allow.instate(["disabled"]))
        page.left.select(1)
        self.root.update()
        self.assertTrue(page.entries["flow"].instate(["disabled"]))
        page.left.select(2)
        self.root.update()
        self.until(lambda:bool(page.canvas.find_withtag("pad-face")))
        page.contact_view.invoke()
        self.assertEqual(page.view,"contact-gauge.stl")
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)/"导热路径"
            page.save(dest)
            self.wait()
            page.example("cool")
            self.wait()
            self.assertFalse(page.entries["flow"].instate(["disabled"]))
            self.assertNotIn("contact-gauge.stl",page.views)
            page.recheck(dest/"retrofit.json")
            self.wait()
            self.assertTrue(page.vars["contact"].get())
            self.assertIn("复查一致",page.status.cget("text"))
        page.vars["ptol"].set(".26")
        page.run_btn.invoke()
        self.wait()
        self.assertIn("公差",page.status.cget("text"))
        self.assertNotIn("contact-gauge.stl",page.views)
        self.assertTrue(page.contact_view.instate(["disabled"]))
        self.assertTrue(page.entries["ptol"].instate(["!disabled"]))
        self.assertNotEqual(page.view,"section")

    def test_blank_quick_read_is_scoped_and_changed_source_stops_export(self):
        import shutil
        from unittest.mock import patch
        self.app.home_retro.invoke()
        self.wait()
        page=self.app.retro_page
        with TemporaryDirectory() as tmp:
            target=Path(tmp)/"原生板"
            shutil.copytree(ROOT/"samples"/"control-board-family"/"normal",target)
            with patch.object(page,"_choose",return_value=target/"ControlInterface5V.eprj3"):
                page.blank_button.invoke()
            self.wait()
            self.assertIsNotNone(page.result,page.status.cget("text"))
            self.assertTrue(page.result.board.blank)
            self.assertIn("仅裸板",page.head.cget("text"))
            self.assertIn("候选 4",page.status.cget("text"))
            self.assertTrue(page.allow.instate(["disabled"]))
            page.left.select(3)
            self.root.update()
            self.assertTrue(page.frame_check.instate(["disabled"]))
            page.left.select(4)
            self.root.update()
            self.assertTrue(page.entries["mount"].instate(["!disabled"]))
            self.assertTrue(page.entries["base"].instate(["!disabled"]))
            self.assertTrue(page.entries["thick"].instate(["!disabled"]))
            self.assertFalse(page.result.board.holes)
            page.vars["mount"].set("3.2")
            page.vars["base"].set("6")
            page.run_btn.invoke()
            self.wait()
            self.assertEqual(len(page.result.board.holes),4)
            self.assertEqual(page.views,[None,"gauge.stl"])
            with next((target/"pcb").glob("*.epcb2")).open("ab") as stream:
                stream.write(b"\n")
            page.save(Path(tmp)/"new")
            self.wait()
            self.assertIn("变化",page.status.cget("text"))
            self.assertFalse((Path(tmp)/"new").exists())
            page.example("cool")
            self.wait()
            self.assertTrue(page.frame_check.instate(["!disabled"]))
            self.assertIn("风量不足",page.head.cget("text"))

    def test_height_action_uses_actual_geometry_and_keeps_flow_input(self):
        self.app.home_cooling.invoke()
        self.wait()
        page=self.app.retro_page
        self.assertTrue(page.fit_height.instate(["!disabled"]))
        cap=page.result.report["sink"]["height_mm"]
        page.fit_height.invoke()
        self.wait()
        self.assertEqual(float(page.vars["sh"].get()),cap)
        self.assertEqual(float(page.vars["flow"].get()),1.)
        self.assertEqual(page.result.report["sink"]["status"],"fits")
        self.assertIn("风量不足",page.head.cget("text"))
        self.assertTrue(page.fit_height.instate(["disabled"]))
        page.vars["sh"].set("27")
        self.assertTrue(page.fit_height.instate(["disabled"]))
        page.vars["sd"].set("7")
        page.compute()
        self.wait()
        self.assertIn("散热片待核",page.head.cget("text"))
        self.assertTrue(page.fit_height.instate(["disabled"]))

    def test_heat_cut_uses_its_own_trace_and_the_frame_does_not_hide_low_air(self):
        from board_shell.ui_trace import location
        self.app.home_cooling.invoke()
        self.wait()
        page=self.app.retro_page
        self.assertEqual(location(self.app),("旧壳换板 / 热源剖面",False))
        page.example("bump")
        self.wait()
        page.vars["power"].set("8")
        page.vars["flow"].set("1")
        page.compute()
        self.wait()
        self.assertEqual(page.result.report["decision"],"frame")
        self.assertIn("风量不足",page.head.cget("text"))
        self.assertIn("支架",page.head.cget("text"))


    def test_focus_path_includes_thermal_trial(self):
        self.root.deiconify()
        self.root.update()
        button=self.app.home_cooling
        self.assertEqual(str(self.app.start_shell.tk_focusNext()),str(button))
        self.assertTrue(button.bind("<Return>"))
        self.assertTrue(button.winfo_ismapped())

    def test_fit_does_not_place_wide_caption_outside_the_device_at_zoom(self):
        self.root.deiconify()
        self.app.home_retro.invoke()
        self.wait()
        pg=self.app.retro_page
        pg.example("bump")
        self.wait()
        canvas=pg.canvas
        self.until(lambda:bool(canvas.find_withtag("beam")))
        from board_shell.ui_retro_plan import draw
        observed=False
        for k in range(6,27):
            pg.zoom=k/10
            draw(pg)
            for ident in canvas.find_all():
                if canvas.type(ident)!="text" or canvas.itemcget(ident,"text")!="底部凸台":
                    continue
                observed=True
                tag=next(t for t in canvas.gettags(ident) if t.startswith("row"))
                rect=next(t for t in canvas.find_withtag(tag) if canvas.type(t)=="rectangle")
                x,y,u,v=canvas.bbox(rect)
                a,b,c,d=canvas.bbox(ident)
                self.assertTrue(x<=a<=c<=u and y<=b<=d<=v,(k,(x,y,u,v),(a,b,c,d)))
        self.assertTrue(observed,"放大至空间足够时应显示完整中文标注")

    def test_section_wheel_keeps_the_selected_dimension_under_the_pointer(self):
        self.root.deiconify()
        self.root.geometry("1120x720+0+0")
        self.app.home_cooling.invoke()
        self.wait()
        view=self.app.retro_page
        c=view.canvas
        self.until(lambda:bool(c.find_withtag("sink-box")))
        before=c.coords("sink-box")
        x,y=round(before[0]),round(before[1])
        c.event_generate("<MouseWheel>",x=x,y=y,delta=120)
        self.until(lambda:view.paint_id is None)
        after=c.coords("sink-box")
        self.assertGreater(after[2]-after[0],before[2]-before[0])
        self.assertAlmostEqual(after[0],x,delta=1)
        self.assertAlmostEqual(after[1],y,delta=1)
        c.event_generate("<ButtonPress-2>",x=x,y=y)
        c.event_generate("<B2-Motion>",x=x-53,y=y+31)
        c.event_generate("<ButtonRelease-2>",x=x-53,y=y+31)
        self.until(lambda:view.paint_id is None)
        moved=c.coords("sink-box")
        self.assertAlmostEqual(moved[0],after[0]-53,delta=1)
        self.assertAlmostEqual(moved[1],after[1]+31,delta=1)
        self.assertIn("散热片过高",view.head.cget("text"))
        self.assertFalse(view.busy)

    def test_solid_zooms_backwards_around_pointer_and_orbits_with_middle_button(self):
        self.root.deiconify()
        self.root.geometry("1100x720+0+0")
        self.app.home_cooling.invoke()
        self.wait()
        pg=self.app.retro_page
        pg.show_view("mockup.stl")
        cv=pg.canvas
        self.until(lambda:pg.preview.photo is not None)
        w,h=cv.winfo_width(),cv.winfo_height()
        x,y=w//2-45,h//2+30
        for _ in range(3):
            cv.event_generate("<MouseWheel>",x=x,y=y,delta=-120)
        self.assertGreater(pg.zoom,1.)
        self.until(lambda:pg.preview.running is None and not pg.paint_id and not pg.preview.settle_id)
        from board_shell.trial_render import raster
        from board_shell.tray import _decoded
        expected=raster(_decoded(pg.result.files["mockup.stl"]),w,h,pg.yaw,pg.pitch,pg.p(8),
                        orbit_zoom=pg.zoom,offset=((x-w/2)*(1-pg.zoom),(y-h/2)*(1-pg.zoom)))
        ppm=self.root.tk.call(str(pg.preview.photo),"data","-format","ppm")
        self.assertTrue(ppm.endswith(expected),"view must stay under the mouse after the full frame arrives")
        yaw=pg.yaw
        cv.event_generate("<ButtonPress-2>",x=70,y=85)
        cv.event_generate("<B2-Motion>",x=115,y=85)
        cv.event_generate("<ButtonRelease-2>",x=115,y=85)
        self.assertAlmostEqual((yaw-pg.yaw)%360,45*.45)
        yaw=pg.yaw
        cv.event_generate("<Control-ButtonPress-2>",x=232,y=151)
        cv.event_generate("<Control-B2-Motion>",x=263,y=125)
        cv.event_generate("<Control-ButtonRelease-2>",x=263,y=125)
        self.assertEqual(pg.yaw,yaw)
        self.assertAlmostEqual(pg.navigation.offset[0],31+(x-w/2)*(1-pg.zoom))
        pg.fit_view.invoke()
        self.assertEqual(pg.zoom,1.)
        self.assertEqual(pg.navigation.offset,(0.,0.))
        self.assertEqual(pg.yaw,yaw)
        self.assertEqual(pg.result.report["air"]["power_w"],8)

    def test_hidden_tabs_stay_unbuilt_and_repeated_edits_do_not_clear_twice(self):
        from unittest.mock import patch
        self.app.home_cooling.invoke()
        self.wait()
        page=self.app.retro_page
        self.assertEqual(set(page.pending_panels),{0,2,3,4})
        with patch.object(page.preview,"clear",wraps=page.preview.clear) as erase:
            for k in range(40):
                page.vars["flow"].set(str(k))
            self.assertEqual(erase.call_count,1)
        self.assertIsNone(page.result)
        self.assertTrue(page.save_btn.instate(["disabled"]))
        self.assertEqual(page.vars["flow"].get(),"39")
        page.left.select(2)
        self.root.update()
        self.assertEqual(set(page.pending_panels),{0,3,4})
        self.assertTrue(page.entries["ptol"].instate(["disabled"]))
        page.vars["contact"].set(True)
        self.assertTrue(page.entries["ptol"].instate(["!disabled"]))
        self.assertTrue(page.entries["flow"].instate(["disabled"]))

    def test_show_active_inputs_first_and_switch_while_starting(self):
        self.app.home_cooling.invoke()
        page=self.app.retro_page
        self.assertEqual(page.left.index("current"),1)
        self.assertIn("flow",page.entries)
        self.assertNotIn("ptol",page.entries)
        page.vars["flow"].set("3.2")
        page.left.select(2)
        self.root.update()
        self.assertTrue(page.entries["ptol"].instate(["disabled"]))
        self.assertEqual(page.vars["flow"].get(),"3.2")
        page.left.select(4)
        self.root.update()
        self.assertTrue(page.entries["mount"].instate(["disabled"]))
        page.close()
        self.wait()
        self.assertIsNone(self.app.retro_page)
        self.root.update()

    def test_inventory_comparison_keeps_original_and_cannot_export_from_dirty_state(self):
        self.root.deiconify()
        self.app.start_retro.invoke()
        self.wait()
        page=self.app.retro_page
        self.assertIn("嘉立创 B 版",page.choose_case["values"])
        page.choose_case.current(len(page.choose_case["values"])-1)
        page.choose_case.event_generate("<<ComboboxSelected>>")
        self.wait()
        self.assertEqual(page.vars["hot"].get(),"C4")
        self.assertEqual(len(page.result.report["changes"]),5)
        original=page.result
        page.compare_btn.invoke()
        self.root.update()
        dialog=page.spacers
        self.assertEqual(dialog.fields["floor_z"].get(),"0")
        dialog.fields["floor_z"].set("")
        dialog.accept()
        self.assertIn("底盖",dialog.note.cget("text"))
        self.assertFalse(page.busy)
        dialog.fields["floor_z"].set("0")
        dialog.fields["spacers"].set("4，4.5")
        with TemporaryDirectory() as place:
            dest=Path(place)/"comparison"
            dialog.accept(dest)
            self.assertTrue(page.busy)
            self.assertTrue(page.compare_btn.instate(["disabled"]))
            self.assertTrue(page.entries["gap"].instate(["disabled"]))
            self.wait()
            self.assertEqual(page.last,dest/"compare.html",page.status.cget("text"))
            self.assertTrue((dest/"trial"/"spacer.stl").is_file())
            self.assertIs(page.result,original)
            self.assertIn("4 mm",page.status.cget("text"))
            self.assertEqual(len(page.result.report["changes"]),5)
            self.assertIsNone(page.spacers)
            page.vars["gap"].set("1.2")
            self.assertTrue(page.compare_btn.instate(["disabled"]))
            self.assertIsNone(page.last)

    def test_reopen_same_form_discards_cancelled_edits_and_expires_when_input_changes(self):
        from board_shell.ui_retrofit import open_retro
        open_retro(self.app,"tolerance")
        self.wait()
        pg=self.app.retro_page
        pg.compare_btn.invoke()
        d=pg.spacers
        self.assertEqual(d.window.grab_current(),d.window)
        d.preset(False)
        d.fields["flow"].set("9")
        d.fields["spacers"].set("bad")
        d.accept()
        self.assertIs(pg.spacers,d)
        err=d.note.cget("text")
        d.close()
        self.assertIsNone(pg.spacers)
        self.assertIsNone(pg.root.grab_current())
        pg.compare_btn.invoke()
        self.assertIs(pg.spacers,d)
        self.assertEqual(d.window.grab_current(),d.window)
        self.assertEqual(float(d.fields["flow"].get()),2.4)
        self.assertEqual(d.errors["x"].get(),"0.05")
        self.assertEqual(d.fields["spacers"].get().split(),["4","4.1","4.2"])
        self.assertNotEqual(err,d.note.cget("text"))
        d.close()
        pg.vars["flow"].set("2.5")
        self.assertFalse(d.window.winfo_exists())
        pg.run_btn.invoke()
        self.wait()
        pg.compare_btn.invoke()
        self.assertIsNot(pg.spacers,d)
        self.assertEqual(float(pg.spacers.fields["flow"].get()),2.5)
        pg.spacers.close()

    def test_tolerance_example_offers_a_locked_trial_and_shows_exclusions(self):
        import json
        from board_shell.ui_retrofit import open_retro
        open_retro(self.app,"tolerance")
        self.wait()
        pg=self.app.retro_page
        self.assertIsNotNone(pg.result,pg.status.cget("text"))
        self.assertEqual(pg.vars["sh"].get(),"16")
        base_text=pg.head.cget("text")
        self.assertEqual(pg.choose_case.get(),"隔套公差")
        self.assertEqual(pg.result.report["sink"]["status"],"fits")
        pg.compare_btn.invoke()
        dialog=pg.spacers
        self.assertTrue(dialog.locked.get())
        self.assertTrue(dialog.entries["max_edits"].instate(["disabled"]))
        self.assertEqual(dialog.fields["floor_z"].get(),"3.7")
        dialog.errors["height"].set("-0.3")
        dialog.accept()
        self.assertIn("偏差",dialog.note.cget("text"))
        self.assertFalse(pg.busy)
        dialog.errors["height"].set("0.05")
        with TemporaryDirectory() as tmp:
            place=Path(tmp)/"no-stock"
            dialog.accept(place)
            self.assertTrue(pg.busy)
            self.wait()
            self.assertEqual(pg.last,place/"compare.html",pg.status.cget("text"))
            self.assertIn("4.118",pg.status.cget("text"))
            self.assertIn("3 档均未通过",pg.head.cget("text"))
            self.assertNotIn("满足",pg.head.cget("text"))
            self.assertTrue(pg.save_btn.instate(["disabled"]))
            self.assertFalse(pg.save_btn.winfo_manager())
            self.assertEqual(pg.stock_return.winfo_manager(),"pack")
            self.assertIn("对比",pg.open_btn.cget("text"))
            invalid=Path(tmp)/"incorrect-original"
            pg.save(invalid)
            self.assertFalse(pg.busy)
            self.assertFalse(invalid.exists())
            self.assertEqual(pg.tabs.tab(pg.tabs.select(),"text"),"隔套结果")
            self.assertEqual(len(pg.stock_table.get_children()),3)
            self.assertIn("0.988",pg.stock_table.set("1","sink"))
            self.root.update()
            self.assertEqual(pg.stock_table.selection(),("1",))
            def labels():
                end=time.monotonic()+3
                while pg.paint_id and time.monotonic()<end:
                    self.root.update()
                    time.sleep(.01)
                return " ".join(pg.canvas.itemcget(k,"text") for k in pg.canvas.find_withtag("view-caption")
                                if pg.canvas.type(k)=="text")
            self.assertIn("0.988",labels())
            self.assertIn("散热片 90°",labels())
            pg.canvas.event_generate("<MouseWheel>",delta=120,x=80,y=70)
            self.root.update()
            zoom,offset=pg.zoom,pg.navigation.offset
            pg.stock_table.selection_set("2")
            self.root.update()
            self.assertIn("0.950",labels())
            self.assertEqual((pg.zoom,pg.navigation.offset),(zoom,offset))
            pg.show_view(None)
            self.root.update()
            self.assertIn("4.2 mm",labels())
            self.assertTrue(pg.canvas.find_withtag("stock-witness"))
            pg.tabs.select(0)
            self.root.update()
            labels()
            self.assertFalse(pg.canvas.find_withtag("stock-witness"))
            pg.tabs.select(pg.stock_panel)
            pg.stock_table.selection_set("1")
            self.root.update()
            self.assertIn("0.988",labels())
            self.assertIn("底盖",pg.stock_table.set("2","state"))
            self.assertTrue(pg.open_btn.instate(["!disabled"]))
            self.assertFalse((place/"trial").exists())
            self.assertTrue(json.loads((place/"compare.json").read_text("utf8"))["ranges"])
            pg.compare_btn.invoke()
            dialog=pg.spacers
            for name in ("x","y","sink"):
                dialog.errors[name].set("0")
            place=Path(tmp)/"height"
            dialog.accept(place)
            self.wait()
            self.assertIn("4.1 mm",pg.status.cget("text"))
            self.assertTrue((place/"trial"/"spacer.stl").is_file())
            self.assertEqual(pg.result.report["options"]["drop"],3.1)
            self.assertIn("试装",pg.stock_table.set("1","state"))
            self.assertIn("4.1 mm",pg.head.cget("text"))
            self.assertNotIn("未通过",pg.head.cget("text"))
            self.assertTrue(pg.save_btn.instate(["disabled"]))
            pg.stock_return.invoke()
            self.assertEqual(pg.head.cget("text"),base_text)
            self.assertIsNone(pg.last)
            self.assertIsNone(pg.sink_offer)
            self.assertFalse(pg.stock_return.winfo_manager())
            self.assertEqual(pg.save_btn.winfo_manager(),"pack")
            self.assertTrue(pg.save_btn.instate(["!disabled"]))
            self.assertTrue((place/"trial"/"spacer.stl").exists())
            pg.vars["flow"].set("")
            self.assertNotIn("隔套结果",[pg.tabs.tab(t,"text") for t in pg.tabs.tabs()])

    def test_status_quotes_the_selected_window_not_the_first_angle(self):
        from board_shell.ui_retrofit import open_retro
        open_retro(self.app,"tolerance")
        self.wait()
        pg=self.app.retro_page
        pg.vars["sw"].set("12.5")
        pg.vars["sh"].set("16.56")
        pg.run_btn.invoke()
        self.wait()
        with TemporaryDirectory() as tmp:
            pg.compare_btn.invoke()
            pg.spacers.fields["spacers"].set("4.1")
            pg.spacers.preset(True)
            pg.spacers.accept(Path(tmp)/"paired")
            self.wait()
            self.assertEqual(pg.stock_report["rows"][0]["sink_rotation"],90)
            self.assertTrue(pg.stock_report["ranges"][0]["min_mm"]>4.1)
            self.assertIn("90°",pg.status.cget("text"))
            self.assertNotIn("4.106",pg.status.cget("text"))
            self.assertIn("4.089",pg.status.cget("text"))

    def test_heat_edits_and_view_switches_preserve_the_inspection_point(self):
        self.root.deiconify()
        self.root.geometry("1100x720+0+0")
        self.app.home_cooling.invoke()
        self.wait()
        pg=self.app.retro_page
        pg.show_view("mockup.stl")
        self.until(lambda:pg.preview.photo is not None)
        cv=pg.canvas
        cv.event_generate("<MouseWheel>",x=73,y=55,delta=-120)
        cv.event_generate("<ButtonPress-2>",x=70,y=85)
        cv.event_generate("<B2-Motion>",x=120,y=93)
        cv.event_generate("<ButtonRelease-2>",x=120,y=93)
        camera=pg.yaw,pg.pitch,pg.zoom,pg.navigation.offset
        self.assertGreater(pg.zoom,1.)
        pg.show_view("section")
        self.assertEqual(pg.zoom,1.)
        cv.event_generate("<MouseWheel>",x=135,y=95,delta=120)
        section=pg.zoom,pg.navigation.offset
        pg.show_view("mockup.stl")
        self.assertEqual((pg.yaw,pg.pitch,pg.zoom,pg.navigation.offset),camera)
        self.assertIn(f"{pg.zoom:.0%}",pg.fit_view.cget("text"))
        pg.vars["flow"].set("2.4")
        pg.vars["sh"].set("16")
        self.assertIsNone(pg.result)
        pg.run_btn.invoke()
        self.wait()
        self.assertEqual(pg.view,"mockup.stl")
        self.assertEqual((pg.yaw,pg.pitch,pg.zoom,pg.navigation.offset),camera)
        pg.show_view("section")
        self.assertEqual((pg.zoom,pg.navigation.offset),section)
        self.assertIn(f"{pg.zoom:.0%}",pg.fit_view.cget("text"))
        cv.event_generate("<ButtonPress-1>",x=100,y=65,time=12500)
        cv.event_generate("<ButtonRelease-1>",x=100,y=65,time=12520)
        cv.event_generate("<ButtonPress-1>",x=100,y=65,time=12550)
        cv.event_generate("<ButtonRelease-1>",x=100,y=65,time=12590)
        self.assertEqual(pg.zoom,1.)
        pg.example("rect")
        self.wait()
        self.assertIsNone(pg.view)
        pg.show_view("mockup.stl")
        self.assertEqual(pg.zoom,1.)
        self.assertEqual(pg.navigation.offset,(0.,0.))

    def test_offer_only_changes_height_on_click_then_rechecks_the_same_stock(self):
        from board_shell.ui_retrofit import open_retro
        page=open_retro(self.app,"tolerance")
        self.wait()
        with TemporaryDirectory() as tmp:
            page.compare_btn.invoke()
            page.spacers.fields["spacers"].set("4.1")
            page.spacers.accept(Path(tmp)/"blocked")
            self.wait()
            self.assertEqual(page.vars["sh"].get(),"16")
            self.assertTrue(page.fit_height.instate(["!disabled"]),page.status.cget("text"))
            self.assertIn("公差建议试 15.9",page.fit_height.cget("text"))
            page.fit_height.invoke()
            self.wait()
            self.assertEqual(page.vars["sh"].get(),"15.9")
            self.assertIsNone(page.last)
            page.compare_btn.invoke()
            self.assertEqual(page.spacers.fields["spacers"].get(),"4.1")
            page.spacers.accept(Path(tmp)/"revised")
            self.wait()
            self.assertTrue((Path(tmp)/"revised"/"trial"/"sink-gauge.stl").exists())
            self.assertTrue(page.fit_height.instate(["disabled"]))
            self.assertFalse((Path(tmp)/"blocked"/"trial").exists())
