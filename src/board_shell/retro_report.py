"""The desktop and the self-contained HTML report use the same measurements."""
from __future__ import annotations

from html import escape

from .curve_fit import STATES
from .retrofit import DECISIONS, METHODS
from .retro_print import BACK_FILES

NAMES = {"contact-gauge.stl":"贴壳导热占位块","sink-gauge.stl":"散热片占位块","frame.stl":"免改壳支架","frame.dxf":"支架孔位参考","frame-profile.dxf":"支架平面轮廓","mockup.stl":"带元件高度试打板","spacer.stl":"单只隔套试件","gauge.stl":"1∶1 板框与孔位试件","cover.stl":"避让后的选中壳体",
         "adapter.stl":"双孔系转接试件","section-before.stl":"原壳局部试件",
         "section-after.stl":"改壳局部试件"}
NAMES.update({name:f"背面占位块 {i:02}" for i,name in enumerate(BACK_FILES,1)})


def mm(n):
    return "—" if n is None else f"{n:.3f}".rstrip("0").rstrip(".")


def dims(values):
    return " × ".join(map(mm,values))


def point(values):
    return "，".join(map(mm,values))


def state(row):
    d=row["margin_mm"]
    return STATES[row["state"]]+(" "+mm(d) if d is not None else "")


def guidance(r):
    chosen=r["trials"][r["chosen"]-1]
    mounts=r["mounts"]
    if r["board"].get("blank"):
        yield from r["board"]["notes"][:2]
    if r.get("frame"):
        from .frame_drawing import schedule
        yield from schedule(r)
        frame=r["frame"]
        if frame.get("back_warning"):
            yield frame["back_warning"]
        if frame.get("back_gauges"):
            yield "另印背面占位块。按元件面朝上俯视，从板框外接矩形左下角量到占位块左下角。标记位置后贴在板底，翻面时注意方向。"
            for q in frame["back_gauges"]:
                yield (f'{q["ref"]} · {q["file"]} · {dims(q["size_mm"])} mm，'
                       f'俯视偏移（{point(q["board_offset_mm"])}）mm。')
    if not r["silhouette"]:
        yield "网格细节较多，灰线只显示外接范围，判断仍按全量三角面。"
    yield (f'{METHODS[r["method"]]}，比较 {len(r["trials"])} 个位置。'
           f'选定逆时针 {chosen["rotation"]}°，再平移 X、Y（{point(chosen["shift"])}）mm。')
    yield (f'原壳识别 {mounts["posts"]} 个候选柱。板孔对中 {mounts["matched"]}/{mounts["holes"]}，'
           f'孔心容差 {mm(mounts["tolerance_mm"])} mm。')
    if r["method"]=="register" and not mounts["aligned"] and not r.get("frame"):
        yield "找不到整组对孔，已比较输入位置与居中旋转位置。需单独设计转接和固定方式。"
    if r["options"].get("drop"):
        lower=chosen["drop_mm"]
        room=max(item["drop_mm"] for item in r["trials"])
        yield (f'允许下移 {mm(r["options"]["drop"])} mm，按板下最低包络与壳口余量限至 {mm(room)} mm。'
               f'选定下移 {mm(lower)} mm，板底 Z 为 {mm(r["board"]["items"][0]["box"][2])} mm。'
               '更改标高后须实测底盖、焊脚、接口和镜头。这里只比较列出的板位。')
    if len(r["trials"])>1:
        for trial in r["trials"]:
            desc=(f'改 {trial["changes"]} 处，减料约 {trial["removed_mm3"]:.1f} mm³'
                  if trial["verified_clear"] else "仍有未解问题")
            change=f'下移 {mm(trial["drop_mm"])} mm，' if "drop_mm" in trial else ""
            if "cooling" in trial:
                item=trial["cooling"]
                cap=item.get("height_mm")
                desc+="，散热片"+("容得下" if item["status"]=="fits" else "未满足")
                if cap is not None:
                    desc+=f"（可用 {cap:g} mm）"
            for key,name in (("contact","贴壳"),("frame","支架")):
                if key in trial:
                    line=trial[key].get("reason")
                    desc+=f"，{name}"+("受阻，"+line.rstrip("。") if line else "有试装方案")
            yield f'试位 {trial["rotation"]}°，XY 平移（{point(trial["shift"])}）mm，{change}{desc}。'
    if chosen["rotation"]:
        yield "自动选位改变了接口朝向，必须复核镜头、开窗与线缆，不能沿用原接口判断。"
    seats=r["seats"]
    if seats:
        yield "柱底至板面净距为 "+"、".join(f'孔 {s["hole"]} 处 {mm(s["gap_mm"])} mm' for s in seats["locations"])+"。"
        if "height_mm" in seats:
            yield (f'隔套按单只输出，试配 {seats["count"]} 只。高度 {mm(seats["height_mm"])} mm，'
                   f'外径 {mm(seats["outer_mm"])} mm，内径 {mm(seats["bore_mm"])} mm。请核对层高、螺钉与压紧余量。')
        else:
            yield seats["reason"]
    if r["board"]["missing"]:
        yield "缺少有效尺寸或封装不符，未计入的位号有 "+"、".join(r["board"]["missing"])+"。"
    for a,b in r["conflicts"]:
        yield f"{a} 与 {b} 的包络相交，请核对实际形状或在 PCB 设计中调整。"
    for row in r["after"]["rows"]:
        if row["state"]=="clear":
            continue
        msg=state(row)
        if row["outside_bounds"]:
            msg+="，超出壳体范围"
        yield row["ref"]+" "+msg+("。参考位置（"+point(row["witness_mm"])+"）mm。" if row["witness_mm"] else "。")
    for item in r["holds"]:
        yield item["reason"]
    if "count" in r["mockup"]:
        yield (f'带元件试打板含 {r["mockup"]["count"]} 个顶面占位块，总高 {mm(r["mockup"]["height_mm"])} mm。'
               '从板面填实至各自最高点。仅试上盖，不含底面焊脚和背面器件。')
    for group in ("adapter","gauge","coupon","mockup"):
        if r[group].get("reason"):
            yield r[group]["reason"]
    if r["adapter"].get("supports"):
        yield "已生成双孔系转接板。原点（"+point(r["adapter"]["origin_mm"])+"）mm，先验证支承面、螺钉和板下空间。"


def edits(r):
    for s in r["changes"]:
        name="内筋" if s["kind"]=="rib" else "柱底"
        note=f'{name}（{point(s["center_mm"])}）  Z {mm(s["original_z_mm"])} → {mm(s["new_z_mm"])} mm'
        if "neck_mm" in s:
            note+=f'，缩颈外径 {mm(2*s["neck_mm"])} mm'
        yield note+'。避让 '+'、'.join(s["refs"])


def cooling(r):
    if r.get("contact"):
        from .contact_report import instructions
        yield from instructions(r)
        return
    a=r["air"]
    if a["status"]=="missing":
        yield "未填整机发热功率。暂不判断风量。"
    else:
        yield f'{mm(a["power_w"])} W，空气温升限值 {mm(a["rise_k"])} K，所需有效风量约 {mm(a["required_m3h"])} m³/h。'
        if a["status"]=="unknown":
            yield "缺少有效风量，请测量装好壳体后的实际通风量。"
        else:
            state="风量不足" if a["status"]=="short" else "按输入估算风量足够"
            yield f'输入有效风量 {mm(a["measured_m3h"])} m³/h，{state}。'
    t=r["sink"]
    if "requested_mm" in t:
        from .cooling_section import cooling_lines
        yield from cooling_lines(r)
    elif t.get("height_mm") is not None:
        yield f'{t["ref"]} 同投影 {dims(t["span_mm"])} mm，散热片试装高度上限 {mm(t["height_mm"])} mm。'
    elif t:
        yield t["reason"]
    elif r["options"]["hot"]:
        yield "请先解决板壳干涉后再测散热片。"
    a=r["accessory"]
    if a and not a["options"]:
        yield a.get("reason","当前网格未找到附加模块空位，请调整尺寸或手动试位。")
    for i,q in enumerate(a.get("options",[]),1):
        yield (f'空位 {i}，左下角（{point(q["box"][:3])}）mm，尺寸 {dims([b-a for a,b in zip(q["box"],q["box"][3:])])} mm，'
               f'旋转 {q["rotation"]}°。')


def _plan(result):
    r=result.report
    b=result.board
    bounds=r["before"]["bounds_mm"]
    lo,hi=bounds["min"],bounds["max"]
    x,y,_,X,Y,_=b.pcb["box"]
    x,y,X,Y=min(x,lo[0]),min(y,lo[1]),max(X,hi[0]),max(Y,hi[1])
    k=min(560/(X-x),380/(Y-y))
    def u(p):
        return round(300+k*(p-(x+X)/2),2)
    def v(p):
        return round(205-k*(p-(y+Y)/2),2)
    outline=" ".join(f"{u(a)},{v(c)}" for a,c in b.rim)
    line=" ".join(f"M{u(a)},{v(c)}L{u(d)},{v(e)}" for a,c,d,e in r["silhouette"])
    if not line:
        line=f"M{u(lo[0])},{v(lo[1])} H{u(hi[0])} V{v(hi[1])} H{u(lo[0])} Z"
    out=['<svg role="img" aria-label="由上向下查看板框、孔、柱和原壳问题" viewBox="0 0 600 410">',
         f'<path d="{line}" stroke="#a4b7c8" stroke-width="1.2" fill="none"/>',
         f'<polygon points="{outline}" stroke="#1d6094" stroke-width="2" fill="#d4e8f8"/>']
    for f in r["features"]:
        a,c,d,e=f["bounds"]
        stroke="#85521a"
        if f["kind"]=="boss":
            cx,cy=f["center_mm"]
            out.append(f'<circle cx="{u(cx)}" cy="{v(cy)}" r="{(d-a)*k/2}" fill="#ffe5b8" stroke="{stroke}"/>')
        else:
            out.append(f'<rect x="{u(a)}" y="{v(e)}" width="{(d-a)*k}" height="{(e-c)*k}" fill="#efbd65" stroke="{stroke}"/>')
    for a,c,d in b.holes:
        out.append(f'<circle cx="{u(a)}" cy="{v(c)}" r="{d*k/2}" fill="white" stroke="#17416a"/>')
    for row in r["before"]["rows"][1:]:
        a,c,_,d,e,_=row["box"]
        color="#ab3929" if row["state"]!="clear" else "#28638b"
        ref=escape(row["ref"])
        out.append(f'<rect x="{u(a)}" y="{v(e)}" width="{(d-a)*k}" height="{(e-c)*k}" fill="{color}" opacity=".92"><title>{ref}</title></rect>')
        if (d-a)*k>len(ref)*8+5 and (e-c)*k>15:
            out.append(f'<text x="{u((a+d)/2)}" y="{v((c+e)/2)+5}" font-size="13" text-anchor="middle" fill="white">{ref}</text>')
    for item in r["accessory"].get("options",[])[:1]:
        a,c,_,d,e,_=item["box"]
        out.append(f'<rect x="{u(a)}" y="{v(e)}" width="{(d-a)*k}" height="{(e-c)*k}" fill="none" stroke="#116556" stroke-width="2" stroke-dasharray="5 3"/>')
    return "".join(out)+"</svg>"


STYLE="""*{box-sizing:border-box}body{margin:0;background:#edf2f6;color:#152c45;font:16px/1.65 "Microsoft YaHei UI",sans-serif}
main{max-width:1090px;margin:18px auto;background:white;padding:32px 36px;border:1px solid #cfdae6}
h1,h2,p{margin:0}h1{font-size:26px;line-height:1.4}h2{font-size:19px;margin:22px 0 6px}p{color:#45607a}
header{padding-bottom:18px;border-bottom:2px solid #1d5d9d}
ul{padding-left:1.25em;margin:6px 0}li{margin:5px 0}summary,a{color:#175695}a{display:inline-block;padding:6px 0;margin-right:18px}
figure{margin:0 0 12px}svg{display:block;width:100%;background:#f4f8fb}figcaption,small{font-size:14px;color:#405770}
.grid{display:grid;grid-template-columns:1.05fr 1fr;align-items:start;gap:26px;margin-top:18px}
.grid h2:first-child{margin:0}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
td,th{text-align:left;border-bottom:1px solid #dbe3ec;padding:7px 10px}th{background:#edf3f8}
.warn{color:#9c3120;font-weight:600}footer{border-top:1px solid #c4d1de;margin-top:24px;padding-top:12px}
body{overflow-wrap:anywhere}a:focus-visible{outline:2px solid #105bab}a:hover{color:#0b385b}
@media(max-width:780px){main{padding:18px;margin:0}.grid{display:block}body{font-size:15px}td,th{padding:4px;font-size:13px}h1{font-size:22px}}
@media print{body{font-size:10pt;background:white}main{margin:0;border:none;padding:0}.grid{display:grid;gap:12px}
figure,h1,h2,thead,tr,li{break-inside:avoid}h2{break-after:avoid}svg{max-height:76mm}td,th{padding:4px}a{color:#152c45}}
"""


def pending_checks(r):
    if r["board"].get("blank"):
        return ("仅裸板",)
    checks=[]
    if r["air"]["status"]=="unknown" and not r.get("readiness"):
        checks.append("风量待核")
    if (r["options"].get("hot") and not r.get("readiness") and not r.get("contact")
            and r["decision"] in ("retain","relieve","frame")
            and r["sink"].get("height_mm") is None):
        checks.append("热源待核")
    if r["accessory"] and not r["accessory"].get("options"):
        checks.append("模块未找到空位")
    return tuple(checks)


def pending_title(r,label):
    """State the scope before the mechanical sub-decision on every output."""
    if r["board"].get("blank")=="model":
        if r["decision"] in ("retain","relieve"):
            return "仅裸板 · 器件与整机待核"
    more=[s for s in pending_checks(r) if s not in label]
    return " · ".join([*more,label])


def html(result,*,legacy=False):
    r=result.report
    b=result.board
    def bullets(series):
        return "<ul>"+"".join("<li>"+escape(s)+"</li>" for s in series)+"</ul>"
    def cell(i):
        cls=' class="warn"' if i["state"]!="clear" else ""
        return f'<td{cls}>{escape(state(i))}</td>'
    rows="".join(f'<tr><td>{escape(a["ref"])}</td>{cell(a)}{cell(c)}<td>{point(a["witness_mm"]) if a["witness_mm"] else "—"}</td></tr>'
                 for a,c in zip(r["before"]["rows"],r["after"]["rows"]))
    files="".join(f'<a download href="{k}">{NAMES[k]} · {k}</a>' for k in sorted(result.files))
    from .frame_drawing import illustration
    if r.get("frame",{}).get("supports"):
        files += "".join(f'<a download href="{k}">{NAMES[k]} · {k}</a>' for k in ("frame.dxf","frame-profile.dxf"))
    files+='<a download href="board.json">板位快照</a>'
    if b.missing and not any(q[:1] in "=+-@" for q in [*b.missing,*[p["ref"] for p in b.items]]):
        files+='<a download href="dimensions.csv">待补元件尺寸表</a>'
    changes="<h2>建议改动</h2>"+bullets(edits(r)) if r["changes"] else ""
    label=escape(b.label)
    heat_notice="　·　风量不足" if r["air"]["status"]=="short" else ""
    title=DECISIONS[r["decision"]]+heat_notice
    if r["board"].get("blank") and not title.startswith("仅裸板"):
        title="仅裸板 · "+title
    from .thermal_record import measurement_log
    priority=""
    scope="温升使用单路空气能量平衡估算，不含局部热点或壳体导热。空位按 9 × 9 网格与两种朝向试算，未改动原元件和走线。"
    heat_block="<h2>散热与可用位置</h2>"+bullets(cooling(r))
    if r["board"].get("blank")=="native":
        scope="仅复核板框与所选候选孔。器件、温升和结构装配尚未校核。"
        heat_block=""
    if r.get("readiness"):
        from .cooling_section import illustration as profile, heading, summary
        title=heading(r)
        priority=(f'<h2>{escape(DECISIONS[r["decision"]])}</h2><p>{escape(summary(r))}</p>'
                  '<div class="grid">'+profile(r)+'<div>'+heat_block+'</div></div>')
        heat_block=""
    if r.get("contact"):
        from .contact_report import illustration as contact_view, heading, summary
        title=heading(r)
        scope="仅按壳面、器件与垫片尺寸复核贴合条件。表面温度需实测，未计算传热、受力与局部热点。"
        priority=(f'<h2>{escape(DECISIONS[r["decision"]])}</h2><p>{escape(summary(r))}</p>'
                  '<div class="grid">'+contact_view(r)+'<div><h2>贴壳导热</h2>'+bullets(cooling(r))+'</div></div>')
        heat_block=""
    if not legacy:
        title=pending_title(r,title)
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{label} · 换板复查</title><style>{STYLE}</style><main>
<header><h1>{label}　{title}</h1>
<p>{escape(r['before']['source'])} · 第 {r['before']['part']} 件 · 单面预留 {mm(r['required_mm'])} mm · 仅静态试算，待实物验证</p></header>
{priority}{measurement_log(r)}<div class="grid"><figure>{_plan(result)}
<figcaption>原壳俯视。蓝色为板与器件，红色为原有问题器件，棕色为筋柱，白孔为板孔。虚线表示第一处候选空位。</figcaption></figure>
<div><h2>装配判断</h2>{bullets(guidance(r))}{changes}</div></div>
{illustration(r)}<h2>改前与方案对照</h2><p>尺寸均为 mm。问题点按原壳坐标给出，数值为单面预留，板框按外轮廓实体检查。</p>
<table><thead><tr><th>位号</th><th>原壳</th><th>方案</th><th>原壳参考点 X，Y，Z</th></tr></thead><tbody>{rows}</tbody></table>
{heat_block}
<p>{scope}</p>
<h2>试件与数据</h2><nav>{files}</nav>
<p>gauge.stl 只含板框与安装孔。带元件高度版另含顶面占位块，板底保持平整。壳体保留装配坐标，切片前请按毫米摆放并检查支撑。局部件以切面放平。</p>
<footer>{bullets(b.notes)}<p>请实测孔柱、器件与接口，检查线缆路径、工具、紧固件、密封、强度和通风。仅修改向下伸出的可识别直筋或空心柱。多零件只检查选定的一件。</p>
<small>原壳 SHA-256　{r["before"]["source_sha256"]}</small></footer></main></html>"""
