"""Drive native drawing and solid views by events. Use only bundled exercises."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import time
import tkinter as tk
import unittest

from board_shell.ui import App

ROOT=Path(__file__).resolve().parents[1]


class Gestures(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        old=os.environ.get("BOARDSHELL_LIBRARY")
        os.environ["BOARDSHELL_LIBRARY"]=tmp.name
        def restore():
            if old is None:
                os.environ.pop("BOARDSHELL_LIBRARY",None)
            else:
                os.environ["BOARDSHELL_LIBRARY"]=old
        self.addCleanup(restore)
        self.root=tk.Tk()
        self.root.withdraw()
        self.errors=[]
        self.root.report_callback_exception=lambda kind,e,tb:self.errors.append(e)
        self.app=App(self.root,ROOT)
        self.root.geometry("1280x800+0+0")
        self.root.deiconify()
        self.root.update()
        self.addCleanup(self.finish)

    def finish(self):
        self.root.withdraw()
        self.app.close()
        self.assertFalse(self.errors)

    def wait(self,page):
        end=time.monotonic()+50
        while time.monotonic()<end:
            self.root.update()
            if not page.busy:
                self.root.update()
                return
            time.sleep(.01)
        self.fail("view did not become ready")

    def gesture(self,cv,read_scale,solid=False):
        self.root.update()
        self.assertTrue(cv.winfo_ismapped())
        before=read_scale()
        x,y=cv.winfo_width()//3,cv.winfo_height()//3
        cv.event_generate("<MouseWheel>",delta=-120 if solid else 120,x=x,y=y)
        self.root.update()
        self.assertGreater(read_scale(),before)
        nav=cv._view_control
        c=nav.center()
        for v,center,mouse in zip(nav.offset,c,(x,y)):
            self.assertAlmostEqual(v,(mouse-center)*(1-read_scale()/before))
        a,b=nav.offset
        extra="Control-" if solid else ""
        cv.event_generate("<"+extra+"ButtonPress-2>",x=x,y=y)
        cv.event_generate("<"+extra+"B2-Motion>",x=x+46,y=y-23)
        cv.event_generate("<"+extra+"ButtonRelease-2>",x=x+46,y=y-23)
        self.assertAlmostEqual(nav.offset[0]-a,46)
        self.assertAlmostEqual(nav.offset[1]-b,-23)
        for _ in range(2):
            cv.event_generate("<ButtonPress-2>",x=15,y=23)
            cv.event_generate("<ButtonRelease-2>",x=15,y=23)
        self.root.update()
        self.assertEqual(nav.offset,(0.,0.))
        self.assertEqual(read_scale(),before)

    def test_mouse_dialog_preview_save_reload_cancel_and_precision(self):
        from board_shell.view_controls import wheel_factor
        from board_shell.ui_mouse import read_steps
        from unittest.mock import patch
        app=self.app
        with TemporaryDirectory() as user:
            app.runtime_dir=Path(user)
            app.home_mouse.invoke()
            self.root.update()
            dialog=app.mouse_dialog
            self.assertEqual(len(dialog.previews),2)
            for which,delta in enumerate((120,-120)):
                demo=dialog.previews[which]
                step=(1.25,1.13)[which]
                self.assertTrue(demo.canvas.winfo_ismapped())
                demo.canvas.event_generate("<MouseWheel>",x=84,y=62,delta=delta)
                self.assertAlmostEqual(demo.nav.value,step)
                demo.canvas.event_generate("<MouseWheel>",x=84,y=62,delta=-delta)
                self.assertAlmostEqual(demo.nav.value,1.)
                self.assertAlmostEqual(demo.nav.offset[0],0.)
            dialog.previews[0].choice.current(3)
            dialog.previews[1].choice.current(0)
            dialog.previews[0].canvas.event_generate("<MouseWheel>",x=82,y=48,delta=120)
            self.assertAlmostEqual(dialog.previews[0].nav.value,1.5)
            self.assertEqual(self.root._wheel_steps,(1.25,1.13))
            self.assertFalse(list(Path(user).iterdir()))
            source=app._input_revision
            with patch("board_shell.ui_mouse.write_steps",side_effect=OSError("只读")):
                dialog.save()
            self.assertIn("只读",dialog.note.cget("text"))
            self.assertEqual(self.root._wheel_steps,(1.25,1.13))
            dialog.save()
            self.root.update()
            self.assertIsNone(app.mouse_dialog)
            self.assertEqual(read_steps(Path(user)),(1.5,1.08))
            self.assertEqual(self.root._wheel_steps,(1.5,1.08))
            self.assertEqual(source,app._input_revision)
            app.start_shell.invoke()
            page=app.shell_page
            self.wait(page)
            page.canvas.event_generate("<MouseWheel>",x=131,y=90,delta=-120)
            self.assertAlmostEqual(page.zoom,1.08)
            page.view("flat")
            page.canvas.event_generate("<MouseWheel>",x=140,y=90,delta=120)
            self.assertAlmostEqual(page.zoom,1.5)
            page.canvas.event_generate("<Shift-MouseWheel>",x=140,y=90,delta=120)
            self.assertAlmostEqual(page.zoom,1.5*1.05)
            self.assertAlmostEqual(wheel_factor(30)**4,wheel_factor(120))
            app._mouse_settings()
            app.mouse_dialog.restore()
            app.mouse_dialog.close()
            self.assertEqual(self.root._wheel_steps,(1.5,1.08))
            self.assertEqual(read_steps(Path(user)),(1.5,1.08))
            app._mouse_settings()
            app.mouse_dialog.restore()
            app.mouse_dialog.save()
            self.assertEqual(read_steps(Path(user)),(1.25,1.13))

    def test_bad_mouse_preferences_never_change_the_model_or_prevent_launch(self):
        from board_shell.ui_mouse import read_steps
        with TemporaryDirectory() as settings:
            folder=Path(settings)
            for bad in ("garbage", '{"drawing": -2, "solid": 1.13}', '{"drawing": 4}', "null",
                        '{"drawing":1.25,"solid":1e300}', "x"*5000):
                (folder/"mouse.json").write_text(bad,"utf8")
                self.assertEqual(read_steps(folder),(1.25,1.13))

    def test_shell_drawing_and_orbit_are_independent(self):
        self.app.start_shell.invoke()
        p=self.app.shell_page
        self.wait(p)
        source=p.shell
        self.gesture(p.canvas,lambda:p.zoom,True)
        angle=p.yaw
        p.canvas.event_generate("<ButtonPress-2>",x=106,y=80)
        p.canvas.event_generate("<B2-Motion>",x=171,y=80)
        p.canvas.event_generate("<ButtonRelease-2>",x=171,y=80)
        self.assertAlmostEqual((angle-p.yaw)%360,65*.45)
        p.view("flat")
        self.gesture(p.canvas,lambda:p.zoom)
        self.assertIs(p.shell,source)

    def test_empty_cad_view_has_a_fit_hint_and_recovers_without_reloading(self):
        self.app.start_shell.invoke()
        p=self.app.shell_page
        self.wait(p)
        p.view("flat")
        cv=p.canvas
        self.root.update()
        from board_shell.ui_u_shell_plot import plan_view
        def paint():
            cv.delete("all")
            plan_view(cv,p.shell,True,None,p.p)
        source=p.shell
        paint()
        self.assertFalse(cv.find_withtag("fit-hint"))
        p.navigation.offset=(2*cv.winfo_width(),0)
        paint()
        self.assertTrue(any("F" in cv.itemcget(i,"text") for i in cv.find_withtag("fit-hint")
                            if cv.type(i)=="text"))
        p.navigation.fit()
        paint()
        self.assertFalse(cv.find_withtag("fit-hint"))
        self.assertIs(p.shell,source)

    def test_print_cad_text_stays_readable_above_the_zoomed_pattern(self):
        self.app.module_buttons["局部试打"].invoke()
        p=self.app.print_page
        self.wait(p)
        p.set_layout("both")
        self.root.update()
        cv=p.plan
        for _ in range(4):
            cv.event_generate("<MouseWheel>",delta=120,
                              x=int(cv.winfo_width()*.61),y=int(cv.winfo_height()*.54))
            self.root.update()
        notes=[i for i in cv.find_all() if cv.type(i)=="text" and
               cv.itemcget(i,"text").startswith(("已选","原件选孔"))]
        self.assertEqual(len(notes),2)
        for item in notes:
            bg=cv.find_below(item)[0]
            self.assertEqual(cv.type(bg),"rectangle")
            self.assertIn("view-caption",cv.gettags(bg))
            x,y,u,v=cv.bbox(item)
            a,b,c,d=cv.bbox(bg)
            self.assertTrue(a<x and b<y and c>u and d>v)

    def test_print_plan_keeps_world_point_and_mesh_turns_independently(self):
        self.app.module_buttons["局部试打"].invoke()
        p=self.app.print_page
        self.wait(p)
        self.assertIsNotNone(p.trial)
        p.set_layout("both")
        self.root.update()
        trial=p.trial
        from board_shell.ui_print_canvas import world
        original=world(p,131,101)
        visible=p.plan.find_all()
        hits=list(p.hit)
        p.plan.event_generate("<MouseWheel>",x=131,y=101,delta=120)
        self.root.update()
        for old,new in zip(original,world(p,131,101)):
            self.assertAlmostEqual(old,new)
        self.assertTrue(set(visible) & set(p.plan.find_all()), "recreated the entire drawing")
        edge=p.plan.find_withtag("trial-part")[0]
        old_xy=p.plan.coords(edge)
        self.assertGreater(len(old_xy),1)
        p.plan_nav.fit()
        self.root.update()
        self.assertIn(edge,p.plan.find_all())
        for i,(a,b) in enumerate(zip(old_xy,p.plan.coords(edge))):
            target=(131,101)[i%2]
            self.assertAlmostEqual(a-target,(b-target)*1.25,places=5)
        self.assertEqual(len(hits),len(p.hit))
        self.gesture(p.plan,lambda:p.zoom_scale)
        self.gesture(p.model,lambda:p.mesh_zoom,True)
        self.assertIs(p.trial,trial)
        self.assertEqual(len(p.trial.report["holes"]),4)

    def test_layout_solid_keeps_every_box_edge_with_fewer_canvas_objects(self):
        from board_shell.ui_layout import open_layout
        p = open_layout(self.app)
        self.wait(p)
        # Identical bounds make the twelve dashed shell edges a geometric reference.
        p.scene = dict(p.scene, fixed=[dict(board="A", ref="fixture", box=p.scene["box"])])
        p.report = None
        p.show_fixed.set(True)
        p.switch_view()
        lines = [i for i in p.canvas.find_all() if p.canvas.type(i) == "line"]
        def edges(ids):
            result = []
            for i in ids:
                xy = p.canvas.coords(i)
                points = list(zip(xy[::2], xy[1::2]))
                result.extend(sorted(pair) for pair in zip(points, points[1:]))
            return sorted(result)
        wall = [i for i in lines if p.canvas.itemcget(i, "dash")]
        solid = [i for i in lines if i not in wall]
        self.assertEqual(len(edges(wall)), 12)
        self.assertEqual(edges(solid), edges(wall))
        self.assertLessEqual(len(solid), 4)

    def test_iso_navigation_combines_a_burst_and_flushes_the_correct_view(self):
        from unittest.mock import patch
        from board_shell.ui_layout import open_layout
        p = open_layout(self.app)
        self.wait(p)
        p.switch_view()
        self.root.update()
        c = p.canvas
        def snapshot():
            return [(c.type(i), c.coords(i), c.itemcget(i, "text") if c.type(i) == "text" else "")
                    for i in c.find_all()]
        first = snapshot()
        with patch.object(c, "delete", wraps=c.delete) as clear:
            for _ in range(12):
                c.event_generate("<MouseWheel>", delta=-30, x=164, y=131)
            c.event_generate("<ButtonPress-2>", x=150, y=125)
            for i in range(15):
                c.event_generate("<B2-Motion>", x=150+i*3, y=125+i)
            c.event_generate("<ButtonRelease-2>", x=195, y=140)
            self.assertGreater(p.iso_zoom, 1.)
            self.assertNotEqual(p.yaw, 32.)
            self.assertLessEqual(clear.call_count, 1)
            limit = time.monotonic() + 2
            while not clear.call_count and time.monotonic() < limit:
                self.root.update()
                time.sleep(.005)
            self.assertEqual(clear.call_count, 1)
        last = snapshot()
        self.assertNotEqual(first, last)
        p.paint()
        self.assertEqual(snapshot(), last)
        c.event_generate("<MouseWheel>", delta=-120, x=175, y=158)
        p.switch_view()
        plan = snapshot()
        self.assertTrue(p.to_uv)
        time.sleep(.04)
        self.root.update()
        self.assertEqual(snapshot(), plan)
        p.switch_view()
        c.event_generate("<MouseWheel>", delta=-120, x=175, y=158)
        self.assertTrue(p.close())
        time.sleep(.04)
        self.root.update()

    def test_layout_plan_tracks_world_coordinates_and_iso_fits(self):
        from board_shell.ui_layout import open_layout
        p=open_layout(self.app)
        self.wait(p)
        self.assertFalse(p.iso)
        scene=p.scene
        self.gesture(p.canvas,lambda:p.plan_zoom)
        before=p.to_uv(134,126)
        p.canvas.event_generate("<MouseWheel>",x=134,y=126,delta=120)
        self.root.update()
        for a,b in zip(before,p.to_uv(134,126)):
            self.assertAlmostEqual(a,b)
        p.switch_view()
        self.gesture(p.canvas,lambda:p.iso_zoom,True)
        self.assertIs(p.scene,scene)

    def test_curve_switch_keeps_findings_and_resets_camera(self):
        self.app.curve_button.invoke()
        p=self.app.curve_page
        self.wait(p)
        self.gesture(p.canvas,lambda:p.magnification)
        p.canvas.event_generate("<MouseWheel>",x=82,y=163,delta=120)
        self.root.update()
        self.assertFalse(p.focus_row)
        p.set_plane("XY")
        self.assertEqual(p.magnification,1)
        self.assertEqual(p.navigation.offset,(0.,0.))

    def test_service_cross_section_assembly_and_coupon(self):
        self.app.service_button.invoke()
        p=self.app.service_page
        self.wait(p)
        p.model_btn.invoke()
        self.wait(p)
        self.assertTrue(p.result)
        cv=p.canvas
        self.root.update()
        ids=cv.find_all()
        before=cv.coords(ids[0])
        cv.event_generate("<MouseWheel>",x=123,y=117,delta=120)
        self.root.update()
        self.assertTrue(ids==cv.find_all(),"recalculated section while only changing zoom")
        for i,(a,b) in enumerate(zip(before,cv.coords(ids[0]))):
            target=(123,117)[i%2]
            self.assertAlmostEqual(b-target,(a-target)*1.25,places=5)
        p.navigation.fit()
        for a,b in zip(before,cv.coords(ids[0])):
            self.assertAlmostEqual(a,b,places=5)
        self.gesture(p.canvas,lambda:p.scale_plan)
        p.display_btn.invoke()
        self.wait(p)
        self.gesture(p.canvas,lambda:p.scale3d,True)
        p.trials_btn.invoke()
        self.wait(p)
        self.assertTrue(p.job.trials)
        self.gesture(p.c3,lambda:p.zoom3,True)

    def test_imported_mesh_and_actual_section_follow_pointer(self):
        from board_shell.ui_mesh import preview_request
        a=self.app
        model={"triangles_mm":[[[0,0,0],[3,0,0],[0,3,3]]],"bounds_mm":{"min":[0,0,0],"max":[3,3,3]}}
        opts={"units":"mm","axis":"z","level_mm":1,"max_chord_error_mm":.02}
        panel={"areas":[{"id":"A","layer":"section","points":[[0,0],[3,0],[0,2],[0,0]]}],"holes":[]}
        a._install_panel(ROOT/"test.stl",panel,"stl",model,opts)
        a.tabs.select(a.model_tab)
        self.root.update()
        cv=a.model_canvas
        self.gesture(cv,lambda:a.model_zoom,True)
        points=cv.coords("mesh-section")
        self.assertTrue(points)
        cv.event_generate("<MouseWheel>",delta=-120,x=222,y=131)
        self.root.update()
        for i,(u,v) in enumerate(zip(points,cv.coords("mesh-section"))):
            anchor=(222,131)[i%2]
            self.assertAlmostEqual((u-anchor)*a.model_zoom,v-anchor,places=5)
        cv.event_generate("<ButtonPress-2>",x=100,y=120)
        cv.event_generate("<B2-Motion>",x=171,y=135)
        cv.event_generate("<ButtonRelease-2>",x=171,y=135)
        self.assertIsNotNone(a.model_orbit)
        self.assertAlmostEqual(a.model_orbit[0],45.-71*.45)
        self.assertNotEqual(points,cv.coords("mesh-section"))
        a.model_nav.zoom_at(451,329,100.)
        request=preview_request(a,cv.winfo_width(),cv.winfo_height())
        self.assertLessEqual(request["width"]*request["height"],1900000)
        a.section_button.invoke()
        self.gesture(cv,lambda:a.model_zoom)
        self.assertIs(a.panel,panel)
        self.assertIs(a.stl_options,opts)

    def test_bench_inspection_gestures_preserve_report(self):
        from board_shell.ui_bench import open_bench
        p=open_bench(self.app)
        self.wait(p)
        self.assertTrue(p.report)
        report=p.report
        self.gesture(p.canvas,lambda:p.plan_zoom)
        self.assertIs(p.report,report)

    def test_module_holes_keep_coordinates_when_navigating(self):
        from board_shell.ui_layout import open_layout
        from board_shell.layout import manual_scene
        p=open_layout(self.app)
        self.wait(p)
        p.load(manual_scene([96,86,36]),None,"空内腔")
        p.new_button.invoke()
        e=p.editor
        e.array_button.invoke()
        self.root.update()
        markers=e.canvas.coords("s0")
        self.assertTrue(markers)
        self.gesture(e.canvas,lambda:e.navigation.value)
        self.assertEqual(markers,e.canvas.coords("s0"))
        p.cancel_editor()

    def test_front_window_comparison_projections_share_camera(self):
        from board_shell.ui_cohousing import open_study
        p=open_study(self.app)
        port=dict(orientation_passed=True,recess_passed=True,passed=True,ref="J1",fit_passed=True,
                  margins_mm={"left":2,"right":2,"top":2,"bottom":2},
                  opening_uz_mm=[0,0,20,10],envelope_uz_mm=[2,2,18,8])
        p.result={"limits":{"boards":{"B":{"port":port}}},"after":{},"selected":{"window":None}}
        p.view="B"
        self.root.update()
        p.reveal_result()
        self.root.update()
        self.gesture(p.plot,lambda:p.navigation.value)
        p.result=None

    def test_closing_layout_while_caller_holds_it_cannot_defer_tk_to_worker(self):
        import gc
        import weakref
        from board_shell.ui_layout import open_layout
        p=open_layout(self.app)
        self.wait(p)
        p.switch_view()
        self.root.update()
        ref=weakref.ref(p)
        p.close()
        self.root.update()
        gc.collect()
        del p
        self.assertIsNone(ref(),"layout still waits for a background collection")

    def test_whole_dome_after_fast_wheel_and_orbit(self):
        from board_shell.ui import stl_settings
        from board_shell.stl import read_stl,slice_stl
        path=ROOT/"samples/curved/dome.stl"
        a=self.app
        model=read_stl(path,"mm")
        panel=slice_stl(model,"z",20.57)
        a._install_panel(path,panel,"stl",model,stl_settings("mm","z",20.57,.02))
        a.tabs.select(a.model_tab)
        self.root.update()
        cv=a.model_canvas
        def settled():
            end=time.monotonic()+12
            while time.monotonic()<end:
                self.root.update()
                if (cv.find_withtag("mesh-solid") and a.mesh_cache and
                        a.mesh_cache[0]==a._mesh_preview_current_key and not getattr(a,"_next_motion",None)):
                    return a.mesh_cache[2]
                time.sleep(.005)
            self.fail("mesh never settled")
        self.assertEqual(settled()["face_count"],len(model["triangles_mm"]))
        for i in range(11):
            cv.event_generate("<MouseWheel>",delta=-120,x=400,y=163)
            self.root.update()
        cv.event_generate("<ButtonPress-2>",x=53,y=41)
        for i in range(14):
            cv.event_generate("<B2-Motion>",x=53+i*4,y=41+i)
            self.root.update()
        cv.event_generate("<ButtonRelease-2>",x=105,y=54)
        frame=settled()
        self.assertEqual(frame["face_count"],len(model["triangles_mm"]))
        from board_shell.ui_mesh import preview_request,_section_points
        expected=preview_request(a,cv.winfo_width(),cv.winfo_height())
        self.assertEqual(frame["key"],expected["key"])
        for u,v in zip(cv.coords("mesh-section"),_section_points(expected,a.stl_options)):
            self.assertAlmostEqual(u,v)
        a.section_button.invoke()
        self.root.update()
        self.assertFalse(cv.find_withtag("mesh-solid"))

    def test_drag_then_quick_pan_never_counts_as_fit_on_the_main_drawing(self):
        a=self.app
        cv=a.canvas
        a.pcb={"outline":[(0.,0.),(80.,0.),(80.,60.),(0.,60.)],"holes":[]}
        a._draw()
        self.root.update()
        self.assertTrue(cv.winfo_ismapped())
        a._zoom_view(2,120,99)
        for at in (1000,1230):
            cv.event_generate("<ButtonPress-2>",x=120,y=99,time=at)
            cv.event_generate("<B2-Motion>",x=147,y=118,time=at+30)
            cv.event_generate("<ButtonRelease-2>",x=147,y=118,time=at+60)
        self.assertFalse(a.viewport.auto_fit)
        for at in (2000,2180):
            cv.event_generate("<ButtonPress-2>",x=120,y=99,time=at)
            cv.event_generate("<ButtonRelease-2>",x=120,y=99,time=at+40)
        self.assertTrue(a.viewport.auto_fit)

    def test_ctrl_pan_after_projection_change_does_not_fit_the_solid(self):
        from board_shell.ui_layout import open_layout
        p=open_layout(self.app)
        self.wait(p)
        c=p.canvas
        c.event_generate("<ButtonPress-2>",x=100,y=120,time=1000)
        c.event_generate("<ButtonRelease-2>",x=100,y=120,time=1040)
        p.switch_view()
        c.event_generate("<MouseWheel>",delta=-120,x=100,y=120,time=1080)
        z=p.iso_zoom
        x,y=p.navigation.offset
        self.assertGreater(z,1.)
        c.event_generate("<Control-ButtonPress-2>",x=100,y=120,time=1220)
        c.event_generate("<Control-B2-Motion>",x=137,y=97,time=1250)
        c.event_generate("<Control-ButtonRelease-2>",x=137,y=97,time=1320)
        self.assertAlmostEqual(p.iso_zoom,z)
        self.assertAlmostEqual(p.navigation.offset[0],x+37)
        self.assertAlmostEqual(p.navigation.offset[1],y-23)
