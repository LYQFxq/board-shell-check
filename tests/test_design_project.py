"""Designer projects reopen without a local catalogue or the former review directory."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import unittest
import zipfile

from board_shell.core import ValidationError
from board_shell.layout_project import assess, baseline, open_plan
from board_shell.layout_scene import manual_scene
from board_shell.module_library import read_catalog
from board_shell.design_project import open_project, save_project

SAMPLES = Path(__file__).resolve().parents[1] / "samples/layout"


class DesignProjects(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.target = self.root / "共壳方案 B.bscproj"

    def test_relocated_two_board_review_recalculates_without_the_source_tree(self):
        dual = self.root / "旧位置"
        shutil.copytree(SAMPLES/"dual", dual)
        scene, plan = open_plan(SAMPLES/"thermal.json", read_catalog(SAMPLES/"modules.json"), dual)
        plan["baseline"] = baseline(plan)
        plan["placements"][0]["uv"][0] += 1.
        expected = assess(scene, plan)
        selected = plan["placements"][-1]
        save_project(self.target, scene, plan, selected=selected["id"], face=selected["face"])
        shutil.move(self.target, self.root/"改名.bscproj")
        shutil.rmtree(dual)
        with open_project(self.root/"改名.bscproj") as reopened:
            self.assertEqual(reopened.selected, selected["id"])
            self.assertEqual(reopened.face, selected["face"])
            self.assertEqual(reopened.plan, plan)
            self.assertEqual(assess(reopened.scene, reopened.plan), expected)
            path = reopened.scene.proof.path
            self.assertTrue(path.exists())
            self.assertNotIn(str(self.root), str(reopened.plan))
        self.assertFalse(path.exists())

    def test_blank_project_and_revision_guard(self):
        scene = manual_scene([100, 60, 44])
        token = save_project(self.target, scene, None, face="front")
        with open_project(self.target) as reopened:
            self.assertEqual(reopened.scene, scene)
            self.assertIsNone(reopened.plan)
            self.assertEqual(reopened.face, "front")
            self.assertEqual(reopened.token, token)
        with self.assertRaises(ValidationError):
            save_project(self.target, scene, None)
        token2 = save_project(self.target, manual_scene([110, 60, 44]), None, expected=token)
        self.assertNotEqual(token2, token)
        original = self.target.read_bytes()
        with self.assertRaisesRegex(ValidationError, "变化|另存"):
            save_project(self.target, scene, None, expected=token)
        self.assertEqual(self.target.read_bytes(), original)
