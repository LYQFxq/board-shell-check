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


def solve(scene,library,placements,rules=None,step=2,stop=None):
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
    reserve=float("inf")
    for p in rows:
        if p["locked"]:
            m=member(scene,parts[p["part"]],p)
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
        for candidate in _candidates(scene,part,p,step,rules["wall"],stats):
            tick()
            m=member(scene,part,candidate)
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
    return done(options)
