"""The normal trial and automatic stock path must use the same actual input."""
from pathlib import Path
from queue import Queue
from threading import Event
from tempfile import TemporaryDirectory
import unittest

from board_shell.core import ValidationError
from board_shell.ui_retrofit import _job

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT/"samples/curved/dome.stl"
BOARD = SHELL.with_name("jlc-b-registered.json")


def automatic(**updates):
    q = dict(source=("board",BOARD), cover=SHELL, profile=None,
             values=dict(hot="C4", power="8",rise="12", flow="2.4",allow=True),
             inventory=dict(spacers="2，3.5  4  4.5", floor_z="0", max_edits="1"))
    q.update(updates)
    return q


def worker(q):
    events = Queue()
    _job("plans",q,events,Event())
    while True:
        tag, result = events.get()
        if tag != "progress":
            return tag,result


class Preflight(unittest.TestCase):
    def test_collect_missing_fields_no_invented_power_or_datum(self):
        from board_shell.fit_request import inspect_inputs
        q = automatic(values=dict(sw="12",hot=""),inventory=dict(spacers="", floor_z="", max_edits="-1"))
        issues, params = inspect_inputs(q)
        for required in ("底盖","隔套","改动","发热","热源","总高"):
            self.assertIn(required, " ".join(issues))
        self.assertIsNone(params)

    def test_exact_sidecar_is_only_a_suggestion(self):
        from board_shell.fit_request import profile_hint
        with TemporaryDirectory() as folder:
            project=Path(folder)/"测试.eprj3"
            project.touch()
            (project.parent/"测试_旧.obj").touch()
            self.assertIsNone(profile_hint(project))
            exact=project.with_suffix(".csv")
            exact.touch()
            self.assertEqual(profile_hint(project),exact)
            project.with_suffix(".obj").touch()
            self.assertIsNone(profile_hint(project))

    def test_original_files_and_upper_limit_protected_in_worker(self):
        before = [p.read_bytes() for p in (SHELL,BOARD)]
        from unittest.mock import patch
        from board_shell import retrofit
        with patch.object(retrofit, "select_part", wraps=retrofit.select_part) as load:
            tag, payload = worker(automatic())
        self.assertEqual(load.call_count, 1)
        self.assertEqual(tag,"done",str(payload)[:90])
        base,guard,paths,files,package = payload
        self.assertTrue(paths)
        self.assertIn("section-before.stl", files)
        self.assertIn("section-after.stl", files)
        self.assertIn(BOARD,guard["files"])
        self.assertEqual(base.report["options"]["hot"],"C4")
        self.assertEqual(len(package.plans),3)
        self.assertFalse(package.plans[0]["spacer_mm"])
        rows = package.table.report["rows"]
        self.assertEqual(rows[0]["blocked"],["budget"])
        self.assertLess(rows[-1]["bottom_mm"],1)
        self.assertIn("floor",rows[-1]["blocked"])
        self.assertEqual([p.read_bytes() for p in (SHELL,BOARD)],before)

    def test_changed_source_before_comparing_invalidates_prepared_shell(self):
        from unittest.mock import patch
        from board_shell import fit_plans
        review = fit_plans.review
        with TemporaryDirectory() as folder:
            body = Path(folder)/"copy.stl"
            body.write_bytes(SHELL.read_bytes())
            def replace_and_review(path, *args, **kw):
                body.write_bytes(b"changed in another application")
                return review(path, *args, **kw)
            with patch.object(fit_plans, "review", replace_and_review):
                tag, payload = worker(automatic(cover=body))
            self.assertEqual(tag,"done")
            self.assertIsInstance(payload[-1],list)
            self.assertIn("不一致",payload[-1][0])
            self.assertEqual(body.read_bytes(),b"changed in another application")

    def test_without_measured_flow_do_not_publish_a_choice(self):
        tag,payload = worker(automatic(values=dict(hot="C4", power="8",rise="12",flow="",allow=True),
                                        inventory=dict(spacers="4",floor_z="0",max_edits="1")))
        self.assertEqual(tag,"done",str(payload)[:90])
        package=payload[-1]
        self.assertTrue(all(p["spacer_mm"] is None for p in package.plans))
        self.assertIn("风量",package.plans[-1]["reason"])
        self.assertGreater(package.table.report["air"]["required_m3h"],1.9)
