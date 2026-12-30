"""Check the fast outline filter against the original exhaustive segment predicate."""
import math
import random
import unittest
from unittest.mock import patch

from board_shell import core


def exhaustive(p):
    n = len(p)-1
    return any(core._segments_meet(p[i],p[i+1],p[j],p[j+1])
               for i in range(n) for j in range(i+2,n) if (i,j)!=(0,n-1))


class LargeOutline(unittest.TestCase):
    def test_long_regular_board_skips_disjoint_pairs(self):
        count = 0
        original = core._segments_meet
        def measure(*args):
            nonlocal count
            count += 1
            return original(*args)
        p = [(math.cos(i*math.pi/400)*33, math.sin(i*math.pi/400)*28) for i in range(800)]
        with patch.object(core, "_segments_meet", measure):
            actual = core.validate_outline([*p,p[0]])
        self.assertEqual(len(actual), 801)
        self.assertLess(count, len(p)*8)

    def test_tangent_slivers_and_crossings_match_all_pair_check(self):
        r = random.Random(72611)
        rings = [[(0,0),(18,0),(18,7),(12,7),(8,y),(6,8),(0,8)]
                 for y in (1e-5, 1e-8, 0, -1e-8, -1.)]
        for i in range(180):
            count = r.randrange(5,32)
            pts = [(r.uniform(3,17)*math.cos(a*math.tau/count),
                    r.uniform(3,17)*math.sin(a*math.tau/count)) for a in range(count)]
            if i%2:
                r.shuffle(pts)
            rings.append(pts)
        for points in rings:
            for p in (points, list(reversed(points))):
                closed = p+[p[0]]
                with self.subTest(vertices=len(p)):
                    if exhaustive(closed):
                        with self.assertRaisesRegex(core.ValidationError, "自交或重叠"):
                            core.validate_outline(closed)
                    else:
                        self.assertEqual(len(core.validate_outline(closed)),len(closed))

    def test_rectangle_distance_skips_remote_edges(self):
        from board_shell import obstacles, insertion
        p = tuple((33+33*math.cos(i*math.pi/400), 28+28*math.sin(i*math.pi/400))
                  for i in range(800))
        rect = ((80., 6.), (82., 6.), (82., 8.), (80., 8.))
        expected = obstacles._rectangle_polygon(rect, p)[1]
        insertion._planar.cache_clear()
        with patch.object(obstacles, "_distance_segment", wraps=core._distance_segment) as segment:
            actual = insertion._planar(rect, p)
        self.assertAlmostEqual(actual, expected, places=12)
        self.assertLess(segment.call_count, len(p))

    def test_irregular_polygon_and_small_gaps_match_exhaustive_distance(self):
        from board_shell import obstacles, insertion
        randomizer = random.Random(61802)
        original = [(0,0),(33,0),(33,30),(28,30),(28,6),(9,6),(9,30),(0,30)]
        outline = tuple((a[0]+(b[0]-a[0])*k/16, a[1]+(b[1]-a[1])*k/16)
                        for a, b in zip(original, original[1:]+original[:1]) for k in range(16))
        star = tuple(((20+(k%2)*11)*math.cos(k*math.tau/84),
                      (20+(k%2)*11)*math.sin(k*math.tau/84)) for k in range(84))
        rects = [(9+offset,7,8,4) for offset in (0.,1e-10,-1e-9,1e-5,.1)]
        rects += [(12,6,4,5),(27,29,1,1),(8,8,21,4),(-40,-40,80,80),(28,30,3,2)]
        rects += [(randomizer.uniform(-45,45),randomizer.uniform(-35,35),
                   randomizer.uniform(.01,12),randomizer.uniform(.01,15)) for _ in range(140)]
        for p in (outline,star,star[::-1]):
            for x, y, w, h in rects:
                rect = ((x,y),(x+w,y),(x+w,y+h),(x,y+h))
                with self.subTest(x=x, y=y):
                    self.assertAlmostEqual(insertion._planar(rect, p),
                                           obstacles._rectangle_polygon(rect, p)[1], places=11)
