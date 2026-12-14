"""One scale and the same operating points in the Tk view and the standalone report."""
from html import escape
from math import ceil, floor, log10

from .thermal import FLAGS, FILTERS, advice, comparison, loss_advice, speed_advice, upper_limit

COLORS = ("#1563b6", "#117962", "#bd4c1d")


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


def series(data,pmax):
    yield COLORS[0],data["curve"],None
    for color,row in zip(COLORS[1:],data["cases"]):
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
    x=lambda q: 76+834*q/X[-1]
    y=lambda p: 310-261*p/Y[-1]
    parts=['<svg viewBox="0 0 1000 363" role="img" aria-label="风扇静压和系统阻力交点">',
           '<text x="6" y="25">Pa</text><text x="933" y="337">m³/h</text>']
    for i,txt in enumerate(["风扇静压"]+[r["board"]+" 版风阻" if r["board"]!="单机" else "系统风阻" for r in data["cases"]]):
        parts.append(f'<text x="{320+170*i}" y="25" style="fill:{COLORS[i]}">● {txt}</text>')
    for q in X:
        parts.append(f'<path d="M{x(q)} 49V310" stroke="#dce6ee"/><text text-anchor="middle" x="{x(q)}" y="338">{q:g}</text>')
    for p in Y:
        parts.append(f'<path d="M76 {y(p)}H910" stroke="#dce6ee"/><text text-anchor="end" x="65" y="{y(p)+6}">{p:g}</text>')
    for i,(color,path,mark) in enumerate(series(data,Y[-1])):
        pts=" ".join(f"{x(q):.3f},{y(p):.3f}" for q,p in path)
        dash=' stroke-dasharray="7 5"' if i==2 else ''
        parts.append(f'<polyline points="{pts}"{dash} style="fill:none;stroke:{color};stroke-width:3.2"/>')
        if mark:
            q,p=mark
            parts.append(f'<path stroke="{color}" stroke-dasharray="5 5" d="M{x(q)} {y(p)}V310"/>'
                         f'<circle cx="{x(q)}" cy="{y(p)}" r="{4 if i==2 else 7}" style="fill:{color};stroke:white;stroke-width:1.5"><title>{q:.2f} m³/h · {p:.2f} Pa</title></circle>')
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
            +table("版本 热量W 需风量m³/h 工作点m³/h 静压Pa 温升K 排风°C 余量K 判读",
                   [(r["board"],r["watts"],*(value(r[k]) for k in ("required_m3h","flow_m3h","pressure_pa","rise_k","exhaust_c","margin_k")),
                     FLAGS[r["status"]]) for r in rows])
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
