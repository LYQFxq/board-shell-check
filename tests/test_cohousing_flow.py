"""Integrated flow uses saved native snapshots for unit tests; never a runtime fallback."""
from pathlib import Path
import json
import tempfile
import unittest
from dataclasses import replace

from test_cohousing import ROOT, boards
from board_shell.core import ValidationError
from board_shell.cohousing import load_study, bind_pair, analyse

STUDY = ROOT / "samples/cohousing/study.json"


class FlowTests(unittest.TestCase):
    def setUp(self):
        self.a,self.b,self.c=boards()
        self.study=load_study(STUDY,"offset")

    def test_same_pair_and_constraint_select_both_reviews_and_z_limit(self):
        pair=bind_pair(self.study,self.a,self.b)
        result=analyse(pair,lock="free",reserve=.20)
        self.assertEqual(result["status"],"pass")
        self.assertEqual(result["before"]["A"]["status"],"pass")
        self.assertEqual(result["before"]["B"]["status"],"fail")
        self.assertEqual(result["heights"]["nominal_lid_limit_mm"],21.4)
        self.assertEqual(result["heights"]["zones"][0]["max_height_mm"],18.4)
        self.assertEqual(result["heights"]["zones"][0]["board_xy"][0],[56.5,32.])
        self.assertEqual(result["selected"]["window"],[34.26,7.6,48.82,25.4])
        for key in ("A","B"):
            self.assertTrue(result["after"][key]["passed"])
            self.assertTrue(result["after"][key]["outline_passed"])
            self.assertEqual(len(result["after"][key]["rows"]),4)
            self.assertEqual(result["after"][key]["assembly"]["port_rows"][0]["required_clearance_mm"],.7)
        self.assertEqual(analyse(pair,lock="left")["selected"]["width_mm"],15.86)
        self.assertEqual(analyse(pair,lock="center")["selected"]["width_mm"],17.56)
        self.assertEqual(analyse(pair,lock="fixed")["status"],"blocked")

    def test_unrelated_rib_still_blocks_export_after_a_successful_window_solution(self):
        study=replace(self.study,assembly=ROOT/"samples/control-enclosure/assembly-rib.json")
        result=analyse(bind_pair(study,self.a,self.b))
        self.assertEqual(result["status"],"blocked")
        self.assertTrue(result["selected"]["feasible"])
        self.assertTrue(result["after"]["B"]["assembly"]["port_rows"][0]["passed"])
        self.assertIn("C4"," ".join(result["reasons"]))


    def test_reopened_full_tray_and_crop_pass_with_derived_drawings(self):
        from board_shell.shared_export import publish
        from board_shell.tray import read_tray, inspect_coupon
        from board_shell.assembly import load_assembly_file
        from board_shell.core import check_geometry, read_dxf
        pair=bind_pair(self.study,self.a,self.b)
        result=analyse(pair)
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)/"study"
            meta=publish(pair,result,folder)
            self.assertEqual(meta["status"],"pass")
            self.assertEqual(meta["print"]["datum_holes_mm"],[[25,25],[95,25]])
            self.assertEqual(meta["post_constraints"]["A"]["anchor_x_range"],[20.04,23.04])
            self.assertTrue((folder/"共壳设计评审.html").is_file())
            new,_=read_tray(folder/"revised-tray.stl")
            self.assertEqual(new.window,(34.26,7.6,48.82,25.4))
            self.assertEqual(inspect_coupon(folder/"front-coupon.stl",new),meta["print"])
            trial=meta["trial"]
            self.assertEqual(trial["standoff_mm"],8)
            self.assertEqual(trial["critical"]["A"]["side"],"left")
            self.assertEqual(trial["critical"]["B"]["side"],"right")
            for b in "AB":
                self.assertAlmostEqual(trial["critical"][b]["margin_mm"],.70,places=5)
            import math
            hole=32*1.6**2*math.sin(math.pi/32)
            win=14.56*17.8
            coupon=(80*14.5-2*hole)*1.5+(80*32-win)*1.5
            tray=(120*100-4*hole)*1.5+(87*67-84*64)*32-win*1.5
            self.assertAlmostEqual(trial["coupon_mm3"],coupon,places=2)
            self.assertAlmostEqual(trial["tray_mm3"],tray,places=2)
            self.assertAlmostEqual(trial["fraction"],coupon/tray,places=5)
            self.assertEqual(load_assembly_file(folder/"revised-assembly.json")["ports"][0]["required_clearance_mm"],.7)
            guide=read_dxf(folder/"layout-reference.dxf",require_holes=False)
            self.assertIn("A_AFTER_ANCHOR",[a["layer"] for a in guide["areas"]])
            for phase in ("before","after"):
                for label in ("A","B"):
                    obj=json.loads((folder/f"{phase}-{label}"/"检查结果.json").read_text("utf-8"))
                    replay=check_geometry(obj["pcb"],obj["panel"],obj["config"])
                    self.assertEqual(replay,obj["result"])
                    self.assertEqual(replay["passed"],(phase,label)!=("before","B"))
            with self.assertRaises(ValidationError):
                publish(pair,result,folder)

    def test_blocked_export_contains_diagnosis_and_never_a_print_file(self):
        from board_shell.shared_export import publish
        pair=bind_pair(load_study(STUDY,"rotate"),self.a,self.c)
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)/"rotate"
            meta=publish(pair,analyse(pair),folder)
            self.assertEqual(meta["status"],"blocked")
            self.assertFalse(list(folder.rglob("*.stl")))
            self.assertFalse((folder/"revised-assembly.json").exists())
            self.assertTrue((folder/"共壳设计评审.html").exists())

    def test_changed_source_or_tampered_proposal_refuses_to_publish(self):
        from board_shell.shared_export import publish
        with tempfile.TemporaryDirectory() as d:
            here=Path(d)
            shell=here/"source.stl"
            shell.write_bytes(self.study.shell.read_bytes())
            pair=bind_pair(replace(self.study,shell=shell),self.a,self.b)
            report=analyse(pair)
            report["selected"]["window"][2]=47.6
            with self.assertRaises(ValidationError):
                publish(pair,report,here/"tamper")
            report=analyse(pair)
            shell.write_bytes(shell.read_bytes()+b"!")
            with self.assertRaises(ValidationError):
                publish(pair,report,here/"stale")
            self.assertFalse((here/"tamper").exists())
            self.assertFalse((here/"stale").exists())


    def test_report_ties_port_choices_and_mesh_proof_to_the_correct_phase(self):
        from board_shell.shared_export import publish
        for name,b in (("offset",self.b),("rotate",self.c)):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as d:
                pair=bind_pair(load_study(STUDY,name),self.a,b)
                folder=Path(d)/name
                publish(pair,analyse(pair),folder)
                html=(folder/"共壳设计评审.html").read_text(encoding="utf8")
                for phrase in ("before-A/检查报告.html","before-B/检查报告.html","共用前窗","J1","review.json"):
                    self.assertIn(phrase,html)
                if name=="offset":
                    for term in ("14.56","15.86","17.56","18.74","21.34","23.04","after-B/检查报告.html",
                                 "front-coupon.stl","layout-reference.dxf","保留两个定位孔","未实物试装"):
                        self.assertIn(term,html)
                else:
                    self.assertNotIn("front-coupon.stl",html)
                    self.assertNotIn("after-B/",html)
                    self.assertIn("凹入",html)
                    self.assertIn("朝向",html)

    def test_cli_requires_new_directory_and_rejects_mixed_modes_before_eda(self):
        import subprocess,sys
        for args in (["--cohousing",str(STUDY)],["--cohousing",str(STUDY),"--project","x","--output","unknown"],
                     ["--cohousing",str(STUDY),"--output",str(ROOT)],["--window-lock","fixed","--version"]):
            task=subprocess.run([sys.executable,str(ROOT/"run.py"),*args],capture_output=True,timeout=8)
            self.assertNotEqual(task.returncode,0)
            self.assertNotIn(b"Traceback",task.stderr)


    def test_local_geometry_must_be_loaded_or_explicitly_declared_absent(self):
        study=replace(self.study,assembly=ROOT/"samples/control-enclosure/assembly-normal.json")
        pair=bind_pair(study,self.a,self.b)
        result=analyse(pair)
        self.assertEqual(result["status"],"blocked")
        self.assertIn("局部障碍"," ".join(result["reasons"]))
        for value in (False,1,"true",None):
            pair.model["confirmed_no_local_obstacles"]=value
            self.assertEqual(analyse(pair)["status"],"blocked")
        pair.model["confirmed_no_local_obstacles"]=True
        self.assertEqual(analyse(pair)["status"],"pass")
        self.assertEqual(analyse(pair)["local_basis"],"confirmed-none")
        conflict=bind_pair(self.study,self.a,self.b)
        conflict.model["confirmed_no_local_obstacles"]=True
        self.assertEqual(analyse(conflict)["status"],"blocked")

    def test_blocked_by_rib_keeps_proposed_review_without_manufacturing_files(self):
        from board_shell.shared_export import publish
        study=replace(self.study,assembly=ROOT/"samples/control-enclosure/assembly-rib.json")
        pair=bind_pair(study,self.a,self.b)
        with tempfile.TemporaryDirectory() as d:
            dest=Path(d)/"rib"
            summary=publish(pair,analyse(pair),dest)
            self.assertEqual(summary["status"],"blocked")
            self.assertEqual(summary["candidate_review"]["B"]["port"],"pass")
            self.assertEqual(summary["candidate_review"]["A"]["local"],"fail")
            self.assertIn("C4"," ".join(summary["reasons"]))
            self.assertIn("仅试算",(dest/"共壳设计评审.html").read_text("utf-8"))
            self.assertFalse(list(dest.rglob("*.stl")))


    def test_trial_switch_links_actual_front_to_each_placement_without_reversing_x(self):
        from board_shell.shared_export import publish
        pair=bind_pair(self.study,self.a,self.b)
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)/"guide"
            report=publish(pair,analyse(pair),folder)
            html=(folder/"共壳设计评审.html").read_text("utf-8")
            for phrase in ("前窗正视","外侧看向壳内","左前孔心","沿 +X","data-projection","视角指示"):
                self.assertIn(phrase,html)
            for stage,source in (("old",report["limits"]["boards"]),("new",report["post_constraints"])):
                for item in "AB":
                    self.assertIn('id="proj-'+stage+item+'"',html)
                    rect=source[item]["port"]["envelope_uz_mm"]
                    self.assertIn('data-envelope="'+",".join(str(x) for x in rect)+'"',html)
            self.assertNotIn("undefined mm",html)


    def test_joint_review_shows_limiting_pair_and_never_passes_a_missing_rib(self):
        from board_shell.shared_export import publish
        with tempfile.TemporaryDirectory() as root:
            for tag in ("rib","offset","missing"):
                pair=bind_pair(load_study(STUDY,tag),self.a,self.b)
                dest=Path(root)/tag
                data=publish(pair,analyse(pair),dest)
                html=(dest/"共壳设计评审.html").read_text("utf-8")
                a=data["review"]["before"]["A"]
                if tag=="missing":
                    self.assertEqual(a["joint_status"],"incomplete")
                    self.assertEqual(a["status"],"pass")
                    self.assertIsNone(a["critical_pair"])
                    self.assertIn("资料不足",html)
                    self.assertFalse(list(dest.rglob("*.stl")))
                else:
                    m=a["critical_pair"]
                    self.assertEqual((m["obstacle_id"],m["ref"]),("RIB1","C4"))
                    self.assertTrue(m["same_class_both"])
                    self.assertAlmostEqual(m["upper_limit"]["required_base_mm"],28.8)
                    self.assertAlmostEqual(m["upper_limit"]["excess_mm"],-2.8 if tag=="rib" else .2)
                    self.assertIn("28.8 mm",html)
                    self.assertIn("还需提高 2.8 mm" if tag=="rib" else "裕量 0.2 mm",html)
