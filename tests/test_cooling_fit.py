"""Enclosure fit, cooling envelope and measured flow are separate constraints."""
from pathlib import Path
import tempfile
import unittest
from board_shell.core import ValidationError
from board_shell.retro_board import board, sample, pose
from board_shell.retrofit import study

COVER = Path(__file__).resolve().parents[1]/"samples"/"curved"/"dome.stl"


class CoolingFit(unittest.TestCase):
    def test_size_and_flow_can_independently_stop_the_same_closed_box(self):
        b=sample("cool")
        opts=dict(hot="U2",power=8.,rise=12.,drop=3.,allow=False)
        a=study(COVER,b,**opts,sink_size=[18,12,22],flow=1.)
        r=a.report
        self.assertEqual(r["decision"],"retain")
        self.assertEqual(r["sink"]["status"],"short")
        self.assertEqual(r["air"]["status"],"short")
        self.assertEqual(r["readiness"]["blockers"],["sink","flow"])
        self.assertNotIn("sink-gauge.stl",a.files)
        self.assertGreater(r["sink"]["short_mm"],4.)
        self.assertEqual(len(r["sink"]["orientations"]),2)
        self.assertNotIn("cover.stl",a.files)
        with_air=study(COVER,b,**opts,sink_size=[18,12,22],flow=2.4)
        self.assertEqual(with_air.report["readiness"]["blockers"],["sink"])
        with_space=study(COVER,b,**opts,sink_size=[18,12,14],flow=1.)
        self.assertEqual(with_space.report["readiness"]["blockers"],["flow"])
        self.assertAlmostEqual(with_space.report["air"]["estimated_rise_k"],23.833,places=2)
        self.assertAlmostEqual(with_space.report["air"]["required_m3h"],1.9861,places=3)
        ok=study(COVER,b,**opts,sink_size=[18,12,14],flow=2.4)
        self.assertEqual(ok.report["readiness"]["blockers"],[])
        self.assertEqual(ok.report["physical"],"pending")
        self.assertIn("sink-gauge.stl",ok.files)
        self.assertEqual(ok.report["sink"]["status"],"fits")
        self.assertGreaterEqual(ok.report["sink"]["height_mm"],14.)
        self.assertEqual(ok.report["trials"][ok.report["chosen"]-1]["drop_mm"],3.)
        self.assertAlmostEqual(ok.report["sink"]["box"][5]-ok.report["sink"]["box"][2],14.)
        self.assertAlmostEqual(sum(ok.report["sink"]["span_mm"]),30.)
        self.assertNotIn("cover.stl",ok.files)

    def test_vent_or_lens_and_missing_or_zero_air_are_not_a_pass(self):
        data=sample("cool")
        opts=dict(allow=False,drop=3.,sink_size=[12,12,5],power=8.)
        no=study(COVER,data,hot="U1",**opts)
        self.assertIn("开口",no.report["sink"]["reason"])
        self.assertEqual(no.report["readiness"]["blockers"],["sink","unmeasured"])
        self.assertNotIn("sink-gauge.stl",no.files)
        zero=study(COVER,data,hot="U2",flow=0.,**opts)
        self.assertIsNone(zero.report["air"]["estimated_rise_k"])
        self.assertEqual(zero.report["readiness"]["blockers"],["flow"])
        with self.assertRaisesRegex(ValidationError,"热源"):
            study(COVER,data,**opts)
        with self.assertRaisesRegex(ValidationError,"散热片"):
            study(COVER,data,hot="U2",sink_size=[0,12,3])
        small=study(COVER,data,hot="U2",drop=3.,sink_size=[6,12,3],allow=False)
        self.assertEqual(small.report["sink"]["status"],"base")
        self.assertNotIn("sink-gauge.stl",small.files)

    def test_real_section_and_report_are_rebuilt_from_original_mesh(self):
        from board_shell.retro_export import publish,replay
        from board_shell.stl import read_stl
        opts=dict(allow=False,drop=3.,hot="U2",power=8.,rise=12.,flow=1.,sink_size=[18,12,14])
        a=study(COVER,sample("cool"),**opts)
        self.assertGreater(len(a.report["thermal_section"]["shell"]),20)
        self.assertAlmostEqual(a.report["thermal_section"]["x"],78.5,places=2)
        self.assertTrue(any(item[0]=="U2" for item in a.report["thermal_section"]["parts"]))
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/"出件"
            publish(a,COVER,out)
            page=(out/"换板报告.html").read_text("utf-8")
            for word in ("热源剖面","风量不足","23.83","试装方向","未做温升实测","sink-gauge.stl"):
                self.assertIn(word,page[:320000])
            stl=read_stl(out/"sink-gauge.stl","mm")
            self.assertEqual(stl["bounds_mm"]["max"],[12.,18.,14.])
            self.assertEqual(replay(COVER,out).report["readiness"]["blockers"],["flow"])

    def test_smaller_movement_loses_to_shell_and_heat_combination(self):
        b=pose(sample("cool"),0,0,0,-3.)
        no=study(COVER,b,drop=2.,allow=False)
        self.assertEqual(no.report["trials"][no.report["chosen"]-1]["drop_mm"],0.)
        result=study(COVER,b,allow=False,drop=2.,hot="U2",sink_size=[18.,12.,16.8])
        r=result.report
        self.assertEqual([i["cooling"]["status"] for i in r["trials"]],["short","fits","fits"])
        self.assertEqual(r["trials"][r["chosen"]-1]["drop_mm"],1.)
        self.assertEqual(r["readiness"]["blockers"],["unmeasured"])
        # At the same height the rotated cooler passes while a straight one fails.
        self.assertEqual(r["sink"]["rotation"],90)
        self.assertEqual(r["sink"]["orientations"][0]["status"],"short")

    def test_cli_exit_status_and_replay_follow_mechanical_and_air_constraints(self):
        import json,subprocess,sys
        base=[sys.executable,"-B",str(COVER.parents[2]/"run.py"),"adapt"]
        def run(code,*values):
            proc=subprocess.run([*base,*map(str,values)],capture_output=True)
            self.assertEqual(proc.returncode,code,proc.stderr.decode("utf8","replace")[:500])
            return json.loads(proc.stdout)
        with tempfile.TemporaryDirectory() as temp:
            home=Path(temp)
            case="run","--sample","cool","--no-change","--drop",3,"--hot","U2","--power",8,"--rise",12
            a=run(3,*case,"--sink-size",18,12,22,"--flow",1,"--output",home/"a")
            self.assertEqual(a["readiness"]["blockers"],["sink","flow"])
            self.assertIn("风量不足",a["summary"])
            check=run(0,"replay","--stl",COVER,"--record",home/"a")
            self.assertEqual(a,check)
            ok=run(0,*case,"--sink-size",18,12,14,"--flow",2.4,"--output",home/"b")
            self.assertEqual(ok["sink"]["rotation"],90)
            frame=run(0,"run","--sample","bump","--drop",3,"--frame","--avoid",38,22,11,10,
                      "--output",home/"c")
            self.assertEqual(frame["decision"],"frame")
            self.assertGreater(frame["frame"]["saved_pct"],5.)
            self.assertTrue((home/"c"/"frame.stl").is_file())
            self.assertTrue((home/"c"/"frame-profile.dxf").is_file())
