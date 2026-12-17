"""End-to-end checks against the registered, unchanged panel datum."""
from copy import deepcopy
from pathlib import Path
import unittest

from board_shell.core import ValidationError
from board_shell.layout_scene import manual_scene
from board_shell.layout_project import make_plan, assess, baseline, decode
from board_shell.module_library import read_catalog

SAMPLES = Path(__file__).resolve().parents[1]/"samples/layout"


class OldPanel(unittest.TestCase):
    def setUp(self):
        self.scene = manual_scene([120, 76, 60])
        self.lib = read_catalog(SAMPLES/"modules.json")
        self.rows = [dict(id="LENS", part="CAM44", uv=[60, 30], face="front")]
        self.before = make_plan(self.scene, self.lib, self.rows)

    def audit(self, **options):
        plan = make_plan(self.scene, self.lib, self.rows, baseline=baseline(self.before),
                         reuse=options or {"hole": .30, "edge": 0})
        scene, actual = decode(plan, {})
        self.assertEqual(plan, actual)
        return assess(scene, actual)

    def test_half_turn_same_four_screws_does_not_hide_a_six_mm_window_error(self):
        self.rows[0]["turn"] = 180
        report = self.audit()
        self.assertTrue(report["passed"])  # new layout remains mechanically clear
        review = report["reuse"]
        self.assertEqual(review["status"], "change")
        holes = [r for r in review["rows"] if r["kind"] == "hole"]
        self.assertEqual(len({r["old"] for r in holes}), 4)
        self.assertEqual([r["shift"] for r in holes], [0.]*4)
        self.assertTrue(all(r["status"] == "ok" for r in holes))
        window, = [r for r in review["rows"] if r["kind"] == "window"]
        self.assertEqual(window["delta"], [-6., 0.])
        self.assertEqual(window["reserve"], -6.)
        self.assertEqual(review["blocking"], 1)
        self.assertEqual(len(report["changes"]), 1)  # no fictitious swapped-bolt displacements

    def test_same_translation_on_all_screws_is_measured_on_the_fixed_datum(self):
        self.rows[0]["uv"] = [60.24, 30.18]
        report = self.audit()
        holes = [r for r in report["reuse"]["rows"] if r["kind"] == "hole"]
        self.assertAlmostEqual(holes[0]["shift"], .30)
        self.assertEqual(sum(r["status"] == "ok" for r in holes), 4)
        self.rows[0]["uv"][0] += .001
        self.assertEqual(self.audit()["reuse"]["blocking"], 5)
        self.assertEqual(self.before["placements"][0]["uv"], [60., 30.])

    def test_geometry_only_pass_is_separate_from_missing_or_changed_features(self):
        self.assertEqual(self.audit()["reuse"]["status"], "ok")
        self.lib["CAM44"]["holes"][0][2] += .2
        review = self.audit()["reuse"]
        self.assertEqual(review["status"], "review")
        self.assertEqual(review["unverified"], 1)
        self.rows[0]["face"] = "back"
        review = self.audit()["reuse"]
        self.assertEqual(review["status"], "change")
        self.assertTrue(all(r["delta"] is None for r in review["rows"]))
        self.assertEqual(len(review["rows"]), 10)
        self.assertRaises(ValidationError, self.audit, hole=-.1, edge=0.)

    def test_window_clearance_uses_containment_not_distance_between_centres(self):
        from board_shell.layout_reuse import edge_gap
        self.assertAlmostEqual(edge_gap([0,0,10], [0,0,6,8]), 0.)
        self.assertAlmostEqual(edge_gap([0,0,10], [1,1,6,8]), 5-41**.5)
        self.assertAlmostEqual(edge_gap([0,0,16,12], [0,2,9]), -.5)
        self.assertAlmostEqual(edge_gap([0,0,16,12], [-2,1,6,8]), 1.)
        self.assertAlmostEqual(edge_gap([0,0,16], [0,1,10]), 2.)
        self.assertEqual(self.audit(hole=.3, edge=.1)["reuse"]["status"], "change")

    def test_export_and_cli_replay_keep_the_negative_result_visible(self):
        from contextlib import redirect_stdout
        from tempfile import TemporaryDirectory
        from board_shell.layout_cli import main
        from board_shell.layout_export import replay_bundle
        from board_shell.design_project import save_project
        import io, json
        self.rows[0]["turn"] = 180
        plan = make_plan(self.scene, self.lib, self.rows, baseline=baseline(self.before),
                         reuse={"hole": .30, "edge": 0})
        with TemporaryDirectory() as directory:
            folder = Path(directory)/"机械结果"
            archive = Path(directory)/"验证.bscproj"
            save_project(archive, self.scene, plan)
            capture = io.StringIO()
            with redirect_stdout(capture):
                main(["run", "--project", str(archive), "--output", str(folder)], SAMPLES.parents[1])
            self.assertEqual(json.loads(capture.getvalue())["reuse"]["status"], "change")
            self.assertEqual(replay_bundle(folder)["reuse"]["blocking"], 1)
            html = (folder/"机械复核.html").read_text("utf8")
            self.assertIn("旧壳孔窗需改动", html)
            self.assertIn("原窗覆盖不足", html)
            self.assertIn("LENS/W1", html)
            self.assertIn("-6", (folder/"旧壳孔窗复核.csv").read_text("utf-8-sig"))

    def test_required_reuse_releases_only_consistent_drawings_and_never_a_false_pass(self):
        from tempfile import TemporaryDirectory
        from board_shell.layout_export import write_bundle, replay_bundle
        rules = dict(hole=.3, edge=0., required=True)
        def plan():
            return make_plan(self.scene, self.lib, self.rows, baseline=baseline(self.before), reuse=rules)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            good = write_bundle(self.scene, plan(), root/"吻合", "LENS", ("panel",))
            self.assertTrue(good["output_allowed"])
            self.assertTrue((good["path"]/"panel-LENS.stl").is_file())
            self.rows[0]["turn"] = 180
            bad = write_bundle(self.scene, plan(), root/"需改窗")
            self.assertTrue(bad["passed"])
            self.assertFalse(bad["output_allowed"])
            self.assertEqual(replay_bundle(bad["path"])["reuse"]["status"], "change")
            report = bad["html"].read_text("utf8")
            self.assertIn("必须沿用原孔窗", report)
            self.assertNotIn("取用 DXF", report)
            self.assertNotIn("孔窗坐标.csv", report)
            self.assertNotIn("按元件编号与孔窗次序", report)
            self.assertFalse(any(p.suffix in (".dxf",".stl") for p in bad["path"].iterdir()))
            with self.assertRaisesRegex(ValidationError, "旧壳"):
                write_bundle(self.scene, plan(), root/"误出图","LENS",("panel",))
            self.assertFalse((root/"误出图").exists())
            self.rows[0]["turn"] = 0
            self.lib["CAM44"]["holes"][0][2] += .2
            self.assertFalse(write_bundle(self.scene, plan(), root/"待核")["output_allowed"])
            for invalid in (1, "false", None, []):
                rules["required"] = invalid
                self.assertRaises(ValidationError, plan)

    def test_cli_project_can_run_without_distributed_library_and_checks_actual_plan_on_replay(self):
        import json, io
        from tempfile import TemporaryDirectory
        from contextlib import redirect_stdout, redirect_stderr
        from board_shell.design_project import save_project
        from board_shell.layout_cli import main
        self.rows[0]["turn"] = 180
        plan = make_plan(self.scene,self.lib,self.rows,baseline=baseline(self.before),
                         reuse=dict(hole=.3,edge=0,required=True))
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = [root/"blocked.bscproj", root/"other.bscproj"]
            for path,p in zip(files,(plan,self.before)):
                save_project(path,self.scene,p)
            dest = str(root/"report")
            for cmd in (["run","--output",dest],["verify",dest]):
                out = io.StringIO()
                with redirect_stdout(out):
                    main([*cmd,"--project",str(files[0])],root)
                result = json.loads(out.getvalue())
                self.assertTrue(result["mechanical_passed"])
                self.assertFalse(result["output_allowed"])
                self.assertFalse(result["passed"])
            with redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
                main(["verify",dest,"--project",str(files[1])],root)
            self.assertIn("方案不一致",err.getvalue())

    def test_low_level_drawings_and_trial_services_obey_the_same_release_rule(self):
        from board_shell.layout_print import trial_piece
        from board_shell.layout_dxf import drawings
        from board_shell.layout_export import coordinates
        from board_shell.service_layout import transfer
        self.rows[0]["turn"]=180
        plan=make_plan(self.scene,self.lib,self.rows,baseline=baseline(self.before),
                       reuse=dict(hole=.3,edge=0,required=True))
        report=assess(self.scene,plan)
        for fn,args in ((trial_piece,(report,"LENS")), (drawings,(self.scene,report)),
                        (coordinates,(report,)), (transfer,(self.scene,plan,"LENS"))):
            with self.subTest(fn=fn.__name__),self.assertRaisesRegex(ValidationError,"旧壳"):
                fn(*args)
