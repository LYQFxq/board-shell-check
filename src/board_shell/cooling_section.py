"""Cross-section through a heat source. No inferred roof over vents or camera openings."""
from __future__ import annotations

from html import escape
from .trial_planar import edges


def section(mesh,board,cooler):
    if not cooler.get("box"):
        return {}
    b=cooler["box"]
    center=(b[0]+b[3])*.5
    def vertices():
        yield from (x for x,_ in board.rim)
        for tri in mesh["triangles_mm"]:
            for x,_,_ in tri:
                yield x
    # Move the display cut by microns if its plane passes through mesh vertices.
    close={x for x in vertices() if abs(x-center)<.001}
    x=next((center+i*.000011 for i in range(40) if all(
        abs(center+i*.000011-v)>1e-8 for v in close)),None)
    if x is None:
        return dict(reason="剖切位置与网格顶点重合，请以全体积校核结果为准。")

    def cut(p,q):
        t=(x-p[0])/(q[0]-p[0])
        return tuple(a+t*(c-a) for a,c in zip(p[1:],q[1:]))

    shell=[]
    for tri in mesh["triangles_mm"]:
        if (tri[0][0]>x)==(tri[1][0]>x)==(tri[2][0]>x):
            continue
        line=[cut(p,q) for p,q in edges(tri) if (p[0]>x)!=(q[0]>x)]
        if len(line)==2:
            shell.append([*line[0],*line[1]])
        if len(shell)>9000:
            return dict(reason="显示截面过密，仍已对三维壳体进行试装。")
    parts=[]
    lower,upper=board.pcb["box"][2::3]
    ys=sorted(cut(p,q)[0] for p,q in edges(board.rim) if (p[0]>x)!=(q[0]>x))
    for a,d in zip(ys[::2],ys[1::2]):
        parts.append(["PCB",a,lower,d,upper])
    for row in board.items[1:]:
        i,a,c,j,d,e=row["box"]
        if i<=x<=j:
            parts.append([row["ref"],a,c,d,e])
    if not shell:
        return dict(reason="剖切平面未穿过壳体。")
    return dict(x=x,shell=shell,parts=parts)


def project(r,w,h,pad_x=12,pad_y=24):
    """A single YZ coordinate system shared by the desktop and archived report."""
    s,t=r["thermal_section"],r.get("contact") or r["sink"]
    b=t["box"]
    y,z,Y,Z=b[1],b[2],b[4],b[5]
    segments=s["shell"]
    points=[(a,c) for seg in segments for a,c in (seg[:2],seg[2:])]
    points.extend([(y,z),(Y,Z)])
    for _,a,c,d,e in s["parts"]:
        points.extend([(a,c),(d,e)])
    left,bottom=map(min,zip(*points))
    right,top=map(max,zip(*points))
    k=max(.001,min((w-2*pad_x)/(right-left),(h-2*pad_y)/(top-bottom)))
    def xy(a,z):
        return w/2+k*(a-(right+left)*.5),h/2-k*(z-(top+bottom)*.5)
    rows=[]
    for name,a,c,d,e in s["parts"]:
        col="#186668" if name=="PCB" else "#2269a8" if name==t["ref"] else "#8098ad"
        rows.append((name,col,*xy(a,e),*xy(d,c)))
    col="#147451" if t["status"]=="fits" else "#bd3b22"
    rows.append(("散热片",col,*xy(y,Z),*xy(Y,z)))
    cap=None
    if "contact" not in r and t["height_mm"] is not None:
        cap=(*xy(y-3,z+t["height_mm"]),*xy(Y+3,z+t["height_mm"]))
    return rows,[(*xy(a,c),*xy(d,e)) for a,c,d,e in segments],cap


def cooling_lines(r):
    a=r["air"]
    t=r["sink"]
    w,d,h=t["requested_mm"]
    yield f'{t["ref"]} 上方试装 {w:g} × {d:g} × {h:g} mm，含导热垫、底座和翅片总高。'
    for option in t["orientations"]:
        mode=f'试装方向 {option["rotation"]}°'
        cap=option.get("height_mm")
        if cap is None:
            yield f'{mode}，{option["reason"]}'
        else:
            state="容得下" if option["status"]=="fits" else f'按 0.1 mm 档位需减高 {option["short_mm"]:g} mm'
            yield f'{mode}，高度上限 {cap:g} mm，{state}。限位对象为{option["limit"]}。'
    if not t["orientations"]:
        yield t["reason"]
    if t["status"]=="fits":
        yield f'选择 {t["rotation"]}°，可导出散热片占位块，仅供断电试装。'
    if a.get("measured_m3h") is not None:
        if not a["measured_m3h"]:
            yield "有效风量为 0，无法用单路通风模型计算温升。请改用导热设计或实测确认。"
        else:
            yield (f'按输入风量估计空气温升 {a["estimated_rise_k"]:.2f} K。'
                   f'{"还差" if a["margin_m3h"]<0 else "余量"} {abs(a["margin_m3h"]):.3f} m³/h。')
    yield "未做温升实测。按空气带走全部热量估算，未计算芯片结温、散热片热阻、接触热阻或内部回流。"


def summary(r):
    """Always expose both independent failures and unresolved evidence."""
    t,a=r["sink"],r["air"]
    s=[]
    if t.get("height_mm") is not None:
        s.append(f'{t["ref"]} 旋转 {t["rotation"]}° · 可用 {t["height_mm"]:g} mm')
        if t["status"]=="short":
            s.append(f'需减高 {t["short_mm"]:g} mm')
    elif t.get("reason"):
        s.append(t["reason"])
    if a["status"]=="missing":
        s.append("待填发热量")
    else:
        prefix=f'需要 {a["required_m3h"]:.2f} m³/h'
        if a["status"]=="short":
            prefix+=f'，缺 {-a["margin_m3h"]:.2f} m³/h'
        elif a["status"]=="unknown":
            prefix+="，待测风量"
        elif a.get("estimated_rise_k") is not None:
            prefix+=f'，估算空气温升 {a["estimated_rise_k"]:.2f} K'
        s.append(prefix)
    return "   /   ".join(s)


def heading(r):
    from .retrofit import DECISIONS
    bad=r["readiness"]["blockers"]
    if "shell" in bad:
        return DECISIONS[r["decision"]]+(" · 风量不足" if "flow" in bad else "")
    labels=[]
    if "sink" in bad:
        labels.append("散热片过高" if r["sink"]["status"]=="short" else "散热片待核")
    if "flow" in bad:
        labels.append("风量不足")
    if "unmeasured" in bad:
        labels.append("风量待核")
    return " · ".join(labels) or "空间与风量初算满足 · 待实测"


def illustration(r):
    s=r["thermal_section"]
    if not s.get("shell"):
        return "<p>"+escape(s.get("reason","当前条件下无法显示散热片剖面。"))+"</p>"
    rows,edges,cap=project(r,620,310,14,24)
    lines=['<figure><svg viewBox="0 0 620 310" role="img" aria-label="热源剖面">']
    for name,col,x,y,u,v in rows:
        lines.append(f'<rect x="{x:.3f}" y="{y:.3f}" width="{u-x:.3f}" height="{v-y:.3f}" fill="{col}" opacity=".86"><title>{escape(name)}</title></rect>')
    segments="".join(f'M{a:.2f},{c:.2f}L{b:.2f},{d:.2f}' for a,c,b,d in edges)
    lines.append(f'<path d="{segments}" stroke="#1e364b" stroke-width="1.8" stroke-linecap="round" fill="none"/>')
    if cap:
        a,c,b,d=cap
        lines.append(f'<path d="M{a},{c}L{b},{d}" stroke="#bd6005" stroke-width="2.6" stroke-dasharray="6 3"/>')
    lines.append(f'</svg><figcaption>热源剖面，X = {s["x"]:.3f} mm。深线为壳，虚线为全包络高度上限。截面仅辅助定位。</figcaption></figure>')
    return "".join(lines)
