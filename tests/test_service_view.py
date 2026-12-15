"""True 3D uses current component coordinates and one board. Orthographic zoom is stable."""
import math
import unittest
from pathlib import Path
from board_shell.curve_study import analyse
from board_shell.service import assess
from board_shell.service_opening import open_window
from board_shell.service_view import scene,projection,render

ROOT=Path(__file__).resolve().parents[1]


class View(unittest.TestCase):
    def test_view_at_B_keeps_conflict_transform_and_display_mesh_linked(self):
        s=analyse(ROOT/"samples/curved/dome-clear.stl","mm",review=ROOT/"samples/layout/dual")
        result=assess(s,"J1",move_b=2.)
        b=scene(s,result,1)
        a=scene(s,result,0)
        self.assertEqual(len(b.members),14)
        self.assertTrue(all(m["board"]=="B" for m in b.members))
        self.assertEqual([m["ref"] for m in b.members if m["role"]=="conflict"],["D2"])
        self.assertEqual([m["box"] for m in b.members if m["role"]=="selected"],[result["rows"][1]["body_mm"]])
        self.assertFalse([m for m in a.members if m["role"]=="conflict"])
        self.assertNotEqual(a.sweep,b.sweep)
        v=projection(b,490,355,10,21,1.12)
        w=projection(b,490,355,100,21,1.12)
        self.assertAlmostEqual(v.scale,w.scale)
        self.assertNotEqual(v.point((1,2,3)),w.point((1,2,3)))
        image=render(b,v,"xray")
        self.assertTrue(image.startswith(b"\x89PNG"))
        self.assertEqual(len({image,render(b,v,"body"),render(b,v,"shell")}),3)
        with self.assertRaises(ValueError):
            render(b,v,"bad")
        cut=open_window(s,result)
        model=scene(cut.window,cut.after,1)
        self.assertIs(model.triangles,cut.window.mesh["triangles_mm"])
        self.assertEqual(model.sweep,b.sweep)
        self.assertNotEqual(render(b,v,"shell"),render(model,v,"shell"))
