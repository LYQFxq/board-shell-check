"""Save the original geometry only. Re-run comparisons rather than trusting saved verdicts."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from board_shell.core import ValidationError


class Revisions(unittest.TestCase):
    def fixtures(self):
        from board_shell.rear_map import Plate, Fixture, Opening
        from board_shell.reuse_sheet import Job
        left=Plate("控制板.eprj3",((0,0),(80,0),(80,60),(0,60)),((5,5,3.2),),
                   (Opening("J1.1",17.5,12,0,.9,.9,"焊盘包络"),
                    Opening("J1.2",22.58,12,.9,kind="焊盘包络")),
                   source="原生 PCB",digest="1"*64,complete=False)
        right=replace(left,marks=tuple(replace(q,x=q.x+3.) for q in left.marks),digest="2"*64)
        a=Job("同壳",left,(Fixture("S1",28,12,5.7),Fixture("S2",21,7,5.7)),.25,.2,{})
        return a,replace(a,plate=right)

    def test_same_filename_is_not_evidence_of_a_match(self):
        from board_shell.reuse_sheet import compare
        a,b=self.fixtures()
        rows={q.key:q for q in compare(a,b,aligned=False)}
        self.assertIn("同名",rows["edge"].note)
        self.assertNotIn("ΔX",rows["S1"].note)
        rows={q.key:q for q in compare(a,b,aligned=True)}
        self.assertIn("同名",rows["edge"].note)
        self.assertIn("2 处",rows["edge"].note)
        self.assertIn("J1.2",rows["S1"].note)
        self.assertIn("ΔX +3.000",rows["S1"].note)
        self.assertIn("投影重叠",rows["S1"].note)
        self.assertEqual(rows["S1"].action,"待补量")
        self.assertTrue(rows["S1"].attention)
        self.assertFalse(rows["S2"].attention)
        self.assertNotIn("同名",compare(a,a,aligned=True)[0].note)

    def test_export_contains_only_unique_centres_after_alignment(self):
        from board_shell.precheck_report import export_folder
        import csv
        a,b=self.fixtures()
        with TemporaryDirectory() as tmp:
            folder=export_folder(b,tmp,original=a,aligned=True)
            self.assertTrue((folder/"中心位移.csv").exists())
            data=list(csv.reader((folder/"中心位移.csv").read_text("utf-8-sig").splitlines()))
            self.assertEqual(len(data),3)
            self.assertEqual({r[0] for r in data[1:]},{"J1.1","J1.2"})
            self.assertTrue(all([float(x) for x in r[-2:]]==[3.,0.] for r in data[1:]))
            html=(folder/"装配预检.html").read_text("utf8")
            self.assertIn("中心位移.csv",html)
            self.assertIn("同名",html)
            self.assertIn("ΔX +3.000",(folder/"复用清单.csv").read_text("utf-8-sig"))
            for doc,ok in ((b,False),(a,True)):
                x=export_folder(doc,tmp,original=a,aligned=ok)
                self.assertFalse((x/"中心位移.csv").exists())
                self.assertNotIn("中心位移.csv",(x/"装配预检.html").read_text("utf8"))

    def test_ambiguous_generated_mixed_or_submicron_marks_are_not_mapped(self):
        from board_shell.reuse_sheet import centre_moves
        a,b=self.fixtures()
        x,y=b.plate.marks
        self.assertEqual(set(centre_moves(a,b,aligned=True)),{"J1.1","J1.2"})
        for v in (False,None):
            self.assertFalse(centre_moves(a,b,aligned=v))
        self.assertFalse(centre_moves(a,replace(b,shell="其他壳"),aligned=True))
        self.assertFalse(centre_moves(a,replace(b,plate=replace(b.plate,source="Gerber")),aligned=True))
        self.assertFalse(centre_moves(a,replace(b,plate=replace(b.plate,marks=(y,x,x,y))),aligned=True))
        self.assertFalse(centre_moves(a,replace(b,plate=replace(b.plate,marks=(replace(y,kind="待核孔"),))),aligned=True))
        z=replace(a.plate.marks[1],x=22.58094)
        self.assertFalse(centre_moves(a,replace(b,plate=replace(b.plate,marks=(z,))),aligned=True))
        def masked(ref,n):
            mark=replace(y,kind="开窗",ref=ref,x=25+n)
            return replace(a,plate=replace(a.plate,source="Gerber",marks=(mark,)))
        self.assertFalse(centre_moves(masked("开窗 1",0),masked("开窗 1",1),aligned=True))
        self.assertEqual(set(centre_moves(masked("USB1.A1",0),masked("USB1.A1",1),aligned=True)),{"USB1.A1"})


class Reuse(unittest.TestCase):
    def test_by_ref_projection_before_after_dimensions_and_partial_prices(self):
        from board_shell.reuse_sheet import practice, compare, tally
        a,b=practice()
        changes=compare(a,b,aligned=True)
        rows={r.key:r for r in changes}
        self.assertEqual(rows["S1"].action,"沿用")
        self.assertIn("JP2.2",rows["S2"].after)
        self.assertIn("重叠",rows["S2"].note)
        self.assertEqual(rows["S2"].action,"待补量")
        self.assertEqual(rows["height"].action,"需换件")
        self.assertEqual(rows["head"].action,"需换件")
        self.assertEqual(rows["sink"].action,"沿用")
        self.assertEqual(tally(changes,{}),(None,0,2))
        self.assertEqual(tally(changes,{"head":"1.20"}),(120,1,2))
        self.assertEqual(tally(changes,{"head":"0","height":"3.65"}),(365,2,2))
        for costs in ({"head":"-0.1"},{"S1":"3.0"},{"height":"5元"},{"head":"1.009"}):
            with self.assertRaises(ValidationError):
                tally(changes,costs)
        moved=replace(b,spots=(b.spots[0],replace(b.spots[1],y=31.75)))
        fix={r.key:r for r in compare(a,moved,aligned=True)}
        self.assertEqual(fix["S2"].action,"需改壳")
        self.assertEqual(tally(fix.values(),{}),(None,0,3))
        self.assertIn("J2.1",fix["S2"].after)

    def test_wrong_shell_no_matching_or_incomplete_data(self):
        from board_shell.reuse_sheet import practice,compare
        a,b=practice()
        with self.assertRaises(ValidationError):
            compare(a,replace(b,shell="另一个壳"),aligned=True)
        for c,match in ((b,False),(replace(b,plate=replace(a.plate,complete=False)),True),
                        (replace(b,plate=None,spots=()),True)):
            rows={r.key:r for r in compare(a,c,aligned=match)}
            self.assertEqual(rows["S1"].action,"待补量")
        rows={r.key:r for r in compare(a,replace(b,dims={}),aligned=True)}
        self.assertEqual(rows["height"].action,"待补量")
        self.assertEqual(rows["sink"].action,"待补量")

    def test_hole_order_and_shape_direction_are_not_a_change(self):
        from board_shell.reuse_sheet import practice, compare
        a,b=practice()
        p=replace(a.plate,holes=a.plate.holes[::-1],outline=a.plate.outline[::-1])
        self.assertTrue(all(r.action=="沿用" for r in compare(a,replace(a,plate=p),aligned=True)))
        p=replace(p,holes=p.holes[1:])
        r={s.key:s for s in compare(a,replace(a,plate=p),aligned=True)}
        self.assertEqual(r["holes"].action,"待补量")

    def test_local_precheck_round_trip_and_no_saved_verdict(self):
        from board_shell.reuse_sheet import practice,save_job,load_job,compare
        a,b=practice()
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"支架.json"
            save_job(a,path)
            data=path.read_bytes()
            self.assertNotIn("沿用",data.decode("utf8"))
            c=load_job(path)
            self.assertEqual(c,a)
            self.assertEqual(compare(c,b,aligned=True),compare(a,b,aligned=True))
            with self.assertRaises((FileExistsError,ValidationError)):
                save_job(b,path)
            self.assertEqual(path.read_bytes(),data)
            for raw in (b"{}",data.replace(b"5.7",b"8.8"),data.replace(b"5.7",b"NaN"),
                        data.replace(b'"mm"',b'"inch"'),data.replace(b'"x":',b'"x":0,"x":')):
                self.assertNotEqual(raw,data)
                path.write_bytes(raw)
                with self.assertRaises(ValidationError):
                    load_job(path)

class Report(unittest.TestCase):
    def test_printable_scale_calibration_comparison_csv_unknown_and_markup(self):
        from board_shell.reuse_sheet import practice,load_job
        from board_shell.precheck_report import export_folder
        a,b=practice()
        b=replace(b,plate=replace(b.plate,name="=1+2<script>"))
        with TemporaryDirectory() as d:
            root=export_folder(b,d,original=a,aligned=True,quotes={"height":"2.50"})
            self.assertEqual(load_job(root/"当前预检.json"),b)
            self.assertEqual(load_job(root/"原版预检.json"),a)
            paper=(root/"原尺寸纸样.html").read_text("utf8")
            self.assertIn("50 mm",paper)
            self.assertIn("100%",paper)
            self.assertIn('width="82mm"',paper)
            self.assertIn('viewBox="0 0 82 72"',paper)
            self.assertIn("正面",paper)
            report=(root/"装配预检.html").read_text("utf8")
            self.assertNotIn("<script>",report+paper)
            self.assertIn("JP2.2",report)
            self.assertIn("已报价 1 / 2",report)
            self.assertIn("2.50",report)
            self.assertIn("实物",report)
            self.assertIn("14.3",report)
            csv=(root/"复用清单.csv").read_text("utf-8-sig")
            self.assertIn("'=1+2",csv)
            self.assertIn("2.50",csv)
            again=export_folder(b,d)
            self.assertNotEqual(root,again)
            self.assertFalse((again/"复用清单.csv").exists())

    def test_printed_identifiers_avoid_the_pin_that_caused_the_overlap(self):
        import re
        from board_shell.reuse_sheet import practice
        from board_shell.precheck_report import _paper
        original,cur=practice()
        for y in (34,31.75,31.30):
            c=replace(cur,spots=(cur.spots[0],replace(cur.spots[1],y=y)))
            text=_paper(c).decode("utf8")
            match=re.search(r'<text x="([0-9.]+)" y="([0-9.]+)"[^>]*>S2</text>',text)
            self.assertIsNotNone(match)
            x,baseline=map(float,match.groups())
            self.assertAlmostEqual(x,8+49)
            self.assertGreater(baseline,8+56-y+5.7/2+.25+2)
            self.assertIn(f'cx="49.0" cy="{y}"',text)
            self.assertIn("M1 5H51",text)

    def test_dense_paper_keeps_the_circles_even_if_the_text_will_not_fit(self):
        from board_shell.rear_map import Opening
        from board_shell.reuse_sheet import practice
        from board_shell.precheck_report import _paper
        a,b=practice()
        full=replace(b.plate,marks=(Opening("K1.1",33,28,0,33,28),))
        text=_paper(replace(b,plate=full)).decode("utf8")
        self.assertNotIn(">S2</text>",text)
        self.assertIn("未标",text)
        self.assertIn('cx="49.0" cy="34.0"',text)

    def test_caliper_only_and_oversize_have_no_false_scale_paper(self):
        from board_shell.reuse_sheet import practice
        from board_shell.precheck_report import export_folder
        a,b=practice()
        with TemporaryDirectory() as d:
            for item in (replace(a,plate=None,spots=()),replace(b,plate=replace(b.plate,
                         outline=((0,0),(350,0),(350,70),(0,70))))):
                folder=export_folder(item,d)
                self.assertFalse((folder/"原尺寸纸样.html").exists())
                text=(folder/"装配预检.html").read_text("utf8")
                self.assertIn("总架高",text)
                self.assertIn("未生成",text)


class Refitting(unittest.TestCase):
    def test_known_measurements_explain_the_deficit_and_preserve_thermal_stack(self):
        from board_shell.reuse_sheet import practice, compare, retain_plan
        a,b=practice()
        rows={r.key:r for r in compare(a,b,aligned=True)}
        self.assertIn("上方差 0.200 mm",rows["height"].note)
        self.assertIn("板背差 0.300 mm",rows["head"].note)
        self.assertIn("上方余 0.200 mm",rows["sink"].note)
        plan=retain_plan(a,b)
        self.assertEqual((plan.height,plan.head,plan.changed),(4.6,1.2,2))
        self.assertEqual((plan.top,plan.bottom),(.7,.6))
        self.assertEqual(plan.stack,18.2)
        self.assertIn("总高 18.2",plan.text())

    def test_stored_parts_may_be_preferred_but_never_invent_a_stock_size_or_price(self):
        from board_shell.reuse_sheet import practice, retain_plan
        from board_shell.precheck_report import export_folder
        a,b=practice()
        changed=replace(b,dims=dict(b.dims,inner="25.8",stock="4.6"))
        keep=retain_plan(a,changed)
        self.assertEqual((keep.changed,keep.height,keep.head),(0,5,1.6))
        self.assertEqual(changed.dims["stock"],"4.6")
        with TemporaryDirectory() as d:
            dest=export_folder(changed,d,original=a,aligned=True)
            html=(dest/"装配预检.html").read_text("utf8")
            self.assertIn("优先沿用",html)
            self.assertIn("总高 18.2",html)
            self.assertIn("未填报价",html)
        for no in (dict(inner="23"),dict(stock="4 5 6",washers=""),dict(stack="")):
            self.assertIsNone(retain_plan(a,replace(b,dims=dict(b.dims,**no),installed="")))
        self.assertIsNone(retain_plan(a,replace(changed,shell="另一只")))
        self.assertIsNone(retain_plan(a,replace(changed,dims={},installed="")))


class CoolingHandoff(unittest.TestCase):
    def test_air_budget_separate_from_a_single_measured_surface(self):
        from board_shell.prescreen import cooling
        self.assertIsNone(cooling({}))
        x=cooling(dict(watts="8",rise="12"))
        self.assertEqual(x.air["status"],"unknown")
        self.assertAlmostEqual(x.air["required_m3h"],8*3600/(1.2*1007*12))
        self.assertIsNone(x.surface_rise)
        self.assertEqual(cooling(dict(watts="8",rise="12",flow="0")).air["status"],"short")
        self.assertEqual(cooling(dict(watts="8",rise="12",flow="2.4")).air["status"],"estimate")
        y=cooling(dict(ambient="-2.12",surface="14.809",point="机盖中央 8 W"))
        self.assertEqual(y.surface_rise,16.929)
        self.assertIsNone(y.air)
        for inputs in (dict(flow="3"),dict(watts="8"),dict(ambient="25"),dict(surface="37"),
                       dict(point="机盖"),dict(ambient="22",surface="24"),dict(watts="8",rise="0"),
                       dict(watts="8",rise="10",flow="-1"),dict(watts="NaN",rise="4"),
                       dict(point="面板",ambient="-400",surface="21")):
            with self.subTest(inputs=inputs),self.assertRaises(ValidationError):
                cooling(inputs)

    def test_temperatures_require_a_matching_location_and_working_condition(self):
        from board_shell.prescreen import cooling, surface_change
        a=cooling(dict(point="盒盖 8W 正常负载",ambient="25",surface="43.5"))
        b=cooling(dict(point="盒盖 8W 正常负载",ambient="26",surface="43.4"))
        c=cooling(dict(point="芯片",ambient="25",surface="33.4"))
        self.assertAlmostEqual(surface_change(a,b),-1.1)
        self.assertIsNone(surface_change(a,c))
        self.assertIsNone(surface_change(None,a))

    def test_only_temperature_can_be_saved_and_an_estimate_is_never_called_a_measurement(self):
        from board_shell.reuse_sheet import Job,load_job
        from board_shell.precheck_report import export_folder
        a=Job("记录",None,(),.25,.2,{},thermal=dict(ambient="25",surface="43.5",point="<盖> 8W"))
        b=replace(a,thermal=dict(ambient="26",surface="43.4",point="<盖> 8W",watts="8",rise="12",flow="2.4"))
        with TemporaryDirectory() as d:
            root=export_folder(b,d,original=a)
            self.assertEqual(load_job(root/"当前预检.json"),b)
            report=(root/"装配预检.html").read_text("utf8")
            self.assertIn("空气温升估算",report)
            self.assertIn("表面温升差",report)
            self.assertIn("−1.1",report.replace("-","−"))
            self.assertNotIn("<盖>",report)
            self.assertNotIn("旧件复用清单",report)
