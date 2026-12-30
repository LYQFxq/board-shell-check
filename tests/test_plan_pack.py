"""Re-open the 1:1 template and verify the virtual record independently."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from board_shell.assembly_choices import demo_job, plan_job
from board_shell.core import ValidationError
from board_shell.reuse_sheet import load_job
from board_shell.stl import mesh_issue, read_stl, slice_stl


class PrintPlan(unittest.TestCase):
    def test_template_uses_the_new_support_centres_and_exact_selected_height(self):
        from board_shell.plan_pack import export_plan
        job, moves, other = demo_job()
        with TemporaryDirectory() as d:
            folder = Path(d)/"可试"
            result = export_plan(job, moves, folder, other_height=other, goal="cooling")
            self.assertEqual(result["status"], "trial_only")
            self.assertEqual(load_job(folder/"原始预检.json"), job)
            alt = load_job(folder/"试装预检.json")
            self.assertEqual(alt.installed, "5.0")
            self.assertEqual(alt.spots[1].y, 30.)
            self.assertTrue((folder/"支点纸样.html").is_file())
            for name, z in (("support-map", 1.6), ("spacer-gauge", 5), ("stack-gauge", 19.9)):
                mesh = read_stl(folder/(name+".stl"), "mm")
                self.assertFalse(mesh_issue(mesh["quality"]))
                self.assertAlmostEqual(mesh["bounds_mm"]["max"][2], z, places=5)
            shape = slice_stl(read_stl(folder/"support-map.stl", "mm"), "z", .8)
            self.assertEqual(len(shape["holes"]), 6)
            self.assertEqual({(round(h["x"], 2), round(h["y"], 2), round(h["diameter"], 2))
                              for h in shape["holes"] if h["diameter"] > 5},
                             {(17., 34., 5.7), (49., 30., 5.7)})
            with self.assertRaises(ValidationError):
                export_plan(job, moves, folder, other_height=other, goal="minimal")
            self.assertEqual(load_job(folder/"试装预检.json"), alt)

    def test_report_is_local_and_replay_rebuilds_geometry_and_hashes(self):
        from board_shell.plan_pack import export_plan, replay_plan
        job, moves, other = demo_job()
        job = replace(job, shell="外壳 <img> & 1")
        with TemporaryDirectory() as d:
            folder = Path(d)/"shot"
            result = export_plan(job, moves, folder, other_height=other)
            self.assertEqual(result, replay_plan(folder))
            html = (folder/"方案对比.html").read_text("utf8")
            for word in ("外壳 &lt;img&gt; &amp; 1", "其他最高件", "散热片空间", "1.413",
                         "待测记录.csv", "复测", "support-map.stl", "5.362", "10.725"):
                self.assertIn(word, html)
            self.assertNotIn("<img>", html)
            self.assertNotIn("https://", html)
            template = (folder/"待测记录.csv").read_text("utf-8-sig")
            self.assertEqual(len(template.splitlines()), 7)
            self.assertIn(result["identity"], template)
            chosen = folder/"plan.json"
            raw = chosen.read_bytes()
            plan = json.loads(raw)
            plan["result"]["choices"][1]["height_mm"] = 42
            chosen.write_text(json.dumps(plan), encoding="utf8")
            with self.assertRaises(ValidationError):
                replay_plan(folder)
            chosen.write_bytes(raw)
            stl = folder/"spacer-gauge.stl"
            stl.write_bytes(stl.read_bytes()[:-1])
            with self.assertRaises(ValidationError):
                replay_plan(folder)

    def test_blocked_and_incomplete_plans_never_link_or_create_test_pieces(self):
        from board_shell.plan_pack import export_plan, replay_plan
        job, moves, other = demo_job()
        with TemporaryDirectory() as d:
            for name, cfg in (("欠风", {"flow": "4.2"}), ("未知", {})):
                item = replace(job, thermal=dict(watts="18", rise="10", **cfg))
                folder = Path(d)/name
                export_plan(item, moves, folder, other_height=other)
                result = replay_plan(folder)
                self.assertEqual(result["status"], "blocked" if cfg else "measure")
                self.assertFalse(list(folder.glob("*.stl")))
                self.assertFalse((folder/"试装预检.json").exists())
                self.assertNotIn(".stl", (folder/"方案对比.html").read_text("utf8"))
                (folder/"旧件.stl").write_bytes(b"foreign")
                with self.assertRaises(ValidationError):
                    replay_plan(folder)

    def test_layer_fit_uses_the_selected_parts_and_never_promises_machine_accuracy(self):
        from board_shell.plan_pack import export_plan, replay_plan
        job, moves, other = demo_job()
        with TemporaryDirectory() as d:
            for goal, label in (("cooling","组件量块 19.9 mm"), ("margin","组件量块 16.6 mm")):
                folder=Path(d)/goal
                export_plan(job, moves, folder, other_height=other, goal=goal)
                html=(folder/"方案对比.html").read_text("utf8")
                self.assertIn("等层高预查",html)
                self.assertIn(label,html)
                if goal=="cooling":
                    self.assertIn("99 层为 19.8 mm",html)
                    self.assertIn("100 层为 20 mm",html)
                    self.assertIn("0.1 mm 时恰为 199 层",html)
                    self.assertIn("偏矮会高估上方空间",html)
                else:
                    self.assertIn("83 层",html)
                    self.assertNotIn("偏矮会高估上方空间",html)
                self.assertIn("卡尺",html)
                replay_plan(folder)
            stopped=Path(d)/"no-trial"
            export_plan(job,moves,stopped,other_height=other,sealed=True)
            self.assertNotIn("等层高预查",(stopped/"方案对比.html").read_text("utf8"))
