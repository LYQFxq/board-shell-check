"""Circular openings in the chosen upright are separate from floor selections."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from board_shell.core import ValidationError
from board_shell.stl import read_stl,slice_stl
from board_shell.trial import inspect_part
from board_shell.trial_link import design
from board_shell.trial_wall import discover_wall
from board_shell.trial_export import save,replay

MODEL=Path(__file__).resolve().parents[1]/"samples/trial/wall-openings.stl"


class WallTests(TestCase):
    def test_select_one_vertical_circle_and_two_floor_holes_on_one_gauge(self):
        part=inspect_part(MODEL,"mm")
        wall=discover_wall(part)
        self.assertEqual([(h.label,round(h.u,3),round(h.v,3), round(h.diameter,3)) for h in wall.bores],
                         [("V1",60.,10.,4.2),("V2",87.,21.,6.4)])
        trial=design(part,"upright",["P1","P2"],wall_holes=["V2"])
        r=trial.report
        self.assertEqual(r["upright"]["omitted"],["V1"])
        self.assertEqual(r["upright"]["opening_count"],2)
        self.assertEqual(r["upright"]["measured_bores"][0]["label"],"V2")
        self.assertEqual(r["topology"]["connected_surface_shells"],1)
        with TemporaryDirectory() as d:
            out=save(part,trial,Path(d)/"gauge")
            result=read_stl(out["stl"],"mm")
            profile=slice_stl(result,"y",.75)
            self.assertEqual(len(profile["holes"]),1)
            self.assertEqual(len(slice_stl(result,"z",1.05)["holes"]),2)
            v=profile["holes"][0]
            self.assertAlmostEqual(v["x"],23.4,4)
            self.assertAlmostEqual(v["y"]+r["origin_mm"][0],87,4)
            self.assertAlmostEqual(v["diameter"],6.4,4)
            self.assertEqual(replay(part,out["json"]).data,trial.data)
        with self.assertRaises(ValidationError):
            design(part,"upright",["P1","P2"],wall_holes=["V3"])
