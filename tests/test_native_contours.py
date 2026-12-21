"""Native arcs use a conservative polygon, preserving the original millimetre frame."""
import math
import unittest
from board_shell.core import ValidationError
from board_shell.eda import _parse_outline


class NativeContourTests(unittest.TestCase):
    def test_circle_contains_nominal_rim_with_bounded_error(self):
        points = _parse_outline([["CIRCLE", 1250, -275, 1000]])
        self.assertEqual(points[0],points[-1])
        self.assertLessEqual(len(points),513)
        cx,cy = 31.75,-6.985
        for a,b in zip(points,points[1:]):
            r = abs((a[0]-cx)*(b[1]-cy)-(a[1]-cy)*(b[0]-cx))/math.dist(a,b)
            self.assertAlmostEqual(r,25.4,places=7)
            self.assertLessEqual(math.dist(a,(cx,cy)),25.420001)
        self.assertAlmostEqual(max(x for x,y in points),cx+25.4,places=6)
        for source in (["CIRCLE",0,0,0],["CIRCLE",0,0,-10],["CIRCLE",0,0,10,0]):
            with self.assertRaises(ValidationError):
                _parse_outline([source])

    def test_mixed_arc_orientation_and_reversed_path(self):
        for cmd in ("ARC", "CARC"):
            ccw=_parse_outline([[0,0,"L",2000,0,2000,1000,cmd,180,0,1000,"L",0,0]])
            cw=_parse_outline([[0,0,"L",0,1000,cmd,-180,2000,1000,"L",2000,0,0,0]])
            self.assertEqual(len(cw),len(ccw))
            self.assertGreaterEqual(max(y for x,y in ccw),50.8-1e-7)
            for a,b in zip(ccw,reversed(cw)):
                self.assertLess(math.dist(a,b),1e-7)
                if a[1]>25.4+1e-7:
                    self.assertTrue(25.4 <= math.dist(a,(25.4,25.4)) <= 25.420001)

    def test_inward_notch_is_not_cut_deeper_than_measured(self):
        p=_parse_outline([[0,0,"L",4000,0,4000,2000,3000,2000,"ARC",-180,1000,2000,"L",0,2000,0,0]])
        self.assertTrue(25.4-1e-7<=min(y for x,y in p if 25.4<x<76.2)<=25.420001)
        for bad in ([0,0,"ARC",0,100,100,"L",0,0], [0,0,"ARC",360,2,1,"L",0,0],
                    [0,0,"ARC",100,100], [0,0,"L",2,1,"ARC",90,3,1,0,0],
                    [0,0,"ARC",False,5,10,"L",0,0], [0,0,"ARC",-180,4,1,"L",1,10]):
            with self.subTest(bad=bad),self.assertRaises(ValidationError):
                _parse_outline([bad])
