"""Check projected geometry independently of the on-screen frame times."""
import unittest

from board_shell.ui_plan_bores import draw_bores, overview_scale
from board_shell.ui_theme import BLUE, WASH


class Surface:
    def __init__(self):
        self.items = []

    def create_polygon(self, points, **opts):
        assert opts["tags"] == "bore" and opts["outline"] == ""
        self.items.append((opts["fill"], points))

    def create_oval(self, *bounds, **opts):
        assert opts == dict(fill=WASH, outline=BLUE, tags="bore")
        self.items.append(("oval", bounds))


class BoreProjection(unittest.TestCase):
    def test_small_boards_and_detailed_views_preserve_exact_ellipses(self):
        for count, zoom in ((4, 1.), (95, .15), (96, 4.01), (500, 32.)):
            self.assertIsNone(overview_scale(count, zoom))
        c = Surface()
        draw_bores(c, [(15,20,1,.25), (40,60,10,8)], None)
        self.assertEqual(c.items, [("oval", (14,19.75,16,20.25)), ("oval", (30,52,50,68))])

    def test_all_centres_survive_shuffled_groups_without_drawn_links(self):
        holes = [(11*(i%50)+.375, 9*(i//50)+.125, 2.2+i%3, 1.3)
                 for i in ((n*137)%500 for n in range(500))]
        c = Surface()
        draw_bores(c, holes, 1.)
        seen = []
        for color, points in c.items:
            self.assertIn(color, (BLUE, WASH))
            n, rem = divmod(len(points), 18)
            self.assertEqual(rem, 0)
            self.assertLessEqual(n, 32)
            starts = []
            for i in range(n):
                ring = points[17*i:17*(i+1)]
                starts.append(ring[0])
                self.assertEqual(ring[0], ring[-1])
                x,y,rx,ry = holes[len(seen)+i]
                inset = .5 if color == BLUE else -.5
                for u,v in ring:
                    self.assertAlmostEqual(((u-x)/(rx+inset))**2 + ((v-y)/(ry+inset))**2, 1.)
            self.assertEqual(points[17*n:], starts[::-1])
            if color == WASH:
                seen.extend(starts)
        self.assertEqual(len(seen), 500)
        self.assertEqual(len(set(seen)), 500)

    def test_overlapping_and_identical_holes_stay_separate_in_paint_order(self):
        c = Surface()
        draw_bores(c, [(20,23,3,3), (23,25,3,3), (23,25,3,3)], 1.)
        self.assertEqual(c.items, [
            ("oval", (17,20,23,26)), ("oval", (20,22,26,28)), ("oval", (20,22,26,28))])

    def test_scale_band_preserves_both_rings_during_pan_and_wheel(self):
        self.assertEqual(overview_scale(500, 1.), 1.)
        self.assertEqual(overview_scale(500, 1.25), 1.)
        self.assertNotEqual(overview_scale(500, 1.25**2), 1.)
        base, after = Surface(), Surface()
        draw_bores(base, [(20,10,3,2),(40,35,2,1)], 1.)
        draw_bores(after, [(23,16.5,3.75,2.5),(48,47.75,2.5,1.25)], 1.25)
        for (color, a), (tint, b) in zip(base.items, after.items, strict=True):
            self.assertEqual(color,tint)
            for (x,y),(u,v) in zip(a, b, strict=True):
                self.assertAlmostEqual(1.25*x-2,u)
                self.assertAlmostEqual(1.25*y+4,v)

    def test_tightly_spaced_dots_still_form_disjoint_fills_at_minimum_scale(self):
        c = Surface()
        # Projected neighbours can touch after rounding. Keep them out of the same fill.
        holes = [(1.5*(i%50), 1.5*(i//50), .18, .12) for i in range(500)]
        draw_bores(c, holes, 1.)
        self.assertLess(len(c.items), 100)
        centres = []
        for kind, points in c.items:
            self.assertEqual(kind, BLUE)
            n = len(points)//18
            part = [(round(points[i*17][0]-.8, 6), points[i*17][1]) for i in range(n)]
            for i,(x,y) in enumerate(part):
                self.assertTrue(all(abs(x-u)>1.6 or abs(y-v)>1.6 for u,v in part[:i]))
            centres.extend(part)
        self.assertCountEqual(centres, [(x,y) for x,y,_,_ in holes])

    def test_mixed_edge_large_and_subpixel_projections(self):
        c = Surface()
        draw_bores(c, [(1,2,.4,.1), (12,20,.4,.2), (9,8,7,2), (20,30,2,0),
                       (7,5,2,1.9), (20,5,2,1.9)], 1.)
        self.assertEqual([kind for kind,_ in c.items], [BLUE,"oval","oval",BLUE,WASH])
        self.assertEqual(c.items[1][1], (2,6,16,10))
        self.assertEqual(c.items[2][1], (18,30,22,30))
