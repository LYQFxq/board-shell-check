"""One scale and the same operating points in the Tk view and the standalone report."""
from html import escape
from math import ceil, floor, log10

from .thermal import FLAGS, FILTERS, advice, comparison, loss_advice, speed_advice, upper_limit

COLORS = ("#155fba", "#167163", "#705737")


def value(v,digits=2):
    if v is None:
        return "—"
    if 0<abs(v)<10**(-digits):
        return ("−" if v<0 else "+")+f"<{10**(-digits):.{digits}f}"
    return f"{v:.{digits}f}"


def axes(data):
    qmax,pmax=data["curve"][-1][0],data["curve"][0][1]
    def step(x):
        scale=10**floor(log10(x/5))
        return next(n*scale for n in (1,2,2.5,5,10) if n*scale>=x/6)
    qs,ps=step(qmax),step(pmax)
    return ([i*qs for i in range(ceil(qmax/qs)+1)],[i*ps for i in range(ceil(pmax/ps)+1)])


def visible_paths(data):
    """Only merge identical calculated paths, never similar rounded readouts."""
    rows=data["cases"]
    if len(rows)==2 and rows[0]["resistance"]==rows[1]["resistance"]:
        return rows[:1]
    return rows


def curve_labels(data):
    labels=[f'风扇 {data["settings"]["speed_pct"]:g}%']
    paths=visible_paths(data)
    if len(paths)<len(data["cases"]):
        return labels+["A / B 风阻重合"]
    return labels+[row["board"]+" 风阻" if row["board"]!="单机" else "系统风阻" for row in paths]


def demand_position(row):
    """Do not clamp a demand beyond either the fan or the filter data."""
    target=row["required_m3h"]
    return target if target<=row["resistance"][-1][0] else None


def flow_label(row):
    if row["flow_m3h"] is None:
        return "待测"
    delta=row["flow_m3h"]-row["required_m3h"]
    if abs(delta)<1e-10:
        return "持平"
    return ("余 " if delta>0 else "缺 ")+value(abs(delta),3).lstrip("+")


def flow_track(row):
    """Common horizontal scale. Tick = demand, circle = operating point."""
    q=demand_position(row)
    actual=row["flow_m3h"]
    title="需 "+value(row["required_m3h"],3)
    if q is None:
        title+="  超范围"
    return q,actual,title


def series(data,pmax):
    yield COLORS[0],data["curve"],None
    for color,row in zip(COLORS[1:],visible_paths(data)):
        path=[]
        for q,p in row["resistance"]:
            if p>pmax:
                u,v=path[-1]
                path.append((u+(q-u)*(pmax-v)/(p-v),pmax))
                break
            path.append((q,p))
        yield color,path,None if row["flow_m3h"] is None else (row["flow_m3h"],row["pressure_pa"])


def svg(data):
    X,Y=axes(data)
    x=lambda q: 76+734*q/X[-1]
    y=lambda p: 310-261*p/Y[-1]
    height=363+32*len(data["cases"])
    parts=[f'<svg viewBox="0 0 1000 {height}" role="img" aria-label="风扇静压和系统阻力交点，竖线为需求，圆点为装机风量">',
           '<text x="6" y="25">Pa</text><text x="834" y="337">m³/h</text>',
           '<text x="895" y="25" text-anchor="end">竖线为需求　圆点为装机风量</text>']
    for i,txt in enumerate(curve_labels(data)):
        xx=76+i*168
        dash=' stroke-dasharray="7 5"' if i==2 else ''
        parts.append(f'<path d="M{xx} 19h30" stroke="{COLORS[i]}" stroke-width="3"{dash}/>'
                     f'<text x="{xx+39}" y="25">{escape(txt)}</text>')
    for q in X:
        parts.append(f'<path d="M{x(q)} 49V310" stroke="#e4e9ee"/><text text-anchor="middle" x="{x(q)}" y="338">{q:g}</text>')
    for p in Y:
        parts.append(f'<path d="M76 {y(p)}H810" stroke="#e4e9ee"/><text text-anchor="end" x="65" y="{y(p)+6}">{p:g}</text>')
    for i,(color,path,mark) in enumerate(series(data,Y[-1])):
        pts=" ".join(f"{x(q):.3f},{y(p):.3f}" for q,p in path)
        dash=' stroke-dasharray="7 5"' if i==2 else ''
        parts.append(f'<polyline points="{pts}"{dash} style="fill:none;stroke:{color};stroke-width:3.2"/>')
        if mark:
            q,p=mark
            parts.append(f'<path stroke="{color}" stroke-dasharray="5 5" d="M{x(q)} {y(p)}V310"/>'
                         f'<circle cx="{x(q)}" cy="{y(p)}" r="{5 if i==2 else 7}" style="fill:{color};stroke:white;stroke-width:1.5"><title>{q:.2f} m³/h · {p:.2f} Pa</title></circle>')
    for i,row in enumerate(data["cases"]):
        q,actual,label=flow_track(row)
        y0=366+i*32
        color=COLORS[min(i+1,len(visible_paths(data)))]
        parts.append(f'<text x="65" y="{y0+6}" text-anchor="end">{escape(row["board"])}</text>'
                     f'<path d="M76 {y0}H810" stroke="#d6dfe7"/>')
        if actual is not None:
            parts.append(f'<path d="M76 {y0}H{x(actual)}" stroke="{color}" stroke-width="3"/>'
                         f'<circle cx="{x(actual)}" cy="{y0}" r="6" style="fill:{color};stroke:white;stroke-width:1.5"><title>装机 {value(actual,3)} m³/h</title></circle>')
        if q is not None:
            parts.append(f'<path d="M{x(q)} {y0-10}v20" stroke="#172635" stroke-width="2.5"/>')
        parts.append(f'<text x="830" y="{y0+6}" style="font:16px Consolas,monospace">{escape(label)}</text>')
    return "".join(parts)+"</svg>"


def conditions(data):
    spec=data["settings"]
    if spec["media"]=="none":
        return "未加滤棉"
    name,t,v,_=FILTERS[spec["media"]]
    return f'{name}　约 {t} mm　·　标称 {v:g} m/s　·　有效面积 {spec["area_mm2"]:g} mm²　·　压降 ×{spec["factor"]:g}'


def report_section(air,table):
    data=air["thermal"]
    if data["status"]=="opening":
        return f'<p>填写的有效面积 {data["settings"]["area_mm2"]:g} mm² 超过图纸进风窗总面积 {data["opening_mm2"]:g} mm²。请调整图纸或面积后复算。</p>'
    if not data["cases"]:
        return "<p>请为所选风扇导入同工况曲线。自由风量只能用于初筛。</p>"
    spec=data["settings"]
    rows=data["cases"]
    caution=('<p class="notice">'+"、".join(data["slow_boards"])+' 在原曲线转速下达到目标，在 85% 转速假设下超温。请核对低端转速和装机风量。</p>'
             if data["slow_risk"] else "")
    variants=comparison(data,air["rise"])
    comparing=('<h3>同面积、同压降倍率下的空气温升</h3>'+table("滤棉 "+" ".join(t["board"]+"版K" for t in rows),
               [(FILTERS[k][0],*(value(t) for t in case.values())) for k,case in variants.items()])+
               '<small>横杠表示超出滤材图线。更换滤棉也要核对过滤等级、厚度和安装条件。</small>') if variants else ""
    return (('<p class="notice">当前未放置进风框，图纸可用面积未核。</p>' if not air["intakes"] else "")+
            f'<p>{conditions(data)}。进风 {spec["ambient_c"]:g} °C，允许混合空气温升 {air["rise"]:g} K。'
            f'按原曲线转速的 {spec["speed_pct"]:g}% 估算，自由风量 {data["curve"][-1][0]:.2f} m³/h。'
            f'参考流量为 {spec["ref_m3h"]:g} m³/h，其余压降由用户给定，不含滤棉。</p>'
            +caution
            +svg(data)
            +table("版本 热量W 需风量m³/h 工作点m³/h 风量差m³/h 静压Pa 温升K 排风°C 余量K 判读",
                   [(r["board"],r["watts"],value(r["required_m3h"],3),value(r["flow_m3h"],3),flow_label(r),
                     *(value(r[k]) for k in ("pressure_pa","rise_k","exhaust_c","margin_k")),
                     FLAGS[r["status"]]) for r in rows])
            +'<small>风量差按未取整的装机风量减需求风量计算。超范围表示需求超过当前风扇或滤材的图线范围。</small>'
            +table("版本 参考压降Pa 其余压降Pa 滤棉压降Pa 面速m/s 热量上限W 面积建议 目标点约束",
                   [(r["board"],r["loss_pa"],*(value(r[k]) for k in ("path_pa","filter_pa","velocity_ms")),
                     "—" if r["status"]=="extrapolated" else upper_limit(r["max_watts"]),
                     advice(r)+("，超标称面速" if r["over_rated"] else ""),loss_advice(r)) for r in rows])
            +'<h3>转速敏感性　·　相同热负荷与风道</h3>'
            +table("版本 当前转速比 目标约束 对照转速比 对照风量m³/h 对照温升K 对照结果",
                   [(r["board"],f'{spec["speed_pct"]:g}%',speed_advice(r),f'{c["speed_pct"]:g}%',
                     value(c["flow_m3h"]),value(c["rise_k"]),FLAGS[c["status"]])
                    for r in rows for c in [r["comparison"]]])
            +'<small>按同一风扇的相似工况估算，风量随转速比变化，静压随转速比平方变化，再与原系统阻力求交。'
             '转速比与 PWM 占空比不同。85% 仅作情景试算，未保证低速稳定性或厂家下限性能。目标转速比不含裕量。'
             '上限显示向下保留两位小数，最低转速比向上保留一位。原始精度见 CSV。</small>'
            +comparing
            +'<p class="notice">'+escape(data["limitations"])+'</p>'
            +f'<p>数据依据　{escape(data["source"])}</p>'
            +'<small>滤棉为 Viledon P 15 系列图线估读，0.5 至 2.5 m/s。低速段连至原点，超上限不外推。压降倍率仅用于敏感性分析。'
             '热平衡采用 ρ = 1.20 kg/m³、cₚ = 1007 J/(kg·K)。余量小于 0.5 K 另提示临界。有效面积按目标风量反推，不代表已有可用开孔。'
             '详细数据见 layout.json，表格见 <a href="散热工况.csv">散热工况.csv</a>。</small>')
