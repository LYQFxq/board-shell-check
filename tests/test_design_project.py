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

    def test_approved_snapshot_uses_its_actual_layout_and_protects_fixed_datum(self):
        from board_shell.design_project import old_panel
        from board_shell.layout_project import make_plan, write_plan
        scene=manual_scene([120,76,60])
        lib=read_catalog(SAMPLES/"modules.json")
        rows=[dict(id="LENS",part="CAM44",face="front",uv=[60,30])]
        p=make_plan(scene,lib,rows)
        old=make_plan(scene,lib,[dict(rows[0],turn=180)],baseline=baseline(p))
        src=self.root/"原排布.json"
        write_plan(scene,old,src)
        save_project(self.target,scene,old)
        for path in (src,self.target):
            result=old_panel(scene,p,path)
            self.assertEqual(result["baseline"],baseline(old))
            self.assertEqual(assess(scene,result)["changes"][0]["delta"],[6.,0.])
            self.assertNotIn("baseline",p)
            other=manual_scene([130,76,60])
            with self.assertRaisesRegex(ValidationError,"内腔"):
                old_panel(other,make_plan(other,lib,rows),path)
        with self.assertRaises(ValidationError):
            old_panel(scene,p,SAMPLES/"seven.json")

    def test_changed_service_volume_is_visible_even_with_matched_openings(self):
        from board_shell.layout_project import make_plan
        from board_shell.layout_export import write_bundle
        scene = manual_scene([120,76,60])
        lib=read_catalog(SAMPLES/"modules.json")
        rows=[dict(id="LENS",part="CAM44",face="front",uv=[60,30])]
        before=make_plan(scene,lib,rows)
        lib["CAM44"]["service"]=[[-3.,-2.,7.,3.,2.,77.]]
        after=make_plan(scene,lib,rows,baseline=baseline(before),reuse=dict(hole=.3,edge=0.))
        report=assess(scene,after)
        self.assertFalse(report["passed"])
        self.assertEqual(report["reuse"]["status"],"ok")
        self.assertTrue(report["impact"][0]["service_changed"])
        self.assertLess(report["impact"][0]["current"]["reserve"],0)
        out=write_bundle(scene,after,self.root/"结果")
        self.assertIn("接线预留",out["html"].read_text("utf8"))
        self.assertIn("LENS/S1",(out["path"]/"装配变更.csv").read_text("utf-8-sig"))

    def test_preserve_3d_extents_on_service_only_change_even_with_constant_margin(self):
        from board_shell.layout_project import make_plan
        from board_shell.layout_export import write_bundle,replay_bundle
        import csv
        scene = manual_scene([120,76,60])
        lib=read_catalog(SAMPLES/"modules.json")
        rows=[dict(id="LENS",part="CAM44",face="front",uv=[60,30])]
        lib["CAM44"]["service"]=[[22,-4,3,30,4,4]]
        before=make_plan(scene,lib,rows)
        lib["CAM44"]["service"]=[[-30,-4,3,-22,4,4]]
        after=make_plan(scene,lib,rows,baseline=baseline(before),reuse=dict(hole=.3,edge=0.))
        report=assess(scene,after)
        out=write_bundle(scene,after,self.root/"结果")
        self.assertEqual(report["changes"],[])
        self.assertEqual(report["impact"][0]["previous"]["reserve"],report["impact"][0]["current"]["reserve"])
        path=out["path"]/"接线预留.csv"
        with path.open("r",encoding="utf-8-sig",newline="") as f:
            header,old,new=csv.reader(f)
        self.assertEqual(old[:4],["LENS","改前","前板","S1"])
        self.assertEqual(new[:4],["LENS","当前","前板","S1"])
        self.assertEqual(list(map(float,old[4:])),[82,3,26,90,4,34])
        self.assertEqual(list(map(float,new[4:])),[30,3,26,38,4,34])
        page=out["html"].read_text("utf8")
        self.assertIn('href="接线预留.csv"',page)
        self.assertIn('class="prior-service"',page)
        self.assertIn("线长",page)
        self.assertEqual(replay_bundle(out["path"]),report)
        path.write_text("错误坐标",encoding="utf8")
        with self.assertRaises(ValidationError):
            replay_bundle(out["path"])

    def test_ambiguous_extra_missing_or_changed_evidence_leaves_no_unpacked_work(self):
        scene, plan = open_plan(SAMPLES/"lid.json",read_catalog(SAMPLES/"modules.json"),SAMPLES/"dual")
        save_project(self.target,scene,plan)
        with zipfile.ZipFile(self.target) as src:
            files={k:src.read(k) for k in src.namelist()}
        work=self.root/"临时区"
        work.mkdir()
        for i,changes in enumerate(({"unexpected.txt":b"x"},{"review.json":b"other"},
                                     {"after-A/检查结果.json":None},{"design.json":b"[]"})):
            dest=self.root/f"坏工程{i}.bscproj"
            with zipfile.ZipFile(dest,"w") as dst:
                for key,content in {**files,**changes}.items():
                    if content is not None:
                        dst.writestr(key,content)
            with self.assertRaises(ValidationError):
                open_project(dest,scratch=work)
            self.assertFalse(list(work.iterdir()))
        with open_project(self.target,scratch=work) as doc:
            self.assertTrue(doc.scene.proof.path.is_relative_to(work))
        self.assertFalse(list(work.iterdir()))
