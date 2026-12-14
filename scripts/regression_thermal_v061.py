"""Cross-check bulk-air operating points by an independent piecewise quadratic solution."""
from __future__ import annotations

import argparse
import csv
import hashlib
from collections import Counter
from itertools import product
import json
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from board_shell.layout_project import open_plan,assess
from board_shell.layout_solve import solve
from board_shell.module_library import read_catalog
from board_shell.thermal import FILTERS,FLAGS,estimate

SAMPLE=ROOT/"samples/layout"
AREAS=(180,520,900,1540,2100,2383,2640)
LOADS=(("待机等效",3.7,3.755),("计算与写入等效",10.7,16.2),("计算与读取等效",10.7,16.8),("功耗翻倍假设",20.,40.))
LOSSES=((3,4),(6,10),(12,18))
SPEEDS=(100,95,90,85)


def explicit_root(fan, media, area, factor, loss):
    """Analytic positive root on each pair of intersecting line segments. No bisection."""
    filt=[(0.,0.)]+[(area*(j+5)*.00036,p*factor) for j,p in enumerate(FILTERS[media][-1])]
    # p_fan = a - b Q, p_system = c + d Q + k Q².
    k=loss/36.
    for (q0,p0),(q1,p1) in zip(fan,fan[1:]):
        b=(p0-p1)/(q1-q0)
        a=p0+b*q0
        for (u0,r0),(u1,r1) in zip(filt,filt[1:]):
            lo,hi=max(q0,u0),min(q1,u1)
            if hi<lo:
                continue
            d=(r1-r0)/(u1-u0)
            c=r0-d*u0
            if a<=c:
                continue
            q=2*(a-c)/(b+d+math.sqrt((b+d)**2+4*k*(a-c)))
            if lo-1e-10<=q<=hi+1e-10:
                return q,a-b*q
    return None


def run(review,output):
    if not __debug__:
        raise RuntimeError("请勿使用 -O，测试需要保留断言。")
    lib=read_catalog(SAMPLE/"modules.json")
    scene,plan=open_plan(SAMPLE/"thermal.json",lib,review)
    cooling=plan["cooling"]
    found=solve(scene,lib,plan["placements"],plan["rules"],plan["step"],cooling=cooling)
    assert len(found["options"])==3 and len({tuple(i["placements"][0]["uv"]) for i in found["options"]})==3
    assembled=assess(scene,dict(plan,placements=found["options"][2]["placements"]))
    cap=assembled["cooling"]["opening_mm2"]
    assert assembled["passed"] and cap==2640
    with (SAMPLE/"AFB0412VA.csv").open(encoding="utf-8-sig") as f:
        fan=[[float(r["flow_m3h"]),float(r["pressure_pa"])] for r in csv.DictReader(f)]
    part=lib["AFB0412VA"]
    assert len(fan)==24 and fan==part["pq"]
    assert abs(fan[0][1]-4.831*9.80665)<1e-6 and math.isclose(fan[-1][0],.231*60,abs_tol=1e-12) and fan[-1][1]==0
    # Independent endpoints from Delta's datasheet. Intermediate points are not guaranteed.
    end_checks={"rpm_ref":7000,"rpm_at_85pct":5950,"free_min_m3h":.196*60,"p0_min_pa":3.490*9.80665,
                "scaled_free_m3h":fan[-1][0]*.85,"scaled_p0_pa":fan[0][1]*.85**2}
    assert abs(end_checks["free_min_m3h"]-end_checks["scaled_free_m3h"])<.022
    assert abs(end_checks["p0_min_pa"]-end_checks["scaled_p0_pa"])<.02
    for key in ("150","350","500"):
        assert FILTERS[key][3][int(FILTERS[key][2]*10)-5]==30
    output.mkdir(parents=True,exist_ok=False)
    counts=Counter()
    store={}
    worst_q=worst_p=worst_energy=0.
    bad_free=0
    mixed=0
    speed_failures=Counter()
    pressure_boundary=0
    by_speed={pct:Counter() for pct in SPEEDS}
    records=[]
    for media,area,factor,losses,load,rise,pct in product(("150","350","500"),AREAS,(1.,1.5,2.),LOSSES,LOADS,(5.,8.,12.),SPEEDS):
        label,wa,wb=load
        params=dict(cooling["system"],media=media,area_mm2=area,factor=factor,speed_pct=pct,
                    loss_pa=losses[0],loss_pa_b=losses[1],watts_b=wb)
        model=estimate(part,params,wa,rise,True,cap)
        adjusted=[(q*pct/100,p*pct*pct/10000) for q,p in fan]
        a,b=model["cases"]
        mixed+=int(a["status"] in ("estimate","border") and b["status"]=="short")
        for r in (a,b):
            key=r["board"]
            counts[r["status"]]+=1
            by_speed[pct][r["status"]]+=1
            if pct==100 and r["status"] in ("estimate","border") and r["comparison"]["status"]=="short":
                speed_failures[key]+=1
            q=r["flow_m3h"]
            ref=explicit_root(adjusted,media,area,factor,r["loss_pa"])
            assert (q is None)==(ref is None)==(r["status"]=="outside")
            if r["min_speed_pct"] is not None:
                x=r["min_speed_pct"]/100.
                boundary=explicit_root([(u*x,p*x*x) for u,p in fan],media,area,factor,r["loss_pa"])
                assert boundary and abs(boundary[0]-r["required_m3h"])<1e-8
                pressure_boundary+=1
            if q is not None:
                worst_q=max(worst_q,abs(q-ref[0]))
                worst_p=max(worst_p,abs(r["pressure_pa"]-ref[1]))
                worst_energy=max(worst_energy,abs((r["exhaust_c"]-params["ambient_c"])*1.20*1007*q/3600-r["watts"]))
                assert r["pressure_pa"]<=fan[0][1] and math.isclose(r["path_pa"]+r["filter_pa"],ref[1],abs_tol=1e-8)
                assert math.isclose(r["required_m3h"],r["watts"]*3600/(1.20*1007*rise),abs_tol=1e-10)
                assert 0<q<13.86 and 0<r["velocity_ms"]<=2.5+1e-8
                if r["status"]=="short" and r["required_m3h"]<=adjusted[-1][0]:
                    bad_free+=1
                if r["status"] not in ("extrapolated","outside"):
                    assert (r["status"]=="short")==(r["rise_k"]>rise+1e-8)
                # The thermal target and load do not move the hydraulic operating point.
                fingerprint=(media,area,factor,r["loss_pa"],pct)
                assert store.setdefault(fingerprint,q)==q
            records.append([len(records)+1,key,label,r["watts"],rise,media,area,factor,6,r["loss_pa"],
                            r["required_m3h"],q,r["pressure_pa"],r["filter_pa"],r["velocity_ms"],r["rise_k"],
                            r["exhaust_c"],r["margin_k"],r["min_area_mm2"],FLAGS[r["status"]],
                            ref[0] if ref else None,ref[1] if ref else None,pct,r["min_speed_pct"],
                            r["max_watts"] if r["status"]!="extrapolated" else None,"待实测"])
    # Each nominal case is followed by its own 95%, 90%, 85% variants (A then B).
    for base in range(0,len(records),len(SPEEDS)*2):
        for i in (0,1):
            rows=[records[base+i+2*j] for j in range(len(SPEEDS))]
            assert [r[22] for r in rows]==list(SPEEDS)
            assert len(set(r[23] for r in rows))==1
            valid=[r[11] for r in rows if r[11] is not None]
            assert valid==sorted(valid,reverse=True)
    monotonic=0
    for (media,area,factor,loss,pct),q in store.items():
        for changed,v in store.items():
            if changed[0]!=media or changed[4]!=pct:
                continue
            _,a,f,l,_=changed
            if (area==a and factor==f and loss<l) or (area==a and loss==l and factor<f) or (factor==f and loss==l and area>a):
                assert q>=v-1e-9
                monotonic+=1
    assert len(records)==4536*len(SPEEDS) and worst_q<1e-8 and worst_p<1e-8 and worst_energy<1e-8
    assert sum(speed_failures.values()) and pressure_boundary
    assert bad_free and mixed and monotonic and counts["short"] and counts["estimate"] and counts["outside"]
    csv_name="工况矩阵.csv"
    with (output/csv_name).open("w",encoding="utf-8-sig",newline="") as stream:
        out=csv.writer(stream)
        out.writerow("序号 版本 等效负荷 热量W 目标K P15型号 面积mm2 压降倍率 参考流量m3h 其余压降Pa 需求m3h 工作点m3h 静压Pa 滤棉Pa 面速ms 温升K 排风C 余量K 反推mm2 估算 解析解m3h 解析解Pa 转速比pct 反推转速比pct 热负荷上限W 整机验证".split())
        out.writerows(records)
    record=dict(schema="board-shell/thermal-check-1",method="piecewise quadratic vs bisection",
                rows=len(records),paired_settings=len(records)//2,by_status=dict(counts),monotonic_checks=monotonic,
                paired_a_meets_b_short=mixed,free_air_looks_sufficient_but_short=bad_free,
                by_speed=by_speed,meets_at_100_short_at_85=speed_failures,minimum_speed_checks=pressure_boundary,
                datasheet_endpoints=end_checks,
                max_abs_flow_difference_m3h=worst_q,max_abs_pressure_difference_pa=worst_p,
                max_abs_energy_residual_w=worst_energy,fan_points=len(fan),media_points=63,
                opening_mm2=cap,fan_goals=found["options"],evidence=scene["sources"],
                csv_sha256=hashlib.sha256((output/csv_name).read_bytes()).hexdigest(),
                physical_test="pending",limits="公开曲线近似。等效负荷和其余压降是工况输入。数值一致仅验证求解器。")
    (output/"检验结果.json").write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in record.items() if k not in ("fan_goals","evidence")},ensure_ascii=False))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review",type=Path,default=SAMPLE/"dual")
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    run(args.review,args.output)
