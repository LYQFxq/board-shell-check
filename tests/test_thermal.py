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
from board_shell.thermal import FILTERS,estimate,interp,media_curve,read_fan_csv,comparison,speed_advice,upper_limit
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
                        dict(speed_pct=0),dict(speed_pct=False),dict(speed_pct=101),dict(speed_pct=None),
                        dict(watts_b=False),dict(factor=.99),dict(ambient_c=math.nan),dict(media="none",factor=2),
                        dict(watt=12)]:
            with self.subTest(**changes):
                self.assertRaises(ValidationError,model,**changes)

    def test_delta_sensitivity_checks_the_curve_not_only_the_free_delivery_rating(self):
        original=deepcopy(DELTA)
        values=dict(media="150",factor=1.5,loss_pa_b=6,area_mm2=2400)
        nominal=model(**values)
        self.assertTrue(nominal["slow_risk"])
        self.assertEqual(nominal["slow_boards"],["B"])
        low=model(**values,speed_pct=85)
        self.assertEqual(low["status"],"short")
        self.assertAlmostEqual(low["curve"][-1][0],.196*60,delta=.022)
        self.assertAlmostEqual(low["curve"][0][1],3.490*9.80665,delta=.02)
        for (q0,p0),(q,p) in zip(nominal["curve"],low["curve"]):
            self.assertAlmostEqual(q,.85*q0)
            self.assertAlmostEqual(p,.85**2*p0)
        b=low["cases"][1]
        b0=nominal["cases"][1]
        self.assertAlmostEqual(b["rise_k"],8.9327,places=4)
        self.assertAlmostEqual(b["max_watts"],15.0459,places=4)
        self.assertEqual(b["comparison"]["rise_k"],b0["rise_k"])
        self.assertEqual(b0["comparison"]["flow_m3h"],b["flow_m3h"])
        self.assertNotAlmostEqual(b0["flow_m3h"]*.85,b["flow_m3h"],places=3)
        self.assertEqual(comparison(low,8)["150"]["B"],b["rise_k"])
        self.assertEqual(DELTA,original)

    def test_min_speed_and_capacity_close_the_heat_balance(self):
        values=dict(media="150",factor=1.5,loss_pa_b=6,area_mm2=2400)
        b=model(**values,speed_pct=85)["cases"][1]
        speed=b["min_speed_pct"]
        self.assertAlmostEqual(speed,93.865056,places=5)
        self.assertIn("93.9%",speed_advice(b))
        self.assertEqual(model(**values,speed_pct=93.8)["status"],"short")
        self.assertEqual(model(**values,speed_pct=93.9)["status"],"border")
        self.assertAlmostEqual(model(**values,speed_pct=speed)["cases"][1]["rise_k"],8)
        self.assertAlmostEqual(model(**values,speed_pct=85,watts_b=b["max_watts"])["cases"][1]["rise_k"],8)
        self.assertEqual(model(**values,speed_pct=85,watts_b=14)["status"],"estimate")
        self.assertEqual(model(**values,speed_pct=85,watts_b=17.4)["status"],"short")
        self.assertEqual(upper_limit(b["max_watts"]),"15.04")
        self.assertEqual(model(**values,speed_pct=85,watts_b=15.04)["status"],"border")
        self.assertEqual(model(**values,speed_pct=85,watts_b=15.05)["status"],"short")

    def test_unsupported_or_impossible_speed_is_not_recommended(self):
        for change in [dict(area_mm2=50),dict(area_mm2=25000)]:
            row=model(**change)["cases"][1]
            self.assertEqual(row["speed_limit"],"range")
            self.assertIsNone(row["min_speed_pct"])
        row=model(media="none",watts_b=50)["cases"][1]
        self.assertEqual(row["speed_limit"],"insufficient")
        self.assertIsNone(row["min_speed_pct"])
        free=model(media="none",loss_pa_b=0,speed_pct=85)["cases"][1]
        self.assertAlmostEqual(free["min_speed_pct"],100*free["required_m3h"]/13.86)
        self.assertAlmostEqual(free["flow_m3h"],.85*13.86)

    def test_fan_law_with_quadratic_loss_only_and_no_filter(self):
        nominal=model(media="none")["cases"][1]
        for rate in (1,50,85,93.8,100):
            b=model(media="none",speed_pct=rate)["cases"][1]
            self.assertAlmostEqual(b["flow_m3h"],nominal["flow_m3h"]*rate/100)
            self.assertAlmostEqual(b["pressure_pa"],nominal["pressure_pa"]*(rate/100)**2)
            self.assertAlmostEqual(b["rise_k"],nominal["rise_k"]*100/rate)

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

    def test_shared_resistance_keeps_separate_requirements(self):
        from board_shell.thermal_view import svg, flow_label, series, curve_labels, demand_position
        from xml.etree import ElementTree
        data=model(media="150",area_mm2=2400,factor=1.5,loss_pa_b=6,speed_pct=85)
        a,b=data["cases"]
        self.assertLess(a["required_m3h"],a["flow_m3h"])
        self.assertGreater(b["required_m3h"],b["flow_m3h"])
        self.assertIn("余",flow_label(a))
        self.assertIn("缺",flow_label(b))
        self.assertEqual(demand_position(a),a["required_m3h"])
        self.assertEqual(len(list(series(data,40))),2)
        self.assertIn("A / B 风阻重合",curve_labels(data))
        chart=ElementTree.fromstring(svg(data))
        self.assertEqual(len(chart.findall("polyline")),2)
        self.assertEqual(len(chart.findall("circle")),3)
        self.assertIn("需 3.985",svg(data))
        self.assertEqual(flow_label(b),"缺 0.653")
        self.assertIn("需 6.256",svg(data))
        self.assertNotIn("●",svg(data))
        for data in [model(),model(loss_pa_b=6.000001)]:
            self.assertEqual(len(list(series(data,50))),3)
            self.assertNotIn("重合",svg(data))
            self.assertIn('stroke-dasharray="7 5"',svg(data))

    def test_unreachable_demands_are_not_pinned_to_the_axis_end(self):
        from board_shell.thermal_view import svg, flow_label, demand_position
        for data in (model(watts_b=70),model(area_mm2=30,media="150")):
            row=data["cases"][1]
            self.assertIsNone(demand_position(row))
            self.assertIn("超范围",svg(data))
        self.assertNotIn("余",flow_label(model(area_mm2=30,media="150")["cases"][1]))
        single=estimate(DELTA,dict(media="none",ambient_c=30,area_mm2=900,factor=1,ref_m3h=6,loss_pa=0),10.7,8,False)
        self.assertEqual(svg(single).count("<polyline"),2)
        self.assertIn("系统风阻",svg(single))
        self.assertNotIn("B 风阻",svg(single))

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
                self.assertIn("对照温升_K",records[0])
                self.assertIn("热负荷上限_W",records[0])
                self.assertIn("转速敏感性",text)
            path.write_bytes(b"modified")
            self.assertRaises(ValidationError,replay_bundle,folder,S/"dual")

    def test_lower_speed_is_preserved_by_export_and_does_not_move_a_hole(self):
        p=dict(deepcopy(self.plan),placements=self.choices[2]["placements"])
        p["cooling"]["system"].update(media="150",area_mm2=2400,factor=1.5,loss_pa_b=6)
        with TemporaryDirectory() as d:
            full,low=Path(d)/"标称",Path(d)/"低速"
            write_bundle(self.scene,p,full)
            self.assertIn("85% 转速假设下超温",(full/"机械复核.html").read_text("utf-8"))
            p["cooling"]["system"]["speed_pct"]=85
            write_bundle(self.scene,p,low)
            c=replay_bundle(low,S/"dual")["cooling"]
            self.assertEqual(c["thermal"]["status"],"short")
            self.assertAlmostEqual(c["effective_free_m3h"],11.781)
            self.assertEqual(c["free_air_m3h"],13.86)
            for f in [*full.glob("*.dxf"),full/"孔窗坐标.csv"]:
                self.assertEqual(f.read_bytes(),(low/f.name).read_bytes())
            with (low/"散热工况.csv").open(encoding="utf-8-sig") as h:
                b=list(csv.DictReader(h))[1]
            self.assertEqual(float(b["转速比_pct"]),85)
            self.assertAlmostEqual(float(b["热负荷上限_W"]),15.0459,places=4)
            self.assertEqual(float(b["对照转速比_pct"]),100)
