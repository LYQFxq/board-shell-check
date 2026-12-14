"""Public layout API: mechanical placement in source coordinates; no user data."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import math
import unittest

from board_shell.core import ValidationError
from board_shell.module_library import read_catalog

ROOT=Path(__file__).resolve().parents[1]
SAMPLES=ROOT/"samples/layout"
CATALOG=SAMPLES/"modules.json"


class CatalogTests(unittest.TestCase):
    def test_fan_mount_pattern_is_rigid_and_uses_envelope_including_pads(self):
        parts=read_catalog(CATALOG)
        fan=parts["F40"]
        self.assertEqual(fan["size"],[40,40,12])
        self.assertEqual({tuple(h[:2]) for h in fan["holes"]},{(-16,-16),(16,-16),(16,16),(-16,16)})
        self.assertEqual(fan["free_air_m3h"],8.2)
        self.assertIn("Noctua",fan["source"])
        self.assertTrue({"fan","camera","display","battery","connector"}<={v["kind"] for v in parts.values()})

    def test_a_bad_manufacturer_record_is_not_silently_corrected(self):
        sample=json.loads(CATALOG.read_text("utf-8"))
        with TemporaryDirectory() as work:
            for key,mutation in (("holes",[[0,0,4]]),("holes",[[19.5,0,3]]),("id","cam"),
                                 ("size",[40,40,False]),("free_air_m3h",-1),("szie",[3,4,8]),
                                 ("service",[[0,0,4,8,9,-1]])):
                doc=deepcopy(sample)
                doc["parts"][0][key]=mutation
                f=Path(work)/"bad.json"
                f.write_text(json.dumps(doc),"utf-8")
                with self.subTest(field=key,change=mutation),self.assertRaises(ValidationError):
                    read_catalog(f)

def place(key="F40",uv=(60,50),face="top",name="FAN1",turn=0,locked=False):
    return dict(id=name,part=key,face=face,uv=list(uv),turn=turn,locked=locked)


class LinkedTests(unittest.TestCase):
    def test_linked_lid_hits_real_capacitor_and_rib_on_both_versions(self):
        from board_shell.layout import review_scene, check
        scene=review_scene(SAMPLES/"dual")
        self.assertEqual(scene["box"],[18,18,0,102,82,32])
        report=check(scene,read_catalog(CATALOG),[place()])
        self.assertFalse(report["passed"])
        for version in "AB":
            issues={i["against"]:i for i in report["issues"] if i["board"]==version}
            self.assertAlmostEqual(issues["C4"]["dz"],-7.8)
            self.assertEqual(issues["RIB1"]["code"],"overlap")
            self.assertEqual(issues["C4"]["part"],"FAN1")
        self.assertEqual(report["members"][0]["box"],[40,30,20,80,70,32])

    def test_mounting_pads_explain_clearance_versus_no_pads(self):
        from board_shell.layout import review_scene, check
        scene=review_scene(SAMPLES/"dual")
        lib=read_catalog(CATALOG)
        with_pads=check(scene,lib,[place(uv=(50,60))])
        without_pads=check(scene,lib,[place("F40B",(50,60))])
        self.assertTrue(without_pads["passed"])
        self.assertEqual({i["board"] for i in with_pads["issues"] if i["against"]=="D2"},{"A","B"})
        for i in with_pads["issues"]:
            self.assertEqual(i["code"],"gap")
            self.assertAlmostEqual(i["actual"],.4)
            self.assertEqual(i["required"],1)
        self.assertEqual(without_pads["members"][0]["holes"][2],[66.,76.,3.3])
        self.assertAlmostEqual(without_pads["closest"][0]["actual"],1.4)
        with self.assertRaises(ValidationError):
            check(scene,lib,[place(uv=(50,60))],{"gap":.2})

    def test_snapshot_does_not_trust_a_modified_pass_report(self):
        from board_shell.layout import review_scene
        import hashlib
        import shutil
        with TemporaryDirectory() as t:
            d=Path(t)/"dual"
            shutil.copytree(SAMPLES/"dual",d)
            meta=d/"review.json"
            record=json.loads(meta.read_bytes())
            key="after-B/检查结果.json"
            doc=json.loads((d/key).read_bytes())
            doc["result"]["assembly"]["obstacle_check"]["obstacles"]=[]
            (d/key).write_text(json.dumps(doc),"utf-8")
            record["files"][key]=hashlib.sha256((d/key).read_bytes()).hexdigest()
            meta.write_text(json.dumps(record),"utf-8")
            with self.assertRaises(ValidationError):
                review_scene(d)

class PlacementTests(unittest.TestCase):
    def test_avoid_pads_on_two_real_boards_reproducible_and_locked_axes(self):
        from board_shell.layout import review_scene,check
        from board_shell.layout_solve import solve
        s=review_scene(SAMPLES/"dual")
        lib=read_catalog(CATALOG)
        r=solve(s,lib,[place()],step=2)
        self.assertEqual(len(r["options"]),3)
        self.assertGreaterEqual(len({tuple(o["placements"][0]["uv"]) for o in r["options"]}),3)
        self.assertEqual(solve(s,lib,[place()],step=2),r)
        for option in r["options"]:
            p=option["placements"][0]
            self.assertEqual((p["part"],p["turn"],p["face"]),("F40",0,"top"))
            self.assertTrue(check(s,lib,[p])["passed"])
            self.assertAlmostEqual(p["uv"][1],61.75)
        fail=solve(s,lib,[place(locked=True)],step=2)
        self.assertEqual(fail["options"],[])
        self.assertIn("FAN1",fail["reason"])

    def test_multiface_permutation_includes_service_and_respects_region(self):
        from board_shell.layout import manual_scene,check
        from board_shell.layout_solve import solve
        plan=json.loads((SAMPLES/"seven.json").read_bytes())
        s=manual_scene(plan["space"])
        lib=read_catalog(CATALOG)
        orig=deepcopy(plan["placements"])
        base=check(s,lib,plan["placements"])
        self.assertFalse(base["passed"])
        self.assertTrue(any("/S1" in i["feature"] for i in base["issues"]))
        r=solve(s,lib,plan["placements"],step=plan["step"])
        self.assertEqual(orig,plan["placements"])
        self.assertEqual(len(r["options"]),3)
        for option in r["options"]:
            rows=option["placements"]
            self.assertTrue(check(s,lib,rows)["passed"])
            self.assertTrue(check(s,lib,list(reversed(rows)))["passed"])
            for row,source in zip(rows,orig):
                self.assertEqual(row["face"],source["face"])
                if row["locked"]:
                    self.assertEqual(row["uv"],source["uv"])
                if not row["rotate"]:
                    self.assertEqual(row["turn"],0)
                if "region" in row:
                    x,y,X,Y=row["region"]
                    self.assertTrue(x<=row["uv"][0]<=X and y<=row["uv"][1]<=Y)
        self.assertGreater(max(o["reserve"] for o in r["options"]),0)

class CoolingTests(unittest.TestCase):
    def test_vent_sweep_marks_boards_and_does_not_certify_cooling(self):
        from board_shell.layout import review_scene,check
        from board_shell.layout_cooling import screen
        scene=review_scene(SAMPLES/"dual")
        parts=read_catalog(CATALOG)
        r=check(scene,parts,[place(uv=(50,61.75))])
        self.assertTrue(r["passed"])
        c=dict(fan="FAN1",watts=20,rise=10,depth=12)
        out=screen(scene,parts,r,c)
        self.assertAlmostEqual(out["required_m3h"],6.2)
        self.assertEqual(out["status"],"unverified")
        self.assertEqual({b["board"] for b in out["obstructions"] if b["ref"]=="PCB"},{"A","B"})
        self.assertEqual(screen(scene,parts,r,dict(c,watts=30))["status"],"insufficient")
        self.assertFalse(screen(scene,parts,r,dict(c,depth=1))["obstructions"])
        for override in ({"rise":0},{"fan":"bad"},{"depth":-1},{"watts":float("nan")}):
            with self.assertRaises(ValidationError):
                screen(scene,parts,r,dict(c,**override))

class AxisTests(unittest.TestCase):
    def test_projection_on_six_faces_and_rigid_rotation_of_asymmetric_camera(self):
        from board_shell.layout import manual_scene,check
        s=manual_scene([140,150,160])
        parts=read_catalog(CATALOG)
        for face,expected in dict(top=[58,67,148,82,93,160],bottom=[58,67,0,82,93,12],
                                  front=[58,0,67,82,12,93],back=[58,138,67,82,150,93],
                                  left=[0,58,67,12,82,93],right=[128,58,67,140,82,93]).items():
            with self.subTest(face=face):
                r=check(s,parts,[place("CAM",(70,80),face,"LENS",90)])
                self.assertTrue(r["passed"])
                m=r["members"][0]
                self.assertEqual(m["box"],expected)
                self.assertEqual(m["cuts"],[[70,82,12]])
                self.assertEqual(m["holes"][0],[79,70,2.4])

    def test_manual_and_locked_values_fail_closed_and_outside_is_detected(self):
        from board_shell.layout import manual_scene,check
        s=manual_scene([140,150,160])
        parts=read_catalog(CATALOG)
        for change in (dict(turn=45),dict(locked="no"),dict(face=[]),dict(region=[2,2,1,2]),
                       dict(uv=[None,50]),dict(rotate=1),dict(id="../CON"),dict(ids="x")):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                check(s,parts,[dict(place(),**change)])
        with self.assertRaises(ValidationError):
            check(s,parts,[place(),place(name="fan1")])
        self.assertFalse(check(s,parts,[place(uv=[18,50])])["passed"])
        self.assertFalse(check(s,parts,[place()],dict(web=12))["passed"])
