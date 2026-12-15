"""Public checks on service space with a real A/B review and manual assemblies."""
import unittest
from pathlib import Path

from board_shell.core import ValidationError
from board_shell.curve_study import analyse
from board_shell.service import assess

ROOT = Path(__file__).resolve().parents[1]
DUAL = ROOT / "samples/layout/dual"
DOME = ROOT / "samples/curved/dome-clear.stl"


class ServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pair = analyse(DOME, "mm", review=DUAL)

    def test_after_static_clear_a_solid_front_still_blocks_both_ports(self):
        self.assertEqual(self.pair.report["counts"], {"clear": 28})
        d = assess(self.pair, "J1")
        self.assertEqual(d["axes"], "XZ")
        self.assertEqual(d["window_mm"], [34.26, 7.6, 48.82, 25.4])
        for r, x in zip(d["rows"], (40.04, 43.04), strict=True):
            self.assertEqual(r["shell"], "blocked")
            self.assertAlmostEqual(r["datum_mm"][0], x, places=5)
            self.assertAlmostEqual(r["datum_mm"][1], 27.4, places=5)
            self.assertEqual(r["peer_hits"], [dict(board=r["board"], ref="PCB", state="touch", travel_mm=0.)])
            self.assertGreater(r["travel_mm"], 0)
            self.assertLess(r["travel_mm"], 42)
            self.assertAlmostEqual(r["point_mm"][1], 27.4-r["travel_mm"], places=5)
            self.assertEqual(r["source"], "review")
            self.assertEqual(r["state"], "blocked")

    def test_service_profiles_can_follow_a_board_or_remove_a_battery(self):
        items = [dict(ref="电池", board="B", box=[40,40,10,50,48,20]),
                 dict(ref="A专用", board="A", box=[36,40,10,39,48,20]),
                 dict(ref="线槽", box=[32,40,10,34,48,20]),
                 dict(ref="螺帽", board="B", box=[44,43,23,46,45,25])]
        s = analyse(DOME,"mm",items=items)
        for d in ("-X","+X","-Y","+Y","-Z","+Z"):
            r = assess(s,"电池",direction=d,kind="extract",reserve=1.)
            self.assertEqual(r["axes"],"XYZ".replace(d[1],""))
            row = r["rows"][0]
            box = row["sweep_mm"]
            self.assertTrue(all(box[i]<=value<=box[i+3] for i,value in enumerate((45,44,15))))
            if d == "-X":
                self.assertEqual(row["peer_hits"][0]["ref"],"线槽")
                self.assertEqual(row["peer_hits"][0]["travel_mm"],6.)
                self.assertEqual(len(row["peer_hits"]),1)
                self.assertEqual(r["window_mm"], [39.,9.,49.,21.])
        hit = assess(s,"电池",kind="tool",direction="+Z",size=[3,3])
        self.assertEqual(hit["rows"][0]["peer_hits"][0]["ref"],"螺帽")
        self.assertEqual(hit["rows"][0]["peer_hits"][0]["travel_mm"],3.)
        clear = assess(s,"电池",kind="tool",direction="+Z",size=[1,1],offset=[-3,0])
        self.assertFalse(clear["rows"][0]["peer_hits"])
        for bad in ({"direction":"F"}, {"size":[-1,2],"kind":"tool"}, {"kind":"tool"},
                    {"kind":"extract","size":[2,2]}, {"reserve":float("nan")}, {"offset":[7,0],"kind":"tool","size":[1,1]}):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                assess(s,"电池",**bad)

    def test_moving_the_B_envelope_does_not_move_A_or_change_the_proof(self):
        from copy import deepcopy
        start = deepcopy(self.pair.report)
        d = assess(self.pair,"J1",move_b=.5)
        self.assertEqual(d["window_mm"],[34.26,7.6,49.32,25.4])
        a,b = d["rows"]
        self.assertEqual(a["body_mm"], next(i["box"] for i in start["rows"] if i["board"]=="A" and i["ref"]=="J1"))
        self.assertAlmostEqual(b["datum_mm"][0],43.54,places=5)
        self.assertAlmostEqual(b["body_mm"][0],38.46,places=5)
        self.assertAlmostEqual(b["fixed_margin_mm"],.20,places=5)
        self.assertAlmostEqual(b["fixed_range_mm"][1],0,places=5)
        self.assertFalse(b["fixed_ok"])
        self.assertEqual(d["static_counts"],{"clear":28})
        self.assertTrue(d["hypothesis"])
        self.assertEqual(self.pair.report,start)
        self.assertEqual(assess(self.pair,"J1",move_b=74)["rows"][1]["static"],"hit")
        moved = assess(self.pair,"J1",move_b=100)
        self.assertEqual(moved["rows"][1]["static"],"outside")
        self.assertNotEqual(moved["static_counts"],{"clear":28})
        for kw in ({"move_b":True},{"move_b":.5,"direction":"?X"}):
            self.assertRaises(ValidationError,assess,self.pair,"J1",**kw)
        self.assertRaises(ValidationError,assess,self.pair,"PCB",move_b=1.)

    def test_shift_hits_d2_behind_connector_even_when_front_can_clear(self):
        d=assess(self.pair,"J1",move_b=2.)
        a,b=d["rows"]
        self.assertEqual(d["static_counts"],{"clear":28})
        self.assertFalse(a["body_conflicts"])
        self.assertEqual([i["ref"] for i in b["body_conflicts"]],["D2"])
        hit=b["body_conflicts"][0]
        self.assertEqual(hit["board"],"B")
        self.assertAlmostEqual(hit["overlap_mm"][0],.55,places=3)
        self.assertGreater(hit["overlap_mm"][1],1.29)
        self.assertNotIn("D2",[i["ref"] for i in b["peer_hits"]])
        self.assertEqual(b["state"],"blocked")
        self.assertFalse(assess(self.pair,"J1",move_b=1.4)["rows"][1]["body_conflicts"])
        outside=assess(self.pair,"J1",move_b=100.)["rows"][1]
        self.assertEqual(outside["mounting"],"outside")
        self.assertNotEqual(outside["state"],"clear")
