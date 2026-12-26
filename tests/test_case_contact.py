"""Mechanical contact from a known flat heat-source face to one real cover."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from board_shell.core import ValidationError
from board_shell.retro_board import sample, board, pose
from board_shell.retrofit import study
from board_shell.stl import read_stl, mesh_issue
from board_shell.retro_export import publish, replay

COVER=Path(__file__).resolve().parents[1]/"samples"/"curved"/"dome.stl"


class ContactTest(unittest.TestCase):
    def test_real_curved_shell_flat_spreader_fails_and_a_conforming_gauge_is_verified(self):
        data=sample("contact")
        a=study(COVER,data,hot="T1",pad=[2,10,30,.1])
        r=a.report
        info=r["contact"]
        self.assertEqual(info["status"],"profile",info.get("reason"))
        self.assertEqual(r["decision"],"retain")
        self.assertFalse(r["allow_relief"])
        self.assertFalse(info["flat_possible"])
        self.assertAlmostEqual(info["area_mm2"],100.,places=5)
        self.assertGreater(info["span_mm"],3.5)
        self.assertGreater(info["height_mm"][0],1.)
        self.assertEqual(info["physical"],"pending")
        self.assertEqual(info["thermal_test"],"pending")
        self.assertGreaterEqual(info["compression_pct"][0],10.)
        self.assertLessEqual(info["compression_pct"][1],30.)
        self.assertNotIn("cover.stl",a.files)
        self.assertNotIn("sink-gauge.stl",a.files)
        self.assertGreater(len(info["cut"]),2)
        with TemporaryDirectory() as tmp:
            out=Path(tmp)/"曲面接触"
            publish(a,COVER,out)
            model=read_stl(out/"contact-gauge.stl","mm")
            self.assertFalse(mesh_issue(model["quality"]))
            self.assertEqual(model["quality"]["connected_surface_shells"],1)
            self.assertEqual(model["bounds_mm"]["max"][:2],[10.,10.])
            self.assertLess(info["max_readback_error_mm"],.0001)
            self.assertEqual(replay(COVER,out).report["contact"]["status"],"profile")
            page=(out/"换板报告.html").read_text("utf-8")
            for word in ("平顶","随形","压缩","仅供断电试装","contact-gauge.stl","未验证"):
                self.assertIn(word,page[:350000])

    def test_opening_and_insufficient_tolerance_never_generate_cold_fingers(self):
        a=study(COVER,pose(sample("cool"),0,0,0,-3),hot="U1",pad=[2,10,30,.1])
        self.assertIn("开口",a.report["contact"]["reason"])
        self.assertNotIn("contact-gauge.stl",a.files)
        b=study(COVER,sample("contact"),hot="T1",pad=[2,10,30,.26])
        self.assertIn("公差",b.report["contact"]["reason"])
        self.assertNotIn("contact-gauge.stl",b.files)
        with self.assertRaisesRegex(ValidationError,"压缩"):
            study(COVER,sample("contact"),hot="T1",pad=[2,30,10,.1])
        with self.assertRaisesRegex(ValidationError,"散热片"):
            study(COVER,sample("contact"),hot="T1",pad=[2,10,30,.1],sink_size=[20,20,4])

    def test_cli_contact_never_implies_heat_validation(self):
        import json,subprocess,sys
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            for high,code,name in [(.1,0,"sample"),(.25,3,"stop")]:
                r=subprocess.run([sys.executable,"-B",str(COVER.parents[2]/"run.py"),"adapt","run",
                     "--sample","contact","--hot","T1","--pad","2","10","30",str(high),
                     "--output",str(root/name)],capture_output=True)
                self.assertEqual(r.returncode,code,r.stderr.decode("utf8","replace")[:120])
                raw=json.loads(r.stdout)
                self.assertEqual(raw["contact"]["thermal_test"],"pending")
                self.assertEqual((root/name/"contact-gauge.stl").exists(),not code)
                self.assertIn("未验证",raw["summary"])

    def test_flat_cover_allows_a_shim_or_the_pad_alone(self):
        from board_shell.case_contact import design
        from board_shell.retrofit import _reopen
        from board_shell.retro_print import solid
        from board_shell.tray import _binary
        b=sample("contact")
        base=next(item["box"][5] for item in b.items if item["ref"]=="T1")
        src=_reopen(solid([[(0,0),(100,0),(100,90),(0,90)]],1.),"slab.stl")
        for distance,expected in [(1.6,"pad"),(4.5,"flat")]:
            mesh=_reopen(_binary([[(x,y,z+base+distance) for x,y,z in tri]
                            for tri in src["triangles_mm"]]),"平盖.stl")
            info,_,raw=design(mesh,b,"T1",[2.,10.,30.,.1],1.,_reopen)
            self.assertEqual(info["status"],expected)
            self.assertTrue(info["flat_possible"])
            if expected=="pad":
                self.assertIsNone(raw)
            else:
                self.assertAlmostEqual(info["height_mm"][1],2.9,places=4)
                self.assertGreater(len(raw),80)

    def test_choose_pose_that_also_allows_contact_pressure_range(self):
        a=study(COVER,sample("contact"),hot="T1",pad=[7,10,25,.1],drop=2)
        r=a.report
        self.assertEqual(r["contact"]["status"],"profile")
        self.assertEqual(r["trials"][r["chosen"]-1]["drop_mm"],1.)
        self.assertTrue(r["trials"][0]["verified_clear"])
        self.assertIn("最近壳面",r["trials"][0]["contact"]["reason"])
        self.assertIn("contact-gauge.stl",a.files)

    def test_choose_pose_that_mounts_without_consuming_the_cable_space(self):
        b=pose(sample("bump"),0,-3.,0,-3.)
        a=study(COVER,b,mode="register",frame=True,avoid=[[52,24,2,3]])
        r=a.report
        self.assertEqual(r["decision"],"frame",r["frame"].get("reason"))
        self.assertIn("支座 5",r["trials"][0]["frame"]["reason"])
        self.assertEqual(r["trials"][r["chosen"]-1]["rotation"],0)
        self.assertAlmostEqual(r["trials"][r["chosen"]-1]["shift"][0],3.,places=4)
        self.assertIn("frame.stl",a.files)
