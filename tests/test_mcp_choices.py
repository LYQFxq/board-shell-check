"""The desktop, console and read-only MCP must agree on assembly alternatives."""
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from board_shell.assembly_choices import demo_job, plan_job
from board_shell.reuse_sheet import save_job
from board_shell.mcp_tools import Files, invoke
from board_shell.core import ValidationError


ROOT = Path(__file__).resolve().parents[1]


class ReadOnlyChoices(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.record = Path(d.name)/"本次.json"
        self.files = Files(ROOT/"samples"/"hesun-mcp", self.record.parent)
        job, self.moves, self.other = demo_job()
        self.job = replace(job, thermal=dict(job.thermal, point="不要外发文本", ambient="20", surface="40"))
        save_job(self.job, self.record)
        self.saved = self.record.read_bytes()
        self.id = "local:本次.json"

    def ask(self, **kwargs):
        return invoke("compare_installations", self.files, dict(board_id=self.id, **kwargs))

    def test_user_chooses_when_to_use_dimensions_and_when_the_part_can_move(self):
        empty = self.ask()
        self.assertIn("dimensions", empty["missing"])
        self.assertEqual(empty["positions"]["tested"], 1)
        self.assertEqual(empty["choices"], [])
        options = self.ask(use_saved_conditions=True, other_height_mm=16.6,
                           first_move=dict(support="S2", direction="down", maximum_mm=4))
        self.assertEqual(options["choices"], plan_job(self.job, self.moves, other_height=self.other)["choices"])
        self.assertNotIn("不要外发文本", json.dumps(options, ensure_ascii=False))
        self.assertIsNone(options["heat"]["surface_rise_k"])
        self.assertEqual(self.record.read_bytes(), self.saved)
        self.assertFalse(options["production_ready"])
        self.assertEqual(list(self.record.parent.iterdir()), [self.record])
        self.assertIn("airflow", self.ask(use_saved_conditions=True, power_w=36)["blockers"])
        self.assertIsNone(self.ask(use_saved_conditions=True, sealed=True)["heat"]["nominal"])
        self.assertIn("sealed_test", self.ask(sealed=True)["missing"])

    def test_replaced_record_cannot_be_silently_reused(self):
        pin = self.ask()["snapshot"]
        self.assertEqual(self.ask(expected_snapshot=pin)["snapshot"], pin)
        self.record.unlink()
        save_job(replace(self.job, installed="5"), self.record)
        with self.assertRaises(ValidationError):
            self.ask(expected_snapshot=pin)
        for bad in [dict(first_move={}), dict(power_w=36), dict(other_height_mm=1),
                    dict(second_move=dict(support="S1", direction="left", maximum_mm=1)),
                    dict(first_move=dict(support="S2", direction="all", maximum_mm=5.01))]:
            with self.assertRaises(ValidationError):
                self.ask(**bad)
        with self.assertRaises(ValidationError):
            invoke("compare_installations", self.files, dict(board_id=str(self.record)))

    def test_source_and_portable_entrypoints_share_the_seven_tools_and_example(self):
        calls = [("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                "clientInfo": {"name": "test", "version": "1"}}),
                 ("tools/list", {}), ("tools/call", {"name": "compare_installations",
                                                     "arguments": {"board_id": "demo"}})]
        msg = "".join(json.dumps(dict(jsonrpc="2.0", id=i, method=method, params=params))+"\n"
                      for i, (method, params) in enumerate(calls))
        answers = []
        for entry in ([ROOT/"run.py", "mcp"], [ROOT/"scripts"/"hesun_mcp.py"]):
            p = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", *entry,
                                "--records", self.record.parent], cwd=self.record.parent,
                               input=msg, capture_output=True, encoding="utf8", timeout=30)
            self.assertEqual((p.returncode, p.stderr), (0, ""))
            replies = [json.loads(line)["result"] for line in p.stdout.splitlines()]
            tools = replies[1]["tools"]
            self.assertEqual(len(tools), 7)
            self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in tools))
            demo = replies[2]["structuredContent"]
            self.assertEqual(demo["choices"][0]["travel_mm"], 2.25)
            self.assertEqual(demo["choices"][2]["sink_mm"], 16)
            self.assertIn("假设", demo["scope"])
            answers.append(replies)
        self.assertEqual(*answers)
