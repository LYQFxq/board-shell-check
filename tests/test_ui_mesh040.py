"""Opaque orthographic viewing geometry and UI state, independent of the checker."""
import copy
import time
import threading
from unittest import TestCase
from unittest.mock import patch

import test_ui_logic as hidden


class RasterTests(TestCase):
    def test_nearer_triangle_wins_per_pixel_not_by_face_center(self):
        from board_shell.ui_mesh import shade_mesh
        a=[(0,0,0),(10,0,10),(0,10,0)]
        b=[(0,0,5),(10,0,5),(0,10,5)]
        left=(a,80)
        right=(b,175)
        for data in ([left,right],[right,left]):
            image=shade_mesh(10,10,data)
            self.assertEqual(len(image),100)
            self.assertEqual(image[1*10+2],175)
            self.assertEqual(image[1*10+7],80)
            self.assertEqual(image[-1],0)

    def test_far_outside_and_degenerate_faces_are_clipped(self):
        from board_shell.ui_mesh import shade_mesh
        self.assertEqual(shade_mesh(5,5,[([(1,1,0)]*3,44),([(70,70,2),(90,50,4),(90,80,2)],123)]),bytes(25))
        with self.assertRaises(ValueError):
            shade_mesh(5000,5000,[])
        facing=[(-10,-10,2),(50,5,2),(-10,50,2)]
        self.assertEqual(set(shade_mesh(6,6,[(facing,5)])),{5})
        self.assertEqual(set(shade_mesh(6,6,[(facing[::-1],5)])),{5})

    def test_quad_has_no_shared_edge_cracks(self):
        from board_shell.ui_mesh import shade_mesh
        a=(0,0,1); b=(9,0,1); c=(9,9,1); d=(0,9,1)
        image=shade_mesh(9,9,[([a,b,c],44),([a,c,d],44)])
        self.assertEqual(set(image),{44})

    def test_different_views_are_signed_quarter_turns(self):
        from board_shell.ui_mesh import turn
        p=(5,8,2)
        self.assertEqual(turn(p,1),(-8,5,2))
        self.assertEqual(turn(p,2),(-5,-8,2))
        self.assertEqual(turn(p,3),(8,-5,2))
        self.assertEqual(turn(p,4),p)


class ModelTests(TestCase):
    setUp=hidden.HiddenStateTests.setUp
    install=hidden.HiddenStateTests.install
    compute=hidden.HiddenStateTests.compute

    def test_rotation_preserves_actual_section_and_pose(self):
        self.compute()
        a=self.app
        before=copy.deepcopy((a.stl_model,a.stl_options,a.config,a.result))
        c=a.model_canvas
        with patch.object(c,"winfo_width",return_value=710),patch.object(c,"winfo_height",return_value=420):
            a._draw_model()
            deadline=time.monotonic()+3
            while not c.find_withtag("mesh-solid") and time.monotonic()<deadline:
                a._poll_mesh_preview()
                self.root.update_idletasks()
                time.sleep(.01)
            first=c.coords("mesh-section")
            self.assertTrue(c.find_withtag("mesh-solid"), f"preview error={a._mesh_preview_error!r}, requested={a._mesh_preview_requested_key!r}")
            a.rotate_model_button.invoke()
            self.assertNotEqual(first,c.coords("mesh-section"))
            self.assertEqual(a.model_turn,1)
            for _ in range(3):
                a.rotate_model_button.invoke()
            self.assertEqual(first,c.coords("mesh-section"))
            a.section_button.invoke()
            self.assertTrue(a.rotate_model_button.instate(["disabled"]))
            self.assertFalse(c.find_withtag("mesh-solid"))
            self.assertEqual(before,(a.stl_model,a.stl_options,a.config,a.result))
            self.assertFalse(a.dirty)
            a._discard_panel()
            self.assertEqual(a.model_turn,0)
        self.assertEqual(before[0],self.model)
        self.assertEqual(before[1],self.options)
        self.native.assert_not_called()

    def test_replacing_model_never_accepts_the_previous_mesh_frame(self):
        a=self.app
        self.install()
        old=self.model
        new=copy.deepcopy(old)
        new["bounds_mm"]["max"][0]+=3
        c=a.model_canvas
        with patch.object(c,"winfo_width",return_value=710),patch.object(c,"winfo_height",return_value=420):
            a._draw_model()
            a._install_panel(self.path,copy.deepcopy(self.panel),"stl",new,dict(self.options))
            deadline=time.monotonic()+3
            while (not a.mesh_cache or a.mesh_cache[0][0]!=id(new)) and time.monotonic()<deadline:
                a._poll_mesh_preview()
                self.root.update_idletasks()
                time.sleep(.01)
            self.assertIsNotNone(a.mesh_cache)
            self.assertEqual(a.mesh_cache[0][0],id(new))
            self.assertTrue(c.find_withtag("mesh-solid"))

    def test_tk_event_loop_remains_responsive_while_preview_worker_is_busy(self):
        self.install()
        started=threading.Event()
        release=threading.Event()
        from board_shell.ui_mesh import prepare_preview as render
        def slow_preview(request,cancelled):
            started.set()
            release.wait(2)
            return render(request,cancelled)
        self.addCleanup(release.set)
        with patch("board_shell.ui_mesh.prepare_preview",side_effect=slow_preview):
            canvas=self.app.model_canvas
            with patch.object(canvas,"winfo_width",return_value=710),patch.object(canvas,"winfo_height",return_value=420):
                self.app._draw_model()
                self.assertTrue(started.wait(1))
                responsive=threading.Event()
                self.root.after(10,responsive.set)
                deadline=time.monotonic()+.5
                while not responsive.is_set() and time.monotonic()<deadline:
                    self.root.update()
                    time.sleep(.005)
                self.assertTrue(responsive.is_set(),"Tk event loop blocked by STL rendering")
