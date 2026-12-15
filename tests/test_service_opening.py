"""Derived models must still pass independently through the normal file readers."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from board_shell.curve_study import analyse
from board_shell.service import assess
from board_shell.service_opening import open_window
from board_shell.core import ValidationError
from board_shell.trial_output import volume

ROOT = Path(__file__).resolve().parents[1]
DUAL = ROOT / "samples/layout/dual"
DOME = ROOT / "samples/curved/dome-clear.stl"


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pair = analyse(DOME,"mm",review=DUAL)

    def test_readback_on_one_shell_rechecks_the_actual_cut_and_both_boards(self):
        before = hashlib.sha256(DOME.read_bytes()).hexdigest()
        ports = assess(self.pair,"J1")
        opened = open_window(self.pair, ports)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/"副本.stl"
            out.write_bytes(opened.data)
            s = analyse(out,"mm",review=DUAL)
            self.assertEqual(s.report["counts"],{"clear":28})
            self.assertAlmostEqual(volume(self.pair.mesh["triangles_mm"])-volume(s.mesh["triangles_mm"]),633.77,places=2)
            d = assess(s,"J1")
            for r in d["rows"]:
                self.assertEqual(r["shell"],"clear")
                self.assertEqual(r["state"],"touch")
            self.assertEqual(opened.after,d)
            self.assertEqual(before,hashlib.sha256(DOME.read_bytes()).hexdigest())

    def test_slicing_order_does_not_force_a_wider_window(self):
        for shift,expected in ((-1.2,47.62),(.5,49.32)):
            with self.subTest(shift=shift):
                before = assess(self.pair,"J1",move_b=shift)
                plan = open_window(self.pair,before)
                self.assertEqual(plan.window.blade_mm[3],expected)
                self.assertTrue(all(r["shell"]=="clear" for r in plan.after["rows"]))

    def test_a_smaller_tool_never_erases_the_reviewed_window_requirement(self):
        base=assess(self.pair,"J1",move_b=.5)
        small=assess(self.pair,"J1",kind="tool",size=[5.,6.],move_b=.5)
        self.assertEqual(small["window_mm"],base["window_mm"])
        self.assertEqual(small["rows"][1]["required_mm"],.70)
        self.assertTrue(small["rows"][1]["reference_window_mm"])
        self.assertFalse(small["rows"][1]["fixed_ok"])
        self.assertAlmostEqual(small["rows"][1]["datum_mm"][0],43.54,places=4)
        large=assess(self.pair,"J1",kind="tool",size=[15.,10.],offset=[1.,1.])
        self.assertGreater(large["window_mm"][2],base["window_mm"][2])
        self.assertTrue(all(i["window_face_mm"][0]<=i["face_mm"][0] for i in large["rows"]))
        result=open_window(self.pair,small)
        self.assertTrue(all(r["state"]=="clear" for r in result.after["rows"]))
        self.assertTrue(all(r["shell"]=="clear" for r in assess(result.window,"J1",move_b=.5)["rows"]))
