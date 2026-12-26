"""Compare binary STL turn frames and their final display with the reference."""
from pathlib import Path
import hashlib
import time
import tkinter as tk
import unittest

from board_shell.tray import _decoded
from board_shell.trial_render import raster
from board_shell.ui_trial_preview import TrialPreview

SHELL=Path(__file__).resolve().parents[1]/"samples/curved/dome.stl"


class MotionPreview(unittest.TestCase):
    def test_binary_view_keeps_full_precision_when_rotation_stops(self):
        import gc
        gc.collect()
        root=tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        canvas=tk.Canvas(root)
        view=TrialPreview(canvas)
        raw=SHELL.read_bytes()
        original=hashlib.sha256(raw).digest()
        for angle in (17,43,115):
            view.show(raw,(550,350),(275,175),9,angle,-31,1.1)
        end=time.monotonic()+10
        while time.monotonic()<end:
            root.update()
            if not (view.running or view.settle_id or view.pending):
                break
            time.sleep(.004)
        self.assertIsNotNone(view.photo,canvas.itemcget("trial-frame","text") if not view.photo else "")
        self.assertEqual(len(canvas.find_withtag("trial-frame")),1)
        self.assertEqual((view.photo.width(),view.photo.height()),(550,350))
        ppm=root.tk.call(str(view.photo),"data","-format","ppm")
        expected=raster(_decoded(raw),550,350,115,-31,9,orbit_zoom=1.1)
        self.assertEqual(hashlib.sha256(ppm[-len(expected):]).digest(),hashlib.sha256(expected).digest())
        self.assertEqual(hashlib.sha256(raw).digest(),original)
        view.clear()
        self.assertFalse(canvas.find_withtag("trial-frame"))

    def test_motion_respects_pose_depth_and_background(self):
        from board_shell.motion_mesh import MotionMesh
        import threading
        raw=SHELL.read_bytes()
        model=MotionMesh(raw)
        for yaw,pitch,zoom in ((24,-42,1.),(117,33,1.6),(250,89,.8)):
            shift=(27.5,-18.)
            quick=model.fast(300,210,7,yaw,pitch,zoom,threading.Event(),shift)
            if quick is None:
                self.skipTest("No Windows memory surface available. Reference rendering remains active.")
            expected=raster(_decoded(raw),300,210,yaw,pitch,7,orbit_zoom=zoom,offset=shift)
            self.assertEqual(len(quick),len(expected))
            mask=lambda rgb:{i for i in range(0,len(rgb),3) if rgb[i]!=246}
            a,b=mask(quick),mask(expected)
            self.assertGreater(len(a & b)/len(a | b),.98)
            self.assertLess(sum(abs(x-y) for x,y in zip(quick,expected))/len(quick),2.5)

    def test_indexed_mesh_matches_full_reference_in_four_rotations(self):
        """Asymmetric overlapping faces catch reversed depth, pan and quarter-turn lighting."""
        import threading
        from types import SimpleNamespace as Obj
        from board_shell.ui_mesh import preview_request, prepare_preview, _software, _ppm
        # Ensure the fast path is selected, but keep the software reference cheap.
        tri=[((5.,8.,0.),(20.,8.,.5),(10.,17.,1.)),
             ((6.,9.,2.),(9.,11.,7.),(19.,7.,3.)),
             ((16.,9.,1.),(9.,15.,7.),(8.,9.,.5))]
        tiny=((5.,7.,0.),(5.01,7.,0.),(5.,7.01,0.))
        mesh=dict(bounds_mm=dict(min=[5,7,0],max=[20,17,7]),triangles_mm=tri+[tiny]*800)
        a=Obj(stl_model=mesh,_px=lambda x:x,model_fit=None,model_nav=Obj(offset=(18.5,-13.)),
              wireframe=Obj(get=lambda:False))
        for q,(yaw,pitch,zoom) in enumerate(((28,-42,1.2),(112,33,1.5),(270,85,.93),(328,-6,1.1))):
            a.model_turn=q
            a.model_orbit=(yaw,pitch)
            a.model_zoom=zoom
            req=preview_request(a,330,244)
            stop=threading.Event()
            fast=prepare_preview(req,stop)
            if not fast["native"]:
                self.skipTest("Windows bitmap not available")
            levels,_=_software(req,stop)
            expected=_ppm(levels,330,244)
            got=fast["ppm"]
            self.assertEqual(len(got),len(expected))
            u,v=got[-330*244*3:],expected[-330*244*3:]
            mask=lambda raw:{k for k in range(0,len(raw),3) if raw[k]!=248}
            rendered,reference=mask(u),mask(v)
            self.assertGreater(len(reference),250)
            self.assertGreater(len(rendered & reference)/len(rendered | reference),.975,q)
            self.assertLess(sum(abs(u[k]-v[k]) for k in reference)/len(reference),2.5,q)

    def test_hidden_wire_edges_stay_hidden_in_native_inspection(self):
        from board_shell.ui_mesh import preview_request, prepare_preview
        from types import SimpleNamespace as Obj
        import threading
        front=((0,5,0),(10,5,0),(5,5,10))
        behind=((4,0,3),(6,0,3),(5,0,6))
        def frame(back):
            mesh=dict(triangles_mm=[front,back]*400,bounds_mm=dict(min=[0,0,0],max=[10,5,10]))
            app=Obj(stl_model=mesh,_px=lambda x:x,model_fit=None,model_nav=Obj(offset=(1.,3.)),
                    wireframe=Obj(get=lambda:True),model_turn=0,model_orbit=(0.,0.),model_zoom=1.)
            req=preview_request(app,360,300)
            if req["buffer"] is None:
                import sys
                if sys.platform!="win32":
                    self.skipTest("Windows bitmap not available")
                self.fail("Wireframe did not request accelerated projection")
            image=prepare_preview(req,threading.Event())
            if not image["native"]:
                self.skipTest("Windows bitmap not available")
            pixels=image["ppm"][-360*300*3:]
            return {k for k in range(0,len(pixels),3) if pixels[k]!=248}
        visible=frame(front)
        self.assertGreater(len(visible),240)
        self.assertEqual(visible,frame(behind))
        self.assertGreater(len(frame(tuple((x,6,z) for x,y,z in behind))),len(visible)+30)
