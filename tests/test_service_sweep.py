"""A trace compares projections independently of a real shell and local contacts."""
import unittest
from pathlib import Path
from board_shell.core import ValidationError
from board_shell.curve_study import analyse
from board_shell.service import assess
from board_shell.service_opening import open_window
from board_shell.service_sweep import scan

ROOT=Path(__file__).resolve().parents[1]
DUAL=ROOT/"samples/layout/dual"
CURVE=ROOT/"samples/curved"


class Sweep(unittest.TestCase):
    def test_old_new_and_fixed_curve_are_separate_and_reproducible(self):
        study=analyse(CURVE/"dome-clear.stl","mm",review=DUAL)
        fixed=open_window(study,assess(study,"J1")).window
        data=scan(fixed,"J1",-3,2,.1)
        self.assertEqual(len(data["samples"]),51)
        self.assertEqual(data["source_sha256"],fixed.mesh["source_sha256"])
        rows=data["samples"]
        self.assertEqual(data["runs"]["original"],[[-3.,-1.7]])
        # Raw J1 mil coordinates put the -3 mm endpoint 0.00000036 mm under
        # the nominal reserve. Do not round a failing analytical margin to green.
        self.assertLess(rows[0]["reference_margin"],.7)
        self.assertFalse(assess(fixed,"J1",move_b=-3.)["rows"][1]["fixed_ok"])
        self.assertEqual(data["runs"]["reference"],[[-2.9,0.]])
        self.assertEqual(data["runs"]["shell"],[[-3.,0.]])
        self.assertEqual(data["runs"]["body"],[[-3.,1.4]])
        self.assertEqual(data["runs"]["overall"],[])
        self.assertEqual(rows[30]["shell"],"clear")
        self.assertEqual(rows[31]["shell"],"tight")
        self.assertEqual(rows[30]["overall"],"touch")
        self.assertFalse(rows[30]["hypothesis"])
        self.assertEqual(rows[45]["body"],"blocked")
        self.assertEqual(rows[45]["conflicts"],["D2"])
        self.assertTrue(rows[45]["hypothesis"])
        self.assertEqual(rows[50]["delta"],2.)
        for x in (0,13,30,45,50):
            sample=rows[x]
            item=assess(fixed,"J1",move_b=sample["delta"])["rows"][1]
            self.assertEqual(sample["shell"],item["shell"])
            self.assertEqual(sample["overall"],item["state"])
            self.assertEqual(sample["static"],item["static"])
            self.assertEqual(sample["reference_margin"],item["fixed_margin_mm"])
        self.assertEqual(data["runs"]["static"],[[-3.,2.]])

    def test_restrictions_and_sparse_nonuniform_last_segment(self):
        s=analyse(CURVE/"palm.stl","mm",items=[
            dict(board="B",ref="button",box=[16,4,5,25,17,14])])
        data=scan(s,"button",-.13,.12,.1,direction="+X")
        self.assertEqual([x["delta"] for x in data["samples"]],[-.13,-.03,.07,.12])
        self.assertIsNone(data["runs"]["reference"])
        self.assertIsNone(data["runs"]["original"])
        for lo,hi,step in ((0,0,1),(1,-1,1),(0,1,0),(0,20,.001),(0,float("nan"),.5)):
            self.assertRaises(ValidationError,scan,s,"button",lo,hi,step)
        self.assertRaises(ValidationError,scan,s,"bad",-1,1,.2)
