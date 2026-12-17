"""The revision desk must work on unconfigured custom designs as well as the built-in cases."""
import csv
import re
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from board_shell.design_review import review_items, expansion, format_mm
from board_shell.design_project import open_project, save_project
from board_shell.layout_project import make_plan, assess, baseline
from board_shell.layout_export import write_bundle, replay_bundle
from board_shell.layout_scene import manual_scene
from board_shell.layout_reuse import output_allowed
from board_shell.module_library import read_catalog

SAMPLES = Path(__file__).resolve().parents[1]/"samples/layout"


class RevisionReview(unittest.TestCase):
    def setUp(self):
        self.scene = manual_scene([120, 76, 60])
        self.lib = read_catalog(SAMPLES/"modules.json")
        self.rows = [dict(id="OPTIC", part="CAM44", uv=[60, 30], face="front")]
        self.old = baseline(make_plan(self.scene, self.lib, self.rows))

    def check(self, *, edge=0, required=True):
        plan = make_plan(self.scene, self.lib, self.rows, baseline=self.old,
                         reuse=dict(hole=.3, edge=edge, required=required))
        r = assess(self.scene, plan)
        saved = deepcopy((self.scene, plan, r))
        items = review_items(self.scene, plan, r)
        self.assertEqual((self.scene, plan, r), saved)
        return plan, r, items

    def test_old_centre_growth_is_diameter_and_has_a_physical_limit(self):
        self.rows[0]["turn"] = 180
        plan, r, items = self.check()
        issue, = [a for a in items if a.kind=="cut"]
        self.assertEqual((issue.part,issue.face,issue.level), ("OPTIC","front","需改"))
        self.assertIn("6.000",issue.basis)
        self.assertIn("24.000",issue.action)
        self.assertIn("改前 0°，当前 180°",issue.action)
        self.assertIn("试回 0°",issue.action)
        self.assertFalse(output_allowed(r))
        self.assertEqual(len([a for a in items if a.kind=="panel"]),1)
        row = r["reuse"]["rows"][issue.index]
        size = expansion(self.scene,r,row)
        self.assertAlmostEqual(size["need"][2],24)
        self.assertGreater(size["reserve"],0)
        self.assertIn("单处",issue.action)
        self.assertTrue(any(x.kind=="air" and x.level=="待核" for x in items))

    def test_wall_and_neighbour_and_protected_hole_cannot_disappear(self):
        self.rows[0]["uv"]=[13,30]
        self.old=baseline(make_plan(self.scene,self.lib,self.rows))
        self.rows[0]["turn"]=180
        self.scene["protected"]=[dict(ref="备用口",face="front",shape=[26,30,3])]
        _, r, items=self.check(edge=.2)
        row, = [i for i in r["reuse"]["rows"] if i["kind"]=="window"]
        bound = expansion(self.scene,r,row)
        self.assertAlmostEqual(bound["need"][2],24.4)
        self.assertAlmostEqual(bound["maximum"],15)
        self.assertEqual(bound["against"],"备用口")
        self.assertLess(bound["reserve"],0)
        issue, = [a for a in items if a.kind=="cut"]
        self.assertIn("不可",issue.action)
        self.assertIn("备用口",issue.action)
        self.assertFalse(output_allowed(r))

    def test_rectangular_growth_only_touches_deficient_edges(self):
        part=self.lib["CAM44"]
        part["cuts"]=[[0,0,8,8]]
        self.old=baseline(make_plan(self.scene,self.lib,self.rows))
        part["cuts"]=[[3,0,8,6]]
        _,r,items=self.check(edge=.5)
        issue, = [a for a in items if a.kind=="cut"]
        b=expansion(self.scene,r,r["reuse"]["rows"][issue.index])
        self.assertEqual(b["need"],[61.75,30.,11.5,8.])
        self.assertIn("U+",issue.action)
        self.assertIn("3.500",issue.action)
        self.assertNotIn("V+",issue.action)

    def test_no_cut_suggestion_on_holes_or_unmatched_features(self):
        self.rows[0]["uv"]=[60.49,30]
        _,r,items=self.check(required=False)
        self.assertTrue(output_allowed(r))
        self.assertEqual(sum(a.kind=="cut" and "孔中心" in a.basis for a in items),4)
        for x in items:
            if x.kind=="cut" and "孔中心" in x.basis:
                self.assertNotIn("扩窗",x.action)
        self.rows[0]["face"]="back"
        _,r,items=self.check()
        self.assertEqual(sum(x.kind=="cut" for x in items),10)
        self.assertFalse(any("扩窗" in x.action for x in items if x.kind=="cut"))
        self.assertEqual({x.face for x in items if x.kind=="panel"},{"front","back"})

    def test_zero_is_not_a_positive_allowance_and_no_fake_zero(self):
        from board_shell.layout_report import n
        for val in (-.000011,.000011):
            self.assertNotEqual(float(n(val)),0)
        self.assertEqual(n(-1e-10),"0")
        self.assertNotEqual(format_mm(-.000011),"-0.000")
        self.assertNotEqual(format_mm(.000011),"0.000")
        self.assertEqual(format_mm(-1e-10),"0.000")
        _,r,items=self.check()
        self.assertEqual(r["reuse"]["status"],"ok")
        self.assertFalse(any(i.level=="需改" for i in items))
        self.assertIn("0.000",next(i.basis for i in items if i.kind=="panel"))

    def test_changed_service_without_a_collision_stays_open(self):
        self.lib["CAM44"]["service"]=[[1,-3,10,15,3,14]]
        _,r,items=self.check()
        self.assertTrue(output_allowed(r))
        service, = [a for a in items if a.kind=="service"]
        self.assertEqual(service.level,"待核")
        self.assertIn("线长",service.action)
        self.assertTrue(any(i.kind=="trial" for i in items))

    def test_equal_counts_show_actual_service_change_not_an_inferred_match(self):
        self.lib["CAM44"]["service"]=[[1,-3,10,15,3,14]]
        self.old=baseline(make_plan(self.scene,self.lib,self.rows))
        self.lib["CAM44"]["service"]=[[-15,-3,10,-1,3,14]]
        _,_,items=self.check()
        service, = [i for i in items if i.kind=="service"]
        self.assertIn("X  61.000 至 75.000 → 45.000 至 59.000",service.basis)
        self.assertNotIn("Y  ",service.basis)
        self.assertNotIn("Z  ",service.basis)

    def test_no_datum_free_space_or_no_vents_is_not_full_approval(self):
        plan=make_plan(self.scene,self.lib,self.rows)
        r=assess(self.scene,plan)
        items=review_items(self.scene,plan,r)
        self.assertTrue({"datum","air","scope"} <= {i.kind for i in items})
        self.assertNotIn("panel",{i.kind for i in items})

    def test_hand_off_is_exported_for_failed_work_and_replayed_exactly(self):
        self.rows[0]["turn"]=180
        self.lib["CAM44"]["name"]="=1+1 <试验>"
        plan,r,items=self.check()
        with TemporaryDirectory() as tmp:
            project=Path(tmp)/"新人项目.bscproj"
            save_project(project,self.scene,plan)
            folder=Path(tmp)/"核对记录"
            with open_project(project) as doc:
                write_bundle(doc.scene,doc.plan,folder)
                self.assertEqual(replay_bundle(folder,expected_plan=doc.plan),r)
            self.assertFalse(list(folder.glob("*.dxf")))
            sheet=folder/"改版复核.csv"
            html=(folder/"机械复核.html").read_text("utf8")
            self.assertIn(sheet.name,html)
            self.assertIn("24.000",html)
            self.assertNotIn("<试验>",html)
            self.assertIn("&lt;试验&gt;",html)
            self.assertIn('aria-label="报告目录"',html)
            links=re.findall(r'<a href="#(section-\d+)">',html)
            self.assertGreaterEqual(len(links),3)
            for link in links:
                self.assertEqual(html.count(f'id="{link}"'),1)
            with sheet.open(encoding="utf-8-sig",newline="") as stream:
                data=list(csv.reader(stream))
            self.assertEqual(len(data),len(items)+1)
            heading=html.split("</h1>")[0].split("<h1>")[-1]
            for name in ("需改","待核"):
                expected=sum(row[0]==name for row in data[1:])
                self.assertGreater(expected,0)
                self.assertIn(f">{name} {expected} 项<",heading)
            self.assertTrue(all(not col.startswith(("=","+","-","@")) for row in data for col in row))
            sheet.write_bytes(sheet.read_bytes()+b"bad")
            self.assertRaises(ValueError,replay_bundle,folder)
