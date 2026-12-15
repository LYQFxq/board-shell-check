"""Dimension notes are linked to immutable local coupons, not a global clearance."""
from pathlib import Path
import json
import tempfile
import unittest
from board_shell.core import ValidationError
from board_shell.curve_study import analyse
from board_shell.service_project import plan,demo_zones
from board_shell.service_feedback import capture,save_note,load_note,review_note,measurements

ROOT = Path(__file__).resolve().parents[1]
DUAL = ROOT/"samples/layout/dual"
MODELS = ROOT/"samples/curved"
SETUP = dict(machine="验证机", material="PLA", layer_mm=.2, orientation="开口朝上", mate="J1 量规", purpose="端子直通")


class Notes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.folder=Path(tmp.name)
        cls.study=analyse(MODELS/"dome-clear.stl","mm",review=DUAL)
        cls.zones=demo_zones(MODELS)[-1:]
        cls.job=plan(cls.study,"J1",cls.folder,zones=cls.zones,open_copy=True)

    def test_printed_width_has_traceable_deviation_and_never_changes_a_drawing_silently(self):
        job=self.job
        self.assertAlmostEqual(measurements(job,"Z01")["window_u"],14.56)
        note=capture(job,"Z01","window_u",14.32,.15,SETUP,"tight",origin="exercise",comment="仅回归测试")
        self.assertEqual(note["deviation_mm"],-.24)
        self.assertEqual(note["suggested_mm"],.24)
        self.assertEqual(note["status"],"outside")
        path=save_note(job,note,self.folder)
        self.assertEqual(load_note(path),note)
        rev=review_note(job,"Z01",note,SETUP)
        self.assertEqual(rev["action"],"exercise")
        self.assertFalse(rev["can_apply"])
        self.assertEqual(job.report["after"]["window_mm"],[34.26,7.6,48.82,25.4])
        self.assertEqual(job.report["physical_test"],"pending")
        bad=json.loads(path.read_text("utf-8"))
        bad["actual_mm"]=14.56
        path.write_text(json.dumps(bad),"utf8")
        self.assertRaises(ValidationError,load_note,path)

    def test_process_mate_and_geometry_changes_have_different_consequences(self):
        from board_shell.service_feedback import correction
        # Synthetic values exercise the explicit manual path in memory only.
        note=capture(self.job,"Z01","window_u",14.32,.15,SETUP,"tight",origin="manual")
        self.assertTrue(review_note(self.job,"Z01",note,SETUP)["can_apply"])
        self.assertEqual(review_note(self.job,"Z01",note,dict(SETUP,mate="宽插头"))["action"],"retest")
        self.assertEqual(review_note(self.job,"Z01",note,dict(SETUP,material="ABS"))["action"],"process")
        self.assertRaises(ValidationError,correction,self.job,"Z01",note,dict(SETUP,layer_mm=.1))
        opts=correction(self.job,"Z01",note,SETUP)
        fixed=plan(self.study,"J1",self.folder,zones=self.zones,open_copy=True,**opts)
        self.assertEqual(fixed.report["after"]["window_mm"],[34.14,7.6,48.94,25.4])
        self.assertEqual(fixed.report["after"]["rows"][0]["required_mm"],.7)
        self.assertEqual(review_note(fixed,"Z01",note,SETUP)["action"],"reprint")
        self.assertRaises(ValidationError,correction,fixed,"Z01",note,SETUP)
        self.assertEqual(self.job.report["after"]["window_mm"],[34.26,7.6,48.82,25.4])

    def test_measured_size_and_fit_are_independent(self):
        for fit,status in (("blocked","mismatch"),("untested","pending"),("fits","recorded")):
            n=capture(self.job,"Z01","window_u",14.56,.0,SETUP,fit,origin="manual")
            self.assertEqual(n["status"],status)
            self.assertFalse(review_note(self.job,"Z01",n,SETUP)["can_apply"])
        for bad in (True,0,-1,float("inf"),"???"):
            self.assertRaises(ValidationError,capture,self.job,"Z01","window_u",bad,.15,SETUP,"fits",origin="exercise")
        self.assertRaises(ValidationError,capture,self.job,"Z01","window_u",14.56,.15,dict(SETUP,material=""),"fits",origin="exercise")
