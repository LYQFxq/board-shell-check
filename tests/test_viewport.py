"""View transformations must preserve engineering positions and pointer anchors."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))
from board_shell.viewport import Viewport


class ViewportTests(unittest.TestCase):
    def test_fit_and_inverse_for_negative_coordinates(self):
        view=Viewport();view.fit((-30,-20,100,80),900,500)
        for point in ((-30,-20),(12.34,56.78),(100,80)):
            actual=view.world(*view.screen(*point,900,500),900,500)
            for a,b in zip(actual,point):self.assertAlmostEqual(a,b)

    def test_zoom_keeps_world_point_under_pointer_and_pan_is_screen_only(self):
        view=Viewport();view.fit((0,0,120,100),900,500)
        original=view.world(240,180,900,500)
        view.zoom_at(2,240,180,900,500)
        for a,b in zip(original,view.world(240,180,900,500)):self.assertAlmostEqual(a,b)
        before=view.screen(15,35,900,500);view.pan(20,-30)
        self.assertAlmostEqual(view.screen(15,35,900,500)[0],before[0]+20)
        self.assertAlmostEqual(view.screen(15,35,900,500)[1],before[1]-30)
        self.assertFalse(view.auto_fit)

    def test_invalid_zoom_does_not_corrupt_view(self):
        view=Viewport();before=vars(view).copy()
        for factor in (0,-1,float('nan'),float('inf')):view.zoom_at(factor,1,2,3,4)
        self.assertEqual(vars(view),before)
