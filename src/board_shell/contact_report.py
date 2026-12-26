"""Descriptive fit limits shared by the desktop, CLI and printable HTML."""
from __future__ import annotations

from html import escape
from .cooling_section import project


def heading(r):
    name={"blocked":"贴壳条件不满足","profile":"随形块待试装","flat":"平顶块待试装","pad":"仅用垫片待试装"}
    if r["decision"] not in ("retain","relieve","frame"):
        from .retrofit import DECISIONS
        return DECISIONS[r["decision"]]+" · 检查贴壳条件"
    return name[r["contact"]["status"]]+" · 未验证温升"


def summary(r):
    t=r["contact"]
    if t.get("reason"):
        return t["reason"]
    a,b=t["gap_mm"]
    lo,hi=t["compression_pct"]
    return (f'{t["ref"]} 距壳 {a:.2f}–{b:.2f} mm   /   '
            f'{"可用平顶" if t["flat_possible"] else "平顶不适用"}   /   几何压缩估计 {lo:.1f}%–{hi:.1f}%')


def instructions(r):
    t=r["contact"]
    thickness,cmin,cmax,tol=r["options"]["pad"]
    yield (f'按输入垫厚 {thickness:g} mm、压缩 {cmin:g}%–{cmax:g}%、总装配高度公差 ±{tol:g} mm 试算。'
           '压缩范围请按材料资料和允许装配力填写。')
    if t.get("reason"):
        yield t["reason"]
    else:
        lo,hi=t["height_mm"]
        low,high=t["flat_interval_mm"]
        a,b=t["pad_z_mm"]
        yield (f'投影面积 {t["area_mm2"]:.2f} mm²，内表面高差 {t["span_mm"]:.3f} mm，'
               f'最大倾角 {t["slope_deg"]:.1f}°。')
        if not t["flat_possible"]:
            yield (f'平顶块在远端需高 ≥ {low:.3f} mm，在近端需高 ≤ {high:.3f} mm，'
                   f'无法同时满足。随形块厚度从 {lo:.3f} 到 {hi:.3f} mm。')
        elif t["status"]=="pad":
            yield "只用导热垫即可满足当前几何条件，无需额外垫块。"
        else:
            yield f'平顶块可在 {low:.3f}–{high:.3f} mm 内试装，试件厚度 {lo:.3f} mm。'
        space=f"{a:.3f}" if abs(a-b)<.0005 else f"{a:.3f}–{b:.3f}"
        yield (f'沿 Z 预留垫厚 {space} mm。计算使用局部壳面倾角与竖直公差，'
               '未计剪切、翘曲、实际接触压力和材料变形。')
        if t["status"]!="pad":
            xyz="，".join(f"{v:.3f}" for v in t["origin_mm"])
            yield f'试件摆放原点（{xyz}）mm，底面贴热源。按原壳 X、Y 方向摆放，垫片在上。'
    yield "试件仅供断电试装。未验证导热性能、壳体散热、温升、绝缘或应力。请核实受力、固定方式及实物接触。"


def plot(r,w,h,dx=12,dy=24):
    t=r["contact"]
    rows,edges,_=project(r,w,h,dx,dy)
    _,_,x,_,u,v=rows.pop()
    b=t["box"]
    k=(u-x)/(b[4]-b[1])
    def point(y,z):
        return x+(y-b[1])*k,v-(z-b[2])*k
    cut=t["cut"]
    skin=[point(p[0],p[1]) for p in cut]+[point(cut[-1][2],cut[-1][3])]
    face=[point(p[0],p[4]) for p in cut]+[point(cut[-1][2],cut[-1][5])]
    shapes=[]
    if t["status"]!="pad":
        shapes.append(("试装块","#087667",[(x,v),*face,(u,v)]))
    shapes.append(("导热垫","#e88b22",[*skin,*reversed(face)]))
    return rows,edges,shapes


def illustration(r):
    t=r["contact"]
    if t.get("reason"):
        return "<p>"+escape(t["reason"])+"</p>"
    rows,lines,shapes=plot(r,620,310,14,24)
    html=['<figure><svg viewBox="0 0 620 310" role="img" aria-label="壳体导热试装剖面">']
    for name,color,x,y,u,v in rows:
        html.append(f'<rect x="{x:.3f}" y="{y:.3f}" width="{u-x:.3f}" height="{v-y:.3f}" fill="{color}"><title>{escape(name)}</title></rect>')
    for label,color,shape in shapes:
        points=" ".join(f"{a:.3f},{c:.3f}" for a,c in shape)
        html.append(f'<polygon points="{points}" fill="{color}"><title>{label}</title></polygon>')
    data="".join(f'M{a:.2f},{b:.2f}L{u:.2f},{v:.2f}' for a,b,u,v in lines)
    html.append(f'<path d="{data}" stroke="#1e364b" stroke-width="1.5" fill="none"/></svg>'
                '<figcaption>贴壳剖面。深线为原壳，橙色为垫片，绿色为试装块，蓝色为热源。</figcaption></figure>')
    return "".join(html)
