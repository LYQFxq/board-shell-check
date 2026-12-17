"""Deterministic, bounded orthogonal layout search with hard constraints and explicit limits."""
from collections import Counter
from itertools import product
from math import ceil, dist, sqrt

from .core import ValidationError
from .layout import TURNS, EPS, setup, projection, member, inspect_one, check
from .module_library import val


def _grid(a,b,preferred,step):
    if b<a-EPS:
        return []
    p=max(a,min(b,preferred))
    values={a,b,(a+b)*.5,p}
    for sign,bound in ((-1,a),(1,b)):
        for i in range(1,1+min(100,int(abs(bound-p)/step))):
            values.add(p+sign*step*i)
    return sorted(set(round(x,7) for x in values))


def _candidates(scene,part,row,step,wall,stats):
    face=row["face"]
    l,b,r,t=projection(scene["box"],face)
    w,h=part["size"][:2]
    turns=TURNS if row["rotate"] else (row["turn"],)
    for turn in turns:
        a,c=(h/2,w/2) if turn%180 else (w/2,h/2)
        x,y,X,Y=l+wall+a,b+wall+c,r-wall-a,t-wall-c
        if "region" in row:
            i,j,I,J=row["region"]
            x,y,X,Y=max(x,i),max(y,j),min(X,I),min(Y,J)
        if X<x-EPS or Y<y-EPS:
            continue
        # Keep boundary, centre and current position, even when the grid spacing is large.
        spacing=max(step,sqrt((X-x)*(Y-y)/1800),(X-x)/96,(Y-y)/96)
        if spacing>step+EPS:
            stats["coarsened"]=True
        for u,v in product(_grid(x,X,row["uv"][0],spacing),_grid(y,Y,row["uv"][1],spacing)):
            yield dict(row,uv=[u,v],turn=turn)


def _shortlist(rows,n):
    # Rows: total centre travel, number turned, minimum reserve, tuple of chosen members.
    if len(rows)<=n:
        return rows
    ordered=(sorted(rows,key=lambda a:(a[0],a[1],-a[2])),
             sorted(rows,key=lambda a:(-a[2],a[0],a[1])),
             sorted(rows,key=lambda a:(a[1],a[0]-min(a[2],8)*2,a[0])))
    kept=[]
    seen=set()
    for group in zip(*ordered):
        for item in group:
            if id(item) not in seen:
                seen.add(id(item))
                kept.append(item)
                if len(kept)>=n:
                    return kept
    return kept


def solve_plan(scene,plan,stop=None):
    from .layout_reuse import FixedPanel, output_allowed
    from .layout_project import assess
    from .module_library import catalog
    panel=FixedPanel(scene,plan) if plan.get("reuse",{}).get("required") else None
    result=solve(scene,catalog(plan["parts"]),plan["placements"],plan["rules"],plan["step"],
                 stop,plan["cooling"],panel=panel)
    if panel:
        for option in result["options"]:
            if not output_allowed(assess(scene,dict(plan,placements=option["placements"]))):
                raise ValidationError("旧壳孔窗复核不一致，未采用候选。")
    return result


def _choices(scene,part,row,step,wall,stats,panel):
    if not panel:
        yield from _candidates(scene,part,row,step,wall,stats)
        return
    from itertools import chain
    used=set()
    for option in chain([row],panel.datums(row),_candidates(scene,part,row,step,wall,stats)):
        key=(*option["uv"],option["turn"])
        if key not in used:
            used.add(key)
            yield option


def solve(scene,library,placements,rules=None,step=2,stop=None,cooling=None,*,panel=None):
    """At most three checked alternatives. No automatic part substitution or mutation of inputs."""
    parts,rows,rules=setup(scene,library,placements,rules)
    step=val(step,"排位步长",.1,500)
    stats=dict(tested=0,coarsened=False,step=step,beam=8,limit=85000)
    def done(options,reason=""):
        return dict(options=options,reason=reason,**stats)
    def tick():
        if stats["tested"]%32==0 and stop is not None and stop():
            raise ValidationError("已取消排位。")
        stats["tested"]+=1
        if stats["tested"]>stats["limit"]:
            raise ValidationError("排位达到计算上限，请加大步长、缩小中心范围或锁定部分元件。")
    fixed=[]
    if panel and (reason:=panel.missing(rows)):
        return done([],reason)
    reserve=float("inf")
    for p in rows:
        if p["locked"]:
            m=member(scene,parts[p["part"]],p)
            if panel and not panel.accepts(m):
                return done([],f'{p["id"]} 已锁定，旧壳孔窗不符或待核。请核对安装编号、朝向与尺寸。')
            bad,worst=inspect_one(scene,m,fixed,rules)
            if bad:
                return done([],f'{p["id"]} 已锁定，与 {bad[0]["against"]} 冲突。请先调整锁定位置或规则。')
            fixed.append(m)
            reserve=min(reserve,worst["reserve"])
    todo=[p for p in rows if not p["locked"]]
    if not todo:
        return done([],"所有位置均已锁定。需要自动排位时，请先解锁一个元件。")
    def priority(p):
        w,h,d=parts[p["part"]]["size"]
        return ("region" not in p,-w*h*d,p["id"])
    states=[(0.,0,reserve,tuple(fixed))]
    for p in sorted(todo,key=priority):
        part=parts[p["part"]]
        possible=[]
        causes=Counter()
        for candidate in _choices(scene,part,p,step,rules["wall"],stats,panel):
            tick()
            m=member(scene,part,candidate)
            if panel and not panel.accepts(m):
                causes["旧壳孔窗"]+=1
                continue
            bad,worst=inspect_one(scene,m,fixed,rules,quick=True)
            if bad:
                causes[bad[0]["against"]]+=1
                continue
            possible.append((dist(candidate["uv"],p["uv"]),int(candidate["turn"]!=p["turn"]),worst["reserve"],m))
        grown=[]
        for travel,spin,margin,chosen in states:
            # Static constraints were already checked. Only check newly added pairs here.
            peers=chosen[len(fixed):]
            if not peers:
                grown.extend((travel+d,spin+a,min(margin,worst),chosen+(m,)) for d,a,worst,m in possible)
                continue
            fast=dict(scene,fixed=[],protected=[])
            for delta,a,worst,m in possible:
                tick()
                bad,pair=inspect_one(fast,m,peers,rules,quick=True)
                if bad:
                    causes[bad[0]["against"]]+=1
                    continue
                grown.append((travel+delta,spin+a,min(margin,worst,pair["reserve"]),chosen+(m,)))
        if not grown:
            detail="、".join(k for k,_ in causes.most_common(3)) or "安装面或允许范围太小"
            return done([],f'{p["id"]} 在本次搜索内未找到可用位置。主要限制为 {detail}。可调整范围、步长或安装面。')
        states=_shortlist(grown,stats["beam"])
    options=[]
    for travel,turns,_,chosen in _shortlist(states,3):
        by_id={m["id"]:m for m in chosen}
        selected=[dict(p,uv=list(by_id[p["id"]]["uv"]),turn=by_id[p["id"]]["turn"]) for p in rows]
        audited=check(scene,parts,selected,rules)
        if not audited["passed"]:
            raise ValidationError("排位复核不一致，请重新读取。")
        options.append(dict(placements=selected,travel_mm=travel,turns=turns,reserve=audited["reserve"]))
    if cooling and "system" in cooling and options:
        options=_fan_choices(scene,parts,rows,rules,step,options,cooling,stats,tick,panel)
    return done(options)


def _fan_choices(scene,parts,rows,rules,step,options,cooling,stats,tick,panel=None):
    """Keep the mechanical solution. Compare fan changes with all other placements held fixed."""
    from .layout_cooling import screen
    key=cooling["fan"]
    original=next(p for p in rows if p["id"]==key)
    if original["locked"]:
        return options
    reference=options[0]["placements"]
    peers=[member(scene,parts[p["part"]],p) for p in reference if p["id"]!=key]
    part=parts[original["part"]]
    simple={k:v for k,v in cooling.items() if k!="system"}
    valid=[]
    for c in _choices(scene,part,original,step,rules["wall"],stats,panel):
        tick()
        m=member(scene,part,c)
        if panel and not panel.accepts(m):
            continue
        bad,worst=inspect_one(scene,m,peers,rules,quick=True)
        if not bad:
            valid.append((c,worst["reserve"]))
    # Bound exact union evaluations even when a very large wall has many legal centres.
    stats["vent_sampled"]=len(valid)>128
    if len(valid)>128:
        high=max(valid,key=lambda x:x[1])
        valid=[valid[round(i*(len(valid)-1)/126)] for i in range(127)]+[high]
    first=next(p for p in reference if p["id"]==key)
    _,reserve=inspect_one(scene,member(scene,part,first),peers,rules)
    ranked=[]
    for c,clear in [(first,reserve["reserve"])]+valid:
        tick()
        m=member(scene,part,c)
        air=screen(scene,parts,dict(members=[*peers,m]),simple,inlets=False)
        ranked.append((max(air["projection_pct"].values()),-clear,dist(c["uv"],original["uv"]),c))
    scored=[]
    def keep(item,goal):
        pct,negative,_,c=item
        chosen=[c if p["id"]==key else p for p in reference]
        if any(chosen==o["placements"] for o in scored):
            return
        audit=check(scene,parts,chosen,rules)
        if not audit["passed"]:
            raise ValidationError("风口排位未通过机械复核，请重读方案。")
        scored.append(dict(placements=chosen,goal=goal,projection_pct=pct,fan_reserve=-negative,
                           reserve=audit["reserve"],travel_mm=sum(dist(a["uv"],b["uv"]) for a,b in zip(rows,chosen)),
                           turns=sum(a["turn"]!=b["turn"] for a,b in zip(rows,chosen))))
    keep(ranked[0],"机械优先")
    keep(min(ranked,key=lambda r:r[:3]),"少遮挡")
    keep(min(ranked,key=lambda r:(r[1],r[0],r[2])),"风扇余量")
    for option in options[1:]:
        if len(scored)==3:
            break
        if not any(o["placements"]==option["placements"] for o in scored):
            scored.append(option)
    return scored
