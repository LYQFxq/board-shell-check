"""Field acceptance at the CLI, HTML export and model replay boundaries."""
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from board_shell.retro_board import sample
from board_shell.retro_export import publish, replay
from board_shell.retrofit import study
from board_shell.core import ValidationError

ROOT = Path(__file__).resolve().parents[1]
COVER = ROOT / "samples/curved/dome.stl"


class FieldVerdict(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)

    def run_case(self, *args, name="fit"):
        dest=self.home/name
        p=subprocess.run([sys.executable,"-B",str(ROOT/"run.py"),"adapt","run",
            *map(str,args),"--output",str(dest)],capture_output=True,timeout=65)
        self.assertIn(p.returncode,(0,3),p.stderr.decode("utf8","replace")[:250])
        report=(dest/"换板报告.html").read_text("utf8")
        return p.returncode,json.loads(p.stdout),report.split("<h1>",1)[1].split("</h1>",1)[0]

    def test_stl_four_matching_holes_is_still_only_a_blank(self):
        board=study(COVER,sample("cool"),allow=False,drop=3)
        blank=self.home/"outline.stl"
        blank.write_bytes(board.files["gauge.stl"])
        code,detail,title=self.run_case("--board",blank,"--stl",COVER,"--mode","register",
                                        "--mount-diameter",3.2,"--z",5)
        self.assertEqual(detail["mounts"]["matched"],4)
        self.assertEqual(code,3,"a bare board cannot confirm a complete assembly")
        for label in (detail["summary"],title):
            self.assertIn("仅裸板",label)
            self.assertNotIn("原壳可保留",label)

    def test_power_entered_without_airflow_needs_an_unmeasured_warning_even_without_sink(self):
        code,out,caption=self.run_case("--sample","cool","--no-change","--drop",3,
                                        "--power",8,"--rise",12)
        self.assertEqual(out["air"]["status"],"unknown")
        self.assertGreater(out["air"]["required_m3h"],1.9)
        self.assertEqual(code,3,"the calculation is incomplete until airflow is known")
        for label in (out["summary"],caption):
            self.assertIn("风量待核",label)

    def test_absent_heat_source_cannot_be_passed_as_clear(self):
        code,out,title=self.run_case("--sample","cool","--no-change","--drop",3,
                                     "--hot","U404")
        self.assertEqual(code,3)
        self.assertIn("热源待核",out["summary"])
        self.assertIn("热源待核",title)

    def test_larger_than_board_addon_is_not_presented_as_placeable(self):
        code,out,title=self.run_case("--sample","cool","--no-change","--drop",3,"--module",135,120,20)
        self.assertEqual(code,3)
        for headline in (out["summary"],title):
            self.assertIn("模块未找到空位",headline)

    def test_replay_rejects_leftover_gauge_when_padding_was_refused(self):
        trial=study(COVER,sample("contact"),hot="T1",pad=[2,10,30,.26])
        valid=study(COVER,sample("contact"),hot="T1",pad=[2,10,30,.1])
        dest=self.home/"stop"
        publish(trial,COVER,dest)
        (dest/"试装记录.txt").write_text("pending",encoding="utf8")
        replay(COVER,dest)
        extra=dest/"contact-gauge.stl"
        self.assertFalse(extra.exists())
        extra.write_bytes(valid.files[extra.name])
        with self.assertRaisesRegex(ValidationError,"contact-gauge"):
            replay(COVER,dest)
        self.assertEqual(extra.read_bytes(),valid.files[extra.name])
