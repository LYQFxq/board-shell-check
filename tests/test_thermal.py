"""Physical invariants, unit checks, independent examples and full editable-design round trips."""
from copy import deepcopy
import csv
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from board_shell.core import ValidationError
from board_shell.layout import check, manual_scene
from board_shell.layout_cooling import coverage, screen
from board_shell.layout_project import assess, open_plan
from board_shell.layout_export import write_bundle,replay_bundle
from board_shell.layout_solve import solve
from board_shell.module_library import pattern, pressure_curve, read_catalog
from board_shell.thermal import FILTERS,estimate,interp,media_curve,read_fan_csv,comparison
from board_shell.thermal_view import axes,series

S=Path(__file__).resolve().parents[1]/"samples/layout"
LIB=read_catalog(S/"modules.json")
DELTA=LIB["AFB0412VA"]
SPEC=dict(ambient_c=30,media="350",area_mm2=900,factor=1,ref_m3h=6,loss_pa=6,loss_pa_b=10,watts_b=16.8)


def model(**overrides):
    return estimate(DELTA,dict(SPEC,**overrides),10.7,8,True)


class OperatingPoints(unittest.TestCase):
    def test_delta_units_and_csv_both_agree(self):
        pts=read_fan_csv(S/"AFB0412VA.csv",13.86)
        self.assertEqual(pts,DELTA["pq"])
        self.assertEqual(len(pts),24)
        self.assertAlmostEqual(pts[0][1],4.831*9.80665,places=6)
        self.assertAlmostEqual(pts[-1][0],.231*60)
        self.assertIsNone(interp(pts,14))
        self.assertAlmostEqual(interp(pts,1.5),sum(r[1] for r in pts[2:4])*.5)
        self.assertEqual(estimate(LIB["F40"],SPEC,10.7,8,True)["status"],"missing")
        self.assertRaises(ValidationError,read_fan_csv,S/"AFB0412VA.csv",8.2)

    def test_reject_unit_mixups_reversed_and_invalid_data(self):
        good=[[0,25],[4,15],[8,0]]
        for points in ([],good[:2],good[::-1],[[0,25],[0,15],[8,0]],[[0,25],[4,28],[8,0]],
                       [[0,25],[4,-1],[8,0]],[[0,25],[4,0],[8,0]],[[0,25],[4,15],[8,2]],
                       [[0,25],[4,True],[8,0]],[[0,25],[float("inf"),15],[8,0]]):
            self.assertRaises(ValidationError,pressure_curve,points,8)
        for changes in (dict(free_air_m3h=12),dict(pq_source=""),dict(kind="connector")):
            self.assertRaises(ValidationError,pattern,dict(DELTA,**changes))
        with TemporaryDirectory() as d:
            path=Path(d)/"test.csv"
            for data in (b"flow_cfm,pressure_pa\n0,25\n4,15\n8,0\n",
                         b"flow_m3h,pressure_pa\n0,25\n4,=5*3\n8,0\n",b"\xff",b"0"*65537):
                path.write_bytes(data)
                self.assertRaises(ValidationError,read_fan_csv,path,8)

    def test_invalid_system_does_not_silently_reuse_defaults(self):
        for changes in [dict(media="bad"),dict(media=[]),dict(area_mm2=0),dict(loss_pa_b=-1),dict(ref_m3h=0),
                        dict(watts_b=False),dict(factor=.99),dict(ambient_c=math.nan),dict(media="none",factor=2),
                        dict(watt=12)]:
            with self.subTest(**changes):
                self.assertRaises(ValidationError,model,**changes)

    def test_published_filter_ratings_and_limit_flags(self):
        for key,rating in [("150",2),("350",1.5),("500",1)]:
            curve=media_curve(dict(media=key,factor=1))
            self.assertEqual(len(curve),22)
            self.assertEqual(interp(curve,rating),30)
            self.assertEqual(interp(curve,0),0)
            self.assertIsNone(interp(curve,2.51))
        low=model(area_mm2=14000)
        self.assertEqual(low["status"],"extrapolated")
        high=model(area_mm2=30,media="150")
        self.assertEqual(high["status"],"outside")
        self.assertTrue(all(r["flow_m3h"] is None for r in high["cases"]))

    def test_analytic_intersection_and_sanyo_100w_example(self):
        # P = 100 - 10 Q ; R = 2 Q² gives exactly Q = 5, dP = 50.
        info=dict(media="none",factor=1,ambient_c=50,ref_m3h=5,loss_pa=50,area_mm2=1000)
        data=estimate(dict(pq=[[0,100],[5,50],[10,0]],pq_source="linear"),info,100,15,False)
        r,=data["cases"]
        self.assertEqual(r["board"],"单机")
        self.assertAlmostEqual(r["flow_m3h"],5)
        self.assertAlmostEqual(r["pressure_pa"],50)
        self.assertAlmostEqual(r["required_m3h"]/60,.33,places=2)
        self.assertEqual(r["sizing"],"change_path")
        free=estimate(DELTA,dict(info,loss_pa=0),10,15,False)["cases"][0]
        self.assertAlmostEqual(free["flow_m3h"],13.86)
        self.assertEqual(free["filter_pa"],0)

    def test_different_pressure_and_thermal_requirements_are_not_combined(self):
        data=model()
        a,b=data["cases"]
        self.assertEqual([a["status"],b["status"]],["estimate","short"])
        self.assertAlmostEqual(a["rise_k"],6.96,places=2)
        self.assertAlmostEqual(b["rise_k"],11.33,places=2)
        self.assertEqual([math.ceil(r["min_area_mm2"]) for r in (a,b)],[726,2383])
        for r in (a,b):
            self.assertAlmostEqual(r["path_pa"]+r["filter_pa"],interp(DELTA["pq"],r["flow_m3h"]))
            self.assertAlmostEqual((r["exhaust_c"]-30)*r["flow_m3h"]*1.2*1007/3600,r["watts"])
        changed=model(watts_b=33.6)
        self.assertEqual(changed["cases"][0],a)
        self.assertEqual(changed["cases"][1]["flow_m3h"],b["flow_m3h"])
        self.assertAlmostEqual(changed["cases"][1]["rise_k"],2*b["rise_k"])

    def test_inverse_boundary_and_media_sensitivity(self):
        self.assertEqual(model(area_mm2=2382)["cases"][1]["status"],"short")
        self.assertEqual(model(area_mm2=2383)["cases"][1]["status"],"border")
        r=model(area_mm2=2383,factor=1.5)["cases"][1]
        self.assertEqual(r["status"],"short")
        self.assertEqual(r["sizing"],"below_curve")
        self.assertAlmostEqual(r["rise_k"],8.75,places=2)
        improved=model(area_mm2=2383,media="150")["cases"][1]
        self.assertLess(improved["rise_k"],8)
        self.assertEqual(model(watts_b=70)["cases"][1]["sizing"],"change_path")

    def test_plot_is_clipped_including_steep_and_equal_resistance_cases(self):
        for data in (model(),model(loss_pa=100000,ref_m3h=.01),model(loss_pa_b=6),model(area_mm2=30,media="150")):
            xs,ys=axes(data)
            for color,points,mark in series(data,ys[-1]):
                self.assertTrue(len(points)>=2)
                for x,y in points:
                    self.assertTrue(0<=x<=xs[-1] and 0<=y<=ys[-1])

    def test_design_limit_and_media_comparison_use_the_same_inlet(self):
        data=model(area_mm2=2383)
        variants=comparison(data,8)
        self.assertLess(variants["150"]["B"],variants["350"]["B"])
        self.assertLess(variants["350"]["B"],variants["500"]["B"])
        self.assertEqual(variants["350"]["A"],data["cases"][0]["rise_k"])
        self.assertLess(model()["cases"][1]["max_ref_loss_pa"],0.)
        loss=data["cases"][1]["max_ref_loss_pa"]
        self.assertAlmostEqual(model(area_mm2=2383,loss_pa_b=loss)["cases"][1]["rise_k"],8.)
        self.assertEqual(comparison(model(media="none"),8),{})
        self.assertEqual(comparison(model(area_mm2=30),8)["150"]["A"],None)


class LinkedThermal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scene,cls.plan=open_plan(S/"thermal.json",LIB,S/"dual")
        p=cls.plan
        cls.choices=solve(cls.scene,LIB,p["placements"],p["rules"],p["step"],cooling=p["cooling"])["options"]

    def test_projection_is_union_not_sum_and_accounts_for_small_slits(self):
        self.assertAlmostEqual(coverage([0,0,10,10],[[0,0,10,3],[0,1,10,3]]),40.)
        self.assertAlmostEqual(coverage([0,0,10,10],[[0,0,10,.001]]),.01)
        self.assertAlmostEqual(coverage([0,0,10],[[2.5,0,5,10]]*2),50.)
        self.assertAlmostEqual(coverage([0,0,10],[[0,0,5]]),25,delta=.02)
        self.assertEqual(coverage([0,0,10],[[0,0,30]]),100.)

    def test_automatic_alternatives_check_full_assembly_in_any_order(self):
        self.assertEqual([opt["goal"] for opt in self.choices],["机械优先","少遮挡","风扇余量"])
        self.assertAlmostEqual(self.choices[1]["projection_pct"],0)
        self.assertAlmostEqual(self.choices[2]["fan_reserve"],.25)
        for opt in self.choices:
            for rows in [opt["placements"],opt["placements"][::-1]]:
                r=assess(self.scene,dict(self.plan,placements=rows))
                self.assertTrue(r["passed"])
                pair=next(i for i in r["closest"] if i["part"]=="FAN1")
                self.assertAlmostEqual(pair["reserve"],opt["fan_reserve"])
                self.assertAlmostEqual(max(r["cooling"]["projection_pct"].values()),opt["projection_pct"])
                self.assertEqual(r["cooling"]["opening_mm2"],2640)
                for intake in r["cooling"]["intakes"]:
                    self.assertTrue(intake["obstructions"])
                    self.assertEqual(set(intake["projection_pct"]),{"A","B"})
                if opt["goal"]=="风扇余量":
                    self.assertEqual(pair["against"],"REAR")
                for m in rows:
                    if m["id"] in {"LENS","REAR","SIDE"}:
                        self.assertTrue(m["locked"])

    def test_removing_a_window_blocks_out_of_date_media_area(self):
        p=deepcopy(self.plan)
        p["placements"]=self.choices[2]["placements"][:-1]
        p["cooling"]["system"]["area_mm2"]=2383
        r=assess(self.scene,p)["cooling"]
        self.assertEqual(r["opening_mm2"],1540)
        self.assertEqual(r["thermal"]["status"],"opening")
        self.assertFalse(r["thermal"]["cases"])
        p["cooling"]["system"]["area_mm2"]=1540
        self.assertEqual(assess(self.scene,p)["cooling"]["thermal"]["status"],"short")
        self.assertRaises(ValidationError,pattern,dict(LIB["INTAKE50"],cuts=[]))

    def test_six_faces_both_inward_directions_do_not_double_count_boards(self):
        from board_shell.layout import AXES
        for face,(i,j,k,sign) in AXES.items():
            scene=manual_scene([80,80,80])
            scene["kind"]="dual"
            box=[30.,30.,30.,50.,50.,50.]
            box[k],box[k+3]=(12.,15.) if sign>0 else (65.,68.)
            scene["fixed"]=[dict(ref=str(n),board="A",disk=None,box=box,gap=0) for n in range(2)]
            r=check(scene,LIB,[dict(id="F",part="AFB0412VA",face=face,uv=[40,40])])
            sweep=screen(scene,LIB,r,dict(fan="F",watts=12,rise=10,depth=10))
            self.assertAlmostEqual(sweep["projection_pct"]["A"],40000/(math.pi*17.5**2),delta=.01)
            self.assertEqual(sweep["projection_pct"]["B"],0)
            self.assertAlmostEqual(sweep["obstructions"][0]["distance_mm"],1.5)

    def test_csv_report_trial_and_drawings_rebuild_and_detect_tamper(self):
        p=dict(self.plan,placements=self.choices[2]["placements"])
        with TemporaryDirectory() as d:
            folder=Path(d)/"完整热工况"
            w=write_bundle(self.scene,p,folder,"FAN1",["panel","frame"])
            self.assertTrue(w["passed"])
            self.assertTrue((folder/"right.dxf").is_file() and (folder/"back.dxf").is_file())
            text=w["html"].read_text("utf8")
            self.assertIn("风量不足",text)
            self.assertIn("风扇静压和系统阻力交点",text)
            self.assertIn("2640 mm²",text)
            self.assertTrue(replay_bundle(folder,S/"dual")["passed"])
            path=folder/"散热工况.csv"
            with path.open(encoding="utf-8-sig") as stream:
                records=list(csv.reader(stream))
                self.assertEqual(len(records),3)
                self.assertEqual(records[2][-2],"风量不足")
            path.write_bytes(b"modified")
            self.assertRaises(ValidationError,replay_bundle,folder,S/"dual")
