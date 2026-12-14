"""Check real canvas coordinates, rendered STL screen vertices and model state."""
import math
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from board_shell import trial_render
from board_shell.ui_layout_plot import _isometric


class WireCanvas:
    def __init__(self):
        self.lines = []

    def create_line(self, *coords, **kw):
        self.lines.append(coords)

    def create_text(self, *coords, **kw):
        pass


def wall_height(yaw, zoom=1.):
    canvas=WireCanvas()
    w=SimpleNamespace(canvas=canvas,yaw=yaw,pitch=27,scene={"box":[18,18,0,102,82,32],"fixed":[]},
                      show_fixed=SimpleNamespace(get=lambda:False),report=None,px=lambda n:n,iso_zoom=zoom)
    _isometric(w,772,434)
    x,y,X,Y=canvas.lines[0]
    return math.hypot(X-x,Y-y)


class CameraTests(unittest.TestCase):
    def test_same_vertical_edge_is_constant_for_every_yaw(self):
        for zoom in (.6,1.,1.44):
            heights=[wall_height(a,zoom) for a in range(0,361,5)]
            self.assertLess(max(heights)-min(heights),1e-8)
            self.assertAlmostEqual(heights[0],wall_height(0)*zoom)

    def test_mesh_uses_fixed_center_and_scale_during_rotation(self):
        # Two asymmetric sides and their opposites to make either winding visible.
        a=(21.,3.,0.)
        b=(21.,3.,20.)
        c=(112.,3.,0.)
        d=(21.,57.,0.)
        tris=[(a,b,c),(a,c,b),(a,b,d),(a,d,b)]
        def height(angle,zoom):
            seen=[]
            def capture(w,h,faces):
                for vertices,_ in faces:
                    seen.extend(math.dist(p[:2],q[:2]) for p in vertices for q in vertices
                                if abs(p[0]-q[0])<1e-8 and abs(p[1]-q[1])>1e-8)
                return bytearray(w*h)
            with patch.object(trial_render,'shade_mesh',capture):
                trial_render.raster(tris,440,300,angle,27,orbit_zoom=zoom)
            return min(seen)
        for zoom in (.75,1.,1.4):
            values=[height(a,zoom) for a in range(1,360,7) if a%90]
            self.assertLess(max(values)-min(values),1e-8)
            self.assertAlmostEqual(values[0],height(12,1.)*zoom)

    def test_horizontal_drag_does_not_touch_pitch_or_zoom(self):
        from board_shell.orbit import orbit_angles, zoom_step
        a,b=orbit_angles(36,24,92,2,sense=1)
        self.assertGreater(a,36)
        self.assertEqual(b,24)
        self.assertEqual(orbit_angles(36,24,1,40,sense=1)[0],36)
        self.assertEqual(zoom_step(1,0),1)
        self.assertAlmostEqual(zoom_step(zoom_step(1,120),-120),1)
        self.assertGreaterEqual(zoom_step(.4,-120),.4)
        self.assertLessEqual(zoom_step(4,120),4)

    def test_no_angle_dependent_scale_in_interactive_review(self):
        from board_shell.shared_preview import RENDERER
        self.assertNotIn('w/(xmax-xmin)',RENDERER)
        self.assertIn('Math.hypot(...size)',RENDERER)
        self.assertNotIn('scale=',RENDERER.split('area.onpointermove=',1)[1].split('area.onlostpointercapture',1)[0])
