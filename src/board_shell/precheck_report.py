"""Portable measurement handoff. No remote assets or scripts, millimetre SVG for print."""
from __future__ import annotations

import csv
from datetime import datetime
from html import escape
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from .core import ValidationError
from .prescreen import FIELDS, pair_options, cooling, surface_change, HEAT_FIELDS, size_label
from .rear_map import evaluate
from .reuse_sheet import BILLABLE, compare, job_bytes, tally, retain_plan, centre_moves


def _e(s):
    return escape(str(s))


def _num(x):
    return "待量" if x is None else f"{x:g}"


def _table(labels,rows,*,selected=None):
    head="".join(f"<th>{_e(s)}</th>" for s in labels)
    cells="".join(('<tr class="chosen">' if i == selected else "<tr>")+
                  "".join(f"<td>{_e(s)}</td>" for s in group)+"</tr>" for i,group in enumerate(rows))
    return f'<div class="wrap"><table><thead><tr>{head}</tr></thead><tbody>{cells}</tbody></table></div>'


_STYLE="""
*{box-sizing:border-box}body{margin:0 auto;padding:26px;max-width:1080px;font:15px/1.65 "Microsoft YaHei UI",sans-serif;
color:#182b40;background:white;font-variant-numeric:tabular-nums}h1{font-size:25px;margin:0 0 .4em}
h2{margin:1.5em 0 .35em;font-size:19px;color:#153d64}p{max-width:76em;margin:.4em 0}
a{color:#155fba;text-underline-offset:3px}table{width:100%;border-spacing:0;text-align:left;font-size:14px}
td,th{vertical-align:top;padding:8px 10px;border-bottom:1px solid #c5d0db;overflow-wrap:anywhere}
th{background:#ebf2f9;color:#1e3d5d;white-space:nowrap}tr{break-inside:avoid}.wrap{overflow-x:auto}
.small{font-size:13px;color:#425a73;overflow-wrap:anywhere}
b{color:#155fba}.summary{padding:.8em 0;border-top:1px solid #869aaf;border-bottom:1px solid #869aaf}
@media(max-width:600px){body{padding:14px}td{min-width:6em}}
@media print{body{margin:0;padding:0;font-size:10pt}table{font-size:9pt}td,th{padding:4px 6px}th{white-space:normal}
h2{break-after:avoid}.wrap{overflow:visible}a{color:inherit}}
"""


def _page(title,html,extras=""):
    return (f'<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{_e(title)}</title><style>{_STYLE}{extras}</style>'
            f'<body><h1>{_e(title)}</h1>{html}</body></html>').encode("utf-8")


def costs(rows,quotes):
    total,count,all_rows=tally(rows,quotes)
    if total is None:
        return ("未填报价，暂不计金额。" if all_rows else "没有已确定的换件或改壳项。")
    count_text="按已填行合计" if count==all_rows else "仅含已填行，非总价"
    return f"已报价 {count} / {all_rows} 项　¥{total/100:.2f}　{count_text}"


def summary(rows):
    return "　".join(f"{name} {sum(q.action==name for q in rows)} 项" for name in ("沿用","需换件","需改壳","待补量"))


def reuse_files(rows,quotes):
    title=("核对项","原版","当前","处理","依据和下一步","报价合计 / 元")
    data=[(r.title,r.before,r.after,r.action,r.note,
           str(quotes.get(r.key,"")).strip() if r.action in BILLABLE else "") for r in rows]
    buf=io.StringIO(newline="")
    w=csv.writer(buf)
    for record in [title,*data]:
        w.writerow(["'"+s if s.lstrip().startswith(("=","@","+","-")) else s for s in record])
    return (f'<p class="summary"><b>{summary(rows)}</b><br>{costs(rows,quotes)}</p>'+
            _table(title,data)+'<p>按清单项目计数。报价按行填写，合并同一物料后再计价。未列数量、人工和未报价项不计入。</p>',
            buf.getvalue().encode("utf-8-sig"))


def _movement_table(moves):
    head=("位号","范围","原 X","原 Y","当前 X","当前 Y","ΔX","ΔY")
    rows=[]
    for ref,m in moves.items():
        values=(m.before.x,m.before.y,m.after.x,m.after.y,m.dx,m.dy)
        rows.append((ref,m.after.kind,*(f"{x:.3f}" for x in values)))
    buf=io.StringIO(newline="")
    writer=csv.writer(buf)
    writer.writerow(head)
    for ref,*values in rows:
        writer.writerow(["'"+ref if ref.lstrip().startswith(("=","@","+","-")) else ref,*values])
    text=(f'<h2>同位号中心位移　{len(rows)} 处</h2>'
          '<p>按正面俯视计算当前减原版，单位 mm。仅比较同类板图中两版均唯一的位号，'
          '任一轴变化达到 0.001 mm 才列出。请确认位号未重编，另核器件实体、焊锡和高度。</p>'
          '<p>坐标与位移分别取三位小数。'+("仅显示前 40 处。" if len(rows)>40 else "")+
          '<a href="中心位移.csv">查看完整中心位移表</a></p>')
    return text+_table(head,rows[:40]),buf.getvalue().encode("utf-8-sig")


def _paper_labels(job,xmin,ymax,width,height):
    """Move only captions. Never shift, obscure or shrink a physical feature to fit a name."""
    board=job.plate
    zones=[(0,height-11,11,height)]
    def box(x,y,a,b):
        u,v=8+x-xmin,8+ymax-y
        return u-a,v-b,u+a,v+b
    for x,y,d in board.holes:
        r=max(1,d/2)
        zones.append(box(x,y,r,r))
    for s in job.spots:
        r=max(1,s.d/2+job.offset)
        zones.append(box(s.x,s.y,r,r))
    for i,(x,y) in enumerate(board.outline):
        a,b=board.outline[i-1]
        zones.append(box((a+x)/2,(b+y)/2,abs(a-x)/2+.15,abs(b-y)/2+.15))
    zones.extend(box(q.x,q.y,q.u+q.r,q.v+q.r) for q in board.marks)
    placed=[]
    for s in job.spots:
        x,y=8+s.x-xmin,8+ymax-s.y
        r=max(1,s.d/2+job.offset)+.55
        a,b=1.08*len(s.ref)+.42,1.8
        for u,v in ((x,y+r+b),(x,y-r-b),(x+r+a,y),(x-r-a,y)):
            if not (a+.35<=u<=width-a-.35 and b+.35<=v<=height-b-.35):
                continue
            if any(l<u+a and h>u-a and t<v+b and z>v-b for l,t,h,z in zones):
                continue
            zones.append((u-a,v-b,u+a,v+b))
            placed.append(f'<text x="{u:.5f}" y="{v+.85:.5f}" text-anchor="middle" '
                          f'font-size="2.6" fill="#aa2332">{_e(s.ref)}</text>')
            break
    return placed


def _paper(job):
    b=job.plate
    if not b:
        return None
    xmin,ymin=map(min,zip(*b.outline))
    xmax,ymax=map(max,zip(*b.outline))
    width,height=xmax-xmin+16,ymax-ymin+16
    if width>180 or height>201:
        return None
    if any(not (xmin<=s.x<=xmax and ymin<=s.y<=ymax) or s.d/2+job.offset>8 for s in job.spots):
        return None
    # Refuse a cropped paper gauge if a tall component or a large pad extends beyond the margin.
    if any(p.x-p.u-p.r<xmin-7 or p.x+p.u+p.r>xmax+7 or p.y-p.v-p.r<ymin-7 or p.y+p.v+p.r>ymax+7
           for p in b.marks):
        return None
    if any(x-d/2<xmin-7 or x+d/2>xmax+7 or y-d/2<ymin-7 or y+d/2>ymax+7 for x,y,d in b.holes):
        return None
    svg=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.8g}mm" height="{height:.8g}mm" '
         f'viewBox="0 0 {width:.8g} {height:.8g}" role="img" aria-label="正面俯视，板背投影，毫米">',
         f'<g transform="translate({8-xmin:.9f} {8+ymax:.9f}) scale(1 -1)" stroke-width=".18" fill="none">']
    rim=" ".join(f"{x},{y}" for x,y in b.outline)
    svg.append(f'<polygon points="{rim}" stroke="#192b3f" stroke-width=".24"/>')
    for q in b.marks:
        w,h=q.u+q.r,q.v+q.r
        color="#82521a" if q.kind=="待核孔" else "#667787"
        svg.append(f'<rect x="{q.x-w}" y="{q.y-h}" width="{2*w}" height="{2*h}" rx="{q.r}" '
                   f'stroke="{color}" stroke-width=".1" fill="#e0e7ed"><title>{_e(q.ref)}</title></rect>')
    for x,y,d in b.holes:
        svg.append(f'<circle cx="{x}" cy="{y}" r="{d/2}" fill="white" stroke="#13599e"/>')
    for s in job.spots:
        x,y,r=s.x,s.y,s.d/2
        svg.append(f'<circle cx="{x}" cy="{y}" r="{r}" stroke="#ae2b38"/>')
        svg.append(f'<circle cx="{x}" cy="{y}" r="{r+job.offset}" stroke="#ae2b38" stroke-dasharray=".5 .5"/>')
    for x,y in [*(h[:2] for h in b.holes),*((s.x,s.y) for s in job.spots)]:
        svg.append(f'<path d="M{x-1},{y}h2 M{x},{y-1}v2" stroke="#233952" stroke-width=".12"/>')
    svg.append('</g>')
    placed=_paper_labels(job,xmin,ymax,width,height)
    svg.extend(placed)
    svg.append(f'<path d="M3 {height-3}v-6m-1 1l1 -1 1 1 M3 {height-3}h6m-1 -1l1 1 -1 1" '
               'fill="none" stroke="#142a3d" stroke-width=".25"/></svg>')
    bar=('<svg xmlns="http://www.w3.org/2000/svg" width="78mm" height="9mm" viewBox="0 0 78 9">'
         '<path d="M1 5H51 M1 2V8 M51 2V8" stroke="#15263b" stroke-width=".2"/>'
         '<text x="54" y="6.3" font-size="4">50 mm</text></svg>')
    title="合榫　原尺寸纸样"
    intro=(f'<p class="single">{_e(b.name)}　{_e(b.source)}　{_num(xmax-xmin)} × {_num(ymax-ymin)} mm</p>'
           f'<p>正面俯视，板背投影。X 向右，Y 向上。左下包围角 ({xmin:g}, {ymin:g}) mm。</p>')
    miss="未标编号的支点请对照报告。" if len(placed)<len(job.spots) else ""
    ending=(f'<p>蓝圈为孔，灰色为板背已读范围，红圈为头部，虚线含径向偏差。{miss}</p>'
            '<p><strong>A4 纵向，100% 实际大小，关页眉页脚。</strong> 校准线不等于 50 mm 请勿使用。</p>'
            '<p>纸样只作位置核对。先看配套报告的缺项，不可据此钻孔或判定实物接触。</p>')
    return _page(title,intro+"".join(svg)+bar+ending,
                 '@page{size:A4 portrait;margin:12mm}svg{display:block;margin:1mm 0}'
                 '.single{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}'
                 '@media print{body{width:184mm}h1{font-size:14pt;margin:0}p{margin:0;line-height:1.55}}')

def _projection(job):
    b=job.plate
    rows=evaluate(b,job.spots,job.offset,job.extra)
    out=[f'<h2>板背投影　{_e(b.name)}</h2><p>{_e(b.source)}　{len(b.holes)} 个候选孔，'
         f'{sum(p.kind!="孔口" for p in b.marks)} 处板背标记。'
         f'径向偏差 {job.offset:g} mm，平面预留 {job.extra:g} mm。</p>']
    if b.digest:
        out.append(f'<p class="small">输入标识　{_e(b.digest)}</p>')
    out.extend(f"<p>{_e(note)}</p>" for note in b.notes)
    view=[]
    for s,q in zip(job.spots,rows):
        text=("待复核" if q.pending else "投影不足" if not q.clear else
              "已读范围满足" if b.complete else "缺资料")
        missing=q.nearest=="未配对安装孔"
        view.append((s.ref+(" 同心" if s.mounted else " 独立"),f"{s.x:g}, {s.y:g}",_num(s.d),
                     q.nearest,"—" if missing else f"{q.gap:+.3f}","—" if missing else f"{q.limit:.2f}",
                     text+" "+"、".join(q.pending[:4])))
    if view:
        out.append(_table(("支点","中心 X, Y","头径","最近项","净距","头径上限","投影结果"),view))
        out.append("<p>同心模式只排除所选孔及其同心孔口。上限按已知投影向下取至 0.01 mm，缺项需复核。</p>")
    else:
        out.append("<p>未放支点，尚未检查螺钉头部。</p>")
    out.append("<p>坐标按板正面俯视，单位 mm。负间距表示平面可能重叠，实际接触还取决于轴向高度。</p>")
    return "".join(out)


def _caliper(job):
    pair=pair_options(job.dims,job.installed)
    opts=pair.options
    stock=[(size_label(r),_num(r.bottom),_num(r.top),_num(r.capacity),
            "、".join(map(_num,pair.by_height[r.height])) or "—",
            r.reason+(" · 选用" if r==pair.chosen else "")) for r in opts.rows]
    names=dict(FIELDS,base="固定高度",sinks="裸片库存")
    labels="　".join(f"{name} {_e(job.dims.get(k) or '未填')}" for k,name in names.items())
    if opts.high is None:
        interval=f"下限 {opts.low:g} mm，反算模式，须补总高。"
    elif opts.low>opts.high:
        interval=f"下限 {opts.low:g} mm 超过上限 {opts.high:g} mm，单换隔套无解。"
    else:
        interval=f"{opts.low:g} 至 {opts.high:g} mm。"+("" if pair.chosen else "当前库存无合适档位。")
    return ("<h2>卡尺试算</h2><p>从内底面向上量至板底。基础件可选加一片平垫。同总高优先直接用基础件。单位 mm，每侧计入总偏差。</p>"
            f"<p>{labels}</p><p><b>总架高　{interval}</b></p>"+
            _table(("总架高","板背净距","上方净距","组件限高","可容纳裸片","当前组件"),stock)+
            "<p>组件限高已扣预留。裸片另扣固定高度，候选组合独立于当前组件。几何空间不能证明散热能力或实际温升。</p>")


def _thermal(job):
    c=cooling(job.thermal)
    if not c:
        return ""
    values="　".join(f"{title} {_e(job.thermal[key])}" for key,title in HEAT_FIELDS.items()
                    if job.thermal.get(key))
    out=[f"<h2>散热核对</h2><p>{values}</p>"]
    if c.air:
        out.append(f"<p>{c.ventilation()} 仅适用明确进排风，以整机空气带走热量估算，不能代替芯片测温。</p>")
    if c.surface_rise is not None:
        out.append(f"<p>记录的表面温升 {c.surface_rise:g} K。按表面减环境计算，单次记录不判稳态。</p>")
    return "".join(out)


def export_folder(job,parent,*,original=None,aligned=False,quotes=None):
    files={"当前预检.json":job_bytes(job)}
    body=[f'<p>{_e(job.shell)}　单位 mm　{datetime.now():%Y-%m-%d %H:%M}</p>']
    if original:
        files["原版预检.json"]=job_bytes(original)
        rows=compare(original,job,aligned=aligned)
        if rows:
            snippet,files["复用清单.csv"]=reuse_files(rows,quotes or {})
            body.append("<h2>旧件复用清单</h2>"+snippet)
        moves=centre_moves(original,job,aligned=aligned)
        if moves:
            section,files["中心位移.csv"]=_movement_table(moves)
            body.append(section)
        delta=surface_change(cooling(original.thermal),cooling(job.thermal))
        if delta is not None:
            body.append(f"<p><b>表面温升差 {delta:+g} K</b>　当前减原版。测点与工况标记相同，仍须核实负载与测量时长。</p>")
        elif original.thermal or job.thermal:
            body.append("<p>两版缺少同一测点、同一工况的完整温度记录，未计算温升差。</p>")
        plan=retain_plan(original,job)
        if plan:
            body.append(f"<p><b>{plan.text()}</b> 仅从原有架高、当前库存和两版实量头高中择优。"
                        "未改变清单。须另核平面避让、螺纹、头径及散热。</p>")
        if original.plate or job.plate:
            body.append("<p>"+("已确认两版原点与方向一致。" if aligned else "两版平面基准未确认。")+"</p>")
    paper=_paper(job)
    if paper:
        files["原尺寸纸样.html"]=paper
        body.append('<p><a href="原尺寸纸样.html">打开 A4 原尺寸纸样</a>　打印后先量校准线。</p>')
    else:
        body.append("<p>未生成纸样。"+("没有板图。" if not job.plate else
                    "尺寸或标记超出单张 A4 的可用范围，未自动缩小。")+"</p>")
    for prefix,doc in [("当前",job),("原版",original)]:
        if not doc:
            continue
        if original:
            body.append(f"<h2>{prefix}输入</h2>")
        if doc.plate:
            body.append(_projection(doc))
        if doc.dims:
            body.append(_caliper(doc))
        if doc.thermal:
            body.append(_thermal(doc))
    body.append("<p>本表供设计预检。请核对实物公差、锁紧、绝缘、试装和实测温升。原始设计未被修改。</p>")
    files["装配预检.html"]=_page("合榫　装配预检","".join(body))
    return publish(parent,files,"合榫预检")


def publish(parent,files,prefix):
    base=Path(parent).resolve(strict=True)
    stem=prefix+datetime.now().strftime("-%Y%m%d-%H%M%S")
    with TemporaryDirectory(dir=base,prefix="hesun-") as temp:
        stage=Path(temp)/"data"
        stage.mkdir()
        for name,content in files.items():
            (stage/name).write_bytes(content)
        for n in range(100):
            dest=base/(stem+(f"-{n}" if n else ""))
            if not os.path.lexists(dest):
                try:
                    stage.rename(dest)
                    return dest
                except FileExistsError:
                    continue
    raise ValidationError("目录已存在，请改选独立的输出位置。")
