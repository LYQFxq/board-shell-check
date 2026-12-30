"""Run real, re-readable STL crops in assembly coordinates."""
import hashlib
import tempfile
import unittest
from pathlib import Path

from board_shell.curve_study import analyse
from board_shell.service_project import plan, demo_zones
from board_shell.trial import inspect_part
from board_shell.trial_export import replay
from board_shell.core import ValidationError

ROOT = Path(__file__).resolve().parents[1]
DUAL = ROOT / "samples/layout/dual"
MODELS = ROOT / "samples/curved"


class ImpactTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def test_auto_window_reuses_only_its_verified_copy_and_successful_crops(self):
        from unittest.mock import patch
        from board_shell import service_project as service
        s = analyse(MODELS/"dome-clear.stl","mm",review=DUAL)
        with (patch.object(service,"inspect_part",wraps=inspect_part) as read,
              patch.object(service,"_crop",wraps=service._crop) as cut):
            job = plan(s,"J1",self.work,zones=None,open_copy=True)
        zone = job.report["zones"][0]
        # Keep the original source validation. The new window was just decoded
        # and checked from exactly these bytes in open_window.
        self.assertEqual([c.args[0].name for c in read.call_args_list],["before.stl"])
        chosen = [c for c in cut.call_args_list if c.args[1] == zone["box"]]
        self.assertEqual(len(chosen),2)
        # Re-read independently and require identical bytes and report fields.
        saved = self.work/"shell.stl"
        saved.write_bytes(job.shell)
        info, trial = service._crop(inspect_part(saved,"mm"),zone["box"])
        self.assertEqual(info,zone["current"])
        self.assertEqual(trial.report,job.trials["Z01"].report)
        self.assertEqual(trial.data,job.trials["Z01"].data)

    def test_from_closed_to_open_only_one_of_five_prints_is_different(self):
        s = analyse(MODELS/"dome-clear.stl","mm",review=DUAL)
        job = plan(s,"J1",self.work,open_copy=True,zones=demo_zones(MODELS))
        self.assertEqual(job.report["counts"], {"same":4,"reprint":1})
        self.assertEqual([r["label"] for r in job.report["zones"] if r["action"]=="reprint"], ["J1 前窗"])
        self.assertEqual(job.report["physical_test"],"pending")
        self.assertEqual(len(job.trials),5)
        self.assertEqual(job.report["before"]["rows"][1]["shell"],"blocked")
        self.assertEqual(job.report["after"]["rows"][1]["shell"],"clear")
        self.assertEqual(list(self.work.iterdir()),[])
        self.assertAlmostEqual(job.report["removed_mm3"],633.77,places=2)
        self.assertEqual(job.report["source_sha256"],hashlib.sha256(s.path.read_bytes()).hexdigest())

    def test_baseline_from_disk_and_changed_geometry_export_only_relevant_sections(self):
        zones = demo_zones(MODELS)
        s = analyse(MODELS/"dome-rib.stl","mm",review=DUAL)
        old = self.work/"baseline.stl"
        old.write_bytes((MODELS/"dome.stl").read_bytes())
        job = plan(s,"J1",self.work,baseline=old,zones=zones)
        self.assertEqual(job.report["counts"],{"reprint":1,"same":4})
        self.assertEqual(job.report["zones"][0]["action"],"reprint")
        self.assertEqual(job.report["zones"][0]["label"],"J1 上方内筋")
        old.write_bytes(DUAL.joinpath("revised-tray.stl").read_bytes())
        self.assertRaises(ValidationError,job.verify)
        original = plan(s,"J1",self.work,zones=[zones[0]])
        self.assertEqual(original.report["counts"],{"new":1})
        self.assertIsNone(original.report["zones"][0]["previous"])

    def test_out_of_model_region_not_reported_as_unchanged(self):
        s = analyse(MODELS/"dome-clear.stl","mm",review=DUAL)
        z = demo_zones(MODELS)
        invalid = dict(label="越界",box=[700,0,0,750,100,10])
        job = plan(s,"J1",self.work,zones=[invalid,z[0]])
        self.assertEqual(job.report["counts"],{"review":1,"new":1})
        self.assertIn("Z02",job.trials)
        self.assertNotIn("Z01",job.trials)
        self.assertTrue(job.report["zones"][0]["reason"])
        self.assertRaises(ValidationError,plan,s,"J1",self.work,zones=[z[0],z[0]])

    def test_one_changed_region_export_replays_and_rejects_tampering(self):
        from board_shell.service_export import save,replay as repeat
        from board_shell.core import read_dxf
        s = analyse(MODELS/"dome-clear.stl","mm",review=DUAL)
        job = plan(s,"J1",self.work,open_copy=True,zones=demo_zones(MODELS))
        folder = self.work/"改版"
        files = save(job,folder,changed_only=True)
        self.assertEqual(len(list(folder.rglob("*.stl"))),2)
        self.assertEqual(files["shell"].read_bytes(),job.shell)
        trial = replay(inspect_part(files["shell"],"mm"), folder/"trials/Z05/trial.json")
        self.assertEqual(trial.data, (folder/"trials/Z05/source-crop.stl").read_bytes())
        report=files["html"].read_text("utf8")
        self.assertIn("PCB",report)
        self.assertTrue("纸上试配记录" in report)
        self.assertTrue("Z05　开口宽度 U（X）" in report)
        self.assertTrue("Z05　开口高度 V（Z）" in report)
        self.assertFalse("Z04　开口宽度" in report)
        self.assertEqual(report.count('class="blank"'),6)
        poly = read_dxf(files["dxf"],require_holes=False)["areas"][0]["points"]
        self.assertEqual([*poly[0],*poly[2]],[34.26,7.60,48.82,25.40])
        self.assertEqual(repeat(s.path,files["record"],self.work,review=DUAL).stamp,job.stamp)
        self.assertRaises(ValidationError,save,job,folder)
        files["dxf"].write_bytes(b"edited")
        self.assertRaises(ValidationError,repeat,s.path,files["record"],self.work,review=DUAL)

    def test_the_shared_pack_includes_a_recomputed_fixed_mesh_scan(self):
        from board_shell.service_export import save,replay as recheck
        import json
        study=analyse(MODELS/"dome-clear.stl","mm",review=DUAL)
        job=plan(study,"J1",self.work,zones=demo_zones(MODELS),open_copy=True)
        files=save(job,self.work/"export",changed_only=True,sweep=(-3,2,.1))
        sweep=files["record"].with_name("sweep.json")
        info=json.loads(sweep.read_text("utf8"))
        self.assertEqual(info["source_sha256"],job.report["shell_sha256"])
        self.assertEqual(info["runs"]["body"],[[-3.,1.4]])
        self.assertIn("D2",files["html"].read_text("utf8"))
        self.assertIn("装配预览",files["html"].read_text("utf8"))
        summary=files["html"].read_text("utf8")
        self.assertIn("尚未实物验证",summary)
        self.assertTrue("本体与邻件首次干涉的采样点为 +1.5 mm" in summary)
        self.assertTrue("通道与壳首次预留不足的采样点为 +0.1 mm" in summary)
        self.assertTrue("+0 mm　共壳方案窗　满足" in summary)
        self.assertTrue("+0 mm　本体与邻件　满足" in summary)
        self.assertTrue("A4" in summary and "break-before:page" in summary)
        self.assertEqual(len(info["samples"]),51)
        self.assertEqual(recheck(study.path,files["record"],self.work,review=DUAL).stamp,job.stamp)
        sweep.write_text("{}",encoding="utf8")
        self.assertRaises(ValidationError,recheck,study.path,files["record"],self.work,review=DUAL)
        self.assertRaises(ValidationError,save,job,self.work/"bad",sweep=[-1,2,0])

    def test_auto_window_crop_avoids_extra_ribs_and_does_not_override_explicit_limits(self):
        from board_shell.service_layout import suggested_zone
        from board_shell.service import assess
        from board_shell.service_export import save,replay
        from board_shell.service_feedback import measurements
        s=analyse(MODELS/"dome-clear.stl","mm",review=DUAL)
        auto=plan(s,"J1",self.work,zones=None,open_copy=True)
        self.assertEqual(auto.report["counts"],{"reprint":1})
        self.assertTrue(auto.report["auto_zone"])
        self.assertIn("window_u",measurements(auto,"Z01"))
        self.assertLess(auto.report["zones"][0]["box"][4],20)
        fixed=suggested_zone(s,assess(s,"J1"))
        manual=plan(s,"J1",self.work,zones=[fixed],open_copy=True)
        self.assertEqual(manual.report["zones"][0]["box"],fixed["box"])
        self.assertFalse(manual.report["auto_zone"])
        self.assertEqual(manual.report["counts"],{"review":1})
        dest=save(auto,self.work/"automatic")
        self.assertEqual(replay(s.path,dest["record"],self.work,review=DUAL).stamp,auto.stamp)
