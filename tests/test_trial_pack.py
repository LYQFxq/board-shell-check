"""Recompute the selected height before exporting trial material."""
from pathlib import Path
from tempfile import TemporaryDirectory
import csv
import json
import unittest

from board_shell.core import ValidationError
from board_shell.fit_plans import review
from board_shell.retro_input import read_board
from board_shell.retrofit import study
from board_shell.spacer_compare import verify_comparison

SHELL = Path(__file__).resolve().parents[1]/"samples/curved/dome.stl"


class TrialPack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = study(SHELL, read_board(SHELL.with_name("jlc-b-registered.json")), hot="C4")
        cls.checked = review(SHELL, cls.base, spacers=[2,3.5,4,4.5], floor_z=0,
                             max_edits=1,power=8,rise=12,flow=2.4)

    def test_chosen_alternative_produces_only_its_own_replayable_prints(self):
        from board_shell.trial_pack import save_selection
        table = self.checked.table.report
        alternate = 4. if table["selected_mm"]!=4. else 3.5
        with TemporaryDirectory() as folder:
            dest = Path(folder)/"试件与复测"
            page = save_selection(SHELL,self.base,table,alternate,dest)
            self.assertEqual(page, dest/"试装与复测.html")
            check = verify_comparison(SHELL,None,dest)
            self.assertEqual(check.report["selected_mm"],alternate)
            self.assertEqual(check.best.report["seats"]["height_mm"],alternate)
            self.assertTrue((dest/"trial"/"section-before.stl").is_file())
            self.assertEqual(len(json.loads((dest/"方案对照.json").read_text("utf8"))["plans"]),3)
            with (dest/"待测记录.csv").open(encoding="utf-8-sig",newline="") as stream:
                rows=list(csv.reader(stream))
            self.assertEqual(len(rows),7)
            self.assertTrue(all(not any(row[3:]) for row in rows[1:]))
            self.assertIn("进风",page.read_text("utf8"))
            with self.assertRaises(ValidationError):
                save_selection(SHELL,self.base,table,alternate,dest)

    def test_blocked_changed_and_unlisted_never_write(self):
        from board_shell.trial_pack import save_selection
        from copy import deepcopy
        table=deepcopy(self.checked.table.report)
        with TemporaryDirectory() as folder:
            dest = Path(folder)/"拒绝"
            for h in (2.,4.5,7.,None):
                with self.assertRaises(ValidationError):
                    save_selection(SHELL,self.base,table,h,dest)
                self.assertFalse(dest.exists())
            table["rows"][2]["bottom_mm"]+=.2
            with self.assertRaises(ValidationError):
                save_selection(SHELL,self.base,table,4.,dest)
            self.assertFalse(dest.exists())
