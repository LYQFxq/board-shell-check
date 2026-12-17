"""Static, script-free assembly report with switchable evidence overlays."""
from html import escape
import math

from .layout import FACES, LABELS, plane, projection, shapes
from .layout_dxf import projected, rect
from .layout_reuse import changed_services, service_cells, SERVICE_HEADER
from .module_library import catalog
from .thermal import FLAGS
from .thermal_view import report_section


def n(raw):
    if raw is None:
        return "—"
    if abs(raw)<.0005:
        from .layout import EPS
        return "0" if abs(raw)<=EPS else f"{raw:.4g}"
    return f"{raw:.3f}".rstrip("0").rstrip(".")


def seq(items):
    return " × ".join(n(i) for i in items)


def table(headers,rows):
    labels=headers.split()
    def cells(tag,values):
        line=[]
        for i,value in enumerate(values):
            text=str(value)
            attrs=""
            if tag=="td":
                label=labels[i] if i<len(labels) else "值"
                attrs=f' data-label="{escape(label)}"'
                if any(a.isdigit() for a in text) and all(a in "0123456789. +%−-×°" for a in text):
                    attrs+=' class="metric"'
                elif text in ("需改","待核"):
                    attrs+=' class="change"' if text=="需改" else ' class="pending"'
            line.append(f"<{tag}{attrs}>{escape(text)}</{tag}>")
        return "<tr>"+"".join(line)+"</tr>"
    return ('<div class="scroll"><table><thead>'+cells("th",labels)+'</thead><tbody>'+
            "".join(cells("td",row) for row in rows)+"</tbody></table></div>")


def chart(scene,report,face):
    view=projection(scene["box"],face)
    x,y,X,Y=view
    scale=min(960/(X-x),440/(Y-y))
    u=lambda a:520+scale*(a-(x+X)/2)
    v=lambda b:259-scale*(b-(y+Y)/2)
    bad={i["part"] for i in report["issues"]}
    parts=[f'<svg viewBox="0 0 1040 524" role="img" aria-label="{FACES[face]}安装图">']
    def shape(s,style,title=""):
        if isinstance(s,dict):
            pts=" ".join(f"{u(x)},{v(y)}" for x,y in s["rim"])
            parts.append(f'<polygon points="{pts}" class="{style}"><title>{escape(title)}</title></polygon>')
            return
        a,b=u(s[0]),v(s[1])
        r=s[2]*scale/2
        h=s[-1]*scale/2
        if len(s)==3:
            coords=f'circle cx="{a}" cy="{b}" r="{r}"'
        else:
            coords=f'rect x="{a-r}" y="{b-h}" width="{r*2}" height="{h*2}"'
        parts.append(f'<{coords} class="{style}"><title>{escape(title)}</title></{coords.split()[0]}>')
    shape(rect(view),"boundary")
    for t in scene["fixed"]:
        board=t["board"]
        shape(projected(t,face),"target v"+board,board+" "+t["ref"])
    for t in scene["protected"]:
        if t["face"]==face:
            shape(t["shape"],"protected",t["ref"])
    for m in report["members"]:
        if m["face"]!=face:
            continue
        for box in m["service"]:
            shape(rect(projection(box,face)),"service",m["id"]+" 预留")
        shape(rect(projection(m["box"],face)),"bad" if m["id"] in bad else "body",m["id"])
        for tag,s in shapes(m):
            shape(s,"hole" if "/H" in tag else "cut",tag+" · "+seq(s))
        a,b=m["uv"]
        parts.append(f'<text x="{u(a)}" y="{v(b)+5}" text-anchor="middle">{m["id"]}</text>')
    for item in changed_services(report):
        old=item["old"]
        if old and old["face"]==face:
            for i,box in enumerate(old["service"],1):
                shape(rect(projection(box,face)),"prior-service",item["id"]+f" 改前预留 S{i}")
    for change in report["changes"]:
        old=change["old"]
        if old and old["face"]==face:
            shape(old["shape"],"prior",change["feature"]+" 原位置")
    parts.append(f'<text x="{u(x)}" y="511">({n(x)}, {n(y)})</text>')
    parts.append(f'<text x="{u(X)}" y="26" text-anchor="end">({n(X)}, {n(Y)})</text></svg>')
    return "".join(parts)


STYLE="""
*{box-sizing:border-box}body{margin:0;background:#eef1f5;color:#172635;font:15px/1.65 "Segoe UI","Microsoft YaHei UI",sans-serif;font-variant-numeric:tabular-nums}
main{margin:auto;max-width:1152px;padding:24px 16px}header{background:#15263b;color:white;border-radius:8px;padding:24px}
header p{color:#d1e5fa}h1,h2,p{margin:0 0 .6em}h1{display:flex;align-items:baseline;flex-wrap:wrap;gap:4px 24px;font-size:28px;letter-spacing:.5px}
h1 .counts{display:flex;flex-wrap:wrap;gap:0 20px;font-variant-numeric:tabular-nums}
.counts>*{white-space:nowrap}h2{font-size:19px}
section{margin:16px 0;background:white;padding:24px;border-radius:8px;break-inside:avoid}
.kicker{font-size:13px;letter-spacing:2px;font-weight:bold;color:#a1d8fc}strong{color:#75dfc3}.negative{color:#ffafac}
p,td,small{overflow-wrap:anywhere}.chips{display:flex;gap:12px;flex-wrap:wrap}.chips b{flex:1;min-width:130px;padding:12px;background:#204664;border-radius:6px}
a{color:#145fac;text-decoration:none;font-weight:600}table{border-collapse:collapse;width:100%;font-size:14px}th,td{text-align:left;padding:8px 12px;border-bottom:1px solid #e1eaf2;max-width:35em}
th{background:#f5f7fa;color:#526477;white-space:nowrap}
td.metric{font:15px Consolas,monospace;text-align:right;white-space:nowrap;overflow-wrap:normal}
@media(max-width:700px){section,header{padding:12px}section{margin:8px 0}main{padding:8px}h1{font-size:22px}}
tr:nth-child(2n){background:#f8fafc}.scroll{overflow:auto}
small,label{color:#526980;font-size:13px}label{margin-right:20px;cursor:pointer}.notice{border-left:4px solid #d4992a;background:#fff8e9;padding:12px}
svg{display:block;width:100%;background:#f5f7fa;margin:12px auto;border-radius:4px}
svg rect,svg circle{stroke-width:1.8;fill:none;stroke:#8a9db2}.boundary{stroke:#415a72;fill:#fff}.target{stroke-width:1;fill:#8194a715;stroke:#9faebb}.vA{stroke:#7baacc}.vB{stroke:#8b75a9;stroke-dasharray:6 4}
.body{fill:#136bc122;stroke:#1964b1}.bad{fill:#b9213322;stroke:#b22e3c}.service,.prior{stroke-dasharray:6 4;stroke:#c6872b}.service{fill:#efa12c22}
.hole,.cut{stroke:#166ccd;fill:#fff}.cut{stroke:#07816d;fill:#e1f6ee}.protected{stroke:#993592}.prior{stroke-width:2}
svg text{font:600 16px 'Microsoft YaHei UI',sans-serif;paint-order:stroke;stroke:#fff;stroke-width:4;fill:#183550}
.prior-service{stroke:#8542a1;stroke-dasharray:8 5;stroke-width:2.4;fill:none}
#a:not(:checked)~section .vA,#b:not(:checked)~section .vB,#p:not(:checked)~section .prior,#p:not(:checked)~section .prior-service{display:none}
input{accent-color:#146ec6;margin-top:22px} @media print{body{background:#fff}main{padding:0}header{color:#132e48;background:white}header p,.kicker,strong,.negative{color:#14304b}.chips b{background:#eef3f8}.scroll{overflow:visible}td,th,td.metric{padding:4px;font-size:10px}tr{break-inside:avoid}}
td.change{color:#ad2935;font-weight:bold;white-space:nowrap}td.pending{color:#865309;white-space:nowrap}
.chips b{font-variant-numeric:tabular-nums}header p:last-of-type{margin:12px 0 16px}
h2 a{font-size:15px}h2,h3{break-after:avoid}nav{display:flex;gap:8px 20px;flex-wrap:wrap;margin:16px 0 0}
nav a{font-size:14px}a:focus-visible,.figure:focus-visible{outline:2px solid #155fba;outline-offset:2px}
section:target h2{color:#155fba}.figure{max-width:100%;overflow-x:auto;break-inside:avoid}
.figure svg{min-width:756px}svg text{font-family:"Segoe UI","Microsoft YaHei UI",sans-serif}
@media screen and (max-width:820px){
  .figure:before{content:"左右滑动查看全图";font-size:13px;color:#526477}
  table,tbody{display:block;width:100%}thead{position:absolute;width:1px;height:1px;clip-path:inset(50%);overflow:hidden}
  tbody tr{display:grid;grid-template-columns:1fr 1fr;gap:0 20px;padding:12px}
  tbody td,tbody td.metric{display:grid;grid-template-columns:6.4em minmax(0,1fr);gap:8px;align-items:baseline;
    border:0;min-width:0;max-width:none;padding:4px 0;text-align:left;white-space:normal;overflow-wrap:anywhere}
  td:before{content:attr(data-label);color:#526477;font:13px/1.6 "Segoe UI","Microsoft YaHei UI",sans-serif}
  td[data-label="依据"],td[data-label="下一步"],td[data-label="说明"],td[data-label="元件名称"]{grid-column:1/-1}
  .chips{gap:8px}.chips b{padding:8px;font-size:14px}h2{font-size:18px}
}
@media screen and (max-width:610px){tbody tr{grid-template-columns:1fr;padding:12px 8px}h1{line-height:1.45;flex-direction:column}h1 .counts{font-size:19px;gap:0 16px}}
@media print{nav{display:none}header,section{padding:12px 16px;margin:8px 0}
section:first-of-type{break-inside:auto}h1{font-size:23px}h2{font-size:17px}
header,p,small{font-size:12px;line-height:1.45}.chips b{padding:8px}
td,th,td.metric{font-size:11px;line-height:1.42;padding:4px}
.figure{overflow:visible}.figure svg{min-width:0}table{break-inside:auto}thead{display:table-header-group}}
"""


def html(scene,plan,doc,actions=None):
    lib=catalog(plan["parts"])
    r=doc["result"]
    from .layout_reuse import output_allowed
    from .design_review import HEADERS, handover
    if actions is None:
        actions=handover(scene,plan,r)
    needs=sum(row[0]=="需改" for row in actions)
    pending=sum(row[0]=="待核" for row in actions)
    ok=r["passed"]
    released=output_allowed(r)
    gap=r["rules"]
    members=r["members"]
    text="已通过所列机械检查" if ok else f'机械冲突 {len(r["issues"])} 项'
    reuse=r.get("reuse")
    if reuse:
        from .layout_reuse import LABELS as REUSE
        text=("当前排布净距符合" if ok else text)+"　·　旧壳孔窗"+REUSE[reuse["status"]]
    title="两版 PCB 共壳" if scene["kind"]=="dual" else "自由内腔"
    size=seq([b-a for a,b in zip(scene["box"],scene["box"][3:])])
    status=(r.get("cooling") or {}).get("thermal",{}).get("status")
    heat=FLAGS[status] if status else ("仅初筛" if r.get("cooling") else "未设置")
    release="可出机械参考图" if released else "仅导出问题报告"
    page=['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
          '<meta http-equiv="Content-Security-Policy" content="default-src \'none\';style-src \'unsafe-inline\'">',
          '<title>元件排布 · 机械复核</title><style>'+STYLE+'</style><main>',
          f'<header><p class="kicker">钣金协同工作台　/　板壳校核　v{doc["version"]}</p>',
          f'<h1>{title} <span class="counts"><strong class="{"negative" if needs else ""}">需改 {needs} 项</strong> <span>待核 {pending} 项</span></span></h1>',
          f'<p>{text}　·　通风 {heat}　·　{release}</p>',
          f'<p>内腔 {size} mm　·　{len(members)} 个元件　·　安装基准沿装配坐标正向投影</p>',
          f'<div class="chips"><b>装配净距　{n(gap["gap"])} mm</b><b>侧壁预留　{n(gap["wall"])} mm</b>',
          f'<b>孔窗留边　{n(gap["web"])} mm</b><b>最小余量　{n(r["reserve"])} mm</b></div></header>']
    directory_index=len(page)
    navigation=[]
    def section(title,body):
        key=f"section-{len(navigation)+1}"
        name=title.split("　/")[0].split("　·")[0]
        navigation.append((key,name))
        body=body.replace("<svg ",'<div class="figure" tabindex="0" role="group" aria-label="图形，可横向滚动"><svg ').replace("</svg>","</svg></div>")
        page.append(f'<section id="{key}"><h2>'+title+"</h2>"+body+"</section>")
    section('改版复核　/　<a href="改版复核.csv">交接清单</a>',
            '<p>仅检查已录入的装配条件。扩窗按原面板逐处试算，保持其余旧孔窗不变。'
            '未计制造公差与刀具。机械出图、通风估算和实物验收分开判断。</p>'+
            table(HEADERS,actions))
    if reuse:
        rule=reuse["rules"]
        section('旧壳孔窗　/　<a href="旧壳孔窗复核.csv">CSV 表格 ↗</a>',
            '<p><b>'+("必须沿用原孔窗" if rule.get("required") else "允许提出改壳方案")+
            '</b>　'+("底图与试件按当前尺寸生成。" if released else "本包仅供查错，未输出底图、坐标表或试件。")+'</p>'+
            f'<p>安装孔中心限差 {n(rule["hole"])} mm，窗口单边预留 {n(rule["edge"])} mm。'
            f'需改动 {reuse["blocking"]} 处，待复核 {reuse["unverified"]} 处。</p>'+
            table("面 基准孔窗 当前孔窗 ΔU ΔV 中心偏移 余量 结果 说明",
                  [(FACES[x["face"]],x["old"] or "—",x["new"] or "—",*map(n,x["delta"] or (None,None)),
                    n(x["shift"]),n(x["reserve"]),REUSE[x["status"]],x["note"]) for x in reuse["rows"]])+
            '<p class="notice">固定装配坐标，按同一元件编号、面和用途一对一匹配。孔余量为中心限差减去偏移，'
            '窗余量为旧窗覆盖当前轮廓的最小边距减去预留，单位 mm。'
            '旧壳以设定的基准为准，实物尺寸、光路、密封和螺钉装配均需另核。</p>')
        if r["impact"]:
            from .layout_reuse import IMPACT_HEADER, impact_cells
            section('装配变更　/　<a href="装配变更.csv">CSV 表格 ↗</a>',
                    table(IMPACT_HEADER,[impact_cells(x) for x in r["impact"]])+
                    '<small>统一使用当前间距要求重算。每个元件显示余量最小的一项，前后约束对象可能不同。'
                    'S 为接线或维护预留区，实距为负代表相交，余量为实距减要求值。未输入的线束和装拆路径不在此表内。</small>')
            boxes=list(service_cells(r))
            if boxes:
                section('接线预留对比　/　<a href="接线预留.csv">CSV 表格 ↗</a>',
                        table(SERVICE_HEADER,[(*row[:4],*map(n,row[4:])) for row in boxes])+
                        '<small>使用装配坐标，按各版实际预留框列出最小角和最大角。S 编号只在本版内有效。'
                        '改前为紫色虚线，当前为橙色填充。请核对线长、弯曲半径和插拔空间。</small>')
    if r["issues"]:
        section("冲突清单",table("元件区域 版本 对象 问题 有符号间距 要求 Z向间距",
            [(i["feature"],i["board"] or "通用",i["against"],LABELS[i["code"]],n(i["actual"]),n(i["required"]),n(i["dz"])) for i in r["issues"]])+
            "<small>负值表示侵入或越界。Z 为原装配坐标高度轴。当前只保留问题记录和方案。</small>")
    prior_faces={i["old"]["face"] for i in changed_services(r) if i["old"] and i["old"]["service"]}
    prior_label="改前孔窗与接线预留" if prior_faces else "改前孔窗 · 橙色虚线"
    page.append(f'<input id="p" type="checkbox" checked><label for="p">{prior_label}</label>')
    if scene["kind"]=="dual":
        page.append('<input id="a" type="checkbox" checked><label for="a">A 版占位</label><input id="b" type="checkbox" checked><label for="b">B 版占位</label>')
    for f in FACES:
        current_face=any(m["face"]==f for m in members)
        if not current_face and f not in prior_faces:
            continue
        link=f'　<a href="{f}.dxf">取用 DXF ↗</a>' if released and current_face else ""
        section(FACES[f]+"　/　"+plane(f)+link,chart(scene,r,f)+
                '<small>蓝框为元件外形，蓝圆为安装孔，绿色为开窗，琥珀色填充为预留。壁板内框供定位，投影相交需结合深度判断。</small>')
    section("排布与最小余量",table("编号 元件 安装面 中心U 中心V 转角 状态 限制来源 余量mm",
        [(m["id"],lib[m["part"]]["name"],FACES[m["face"]],*map(n,m["uv"]),str(m["turn"])+"°",
          "锁定" if m["locked"] else "可调",i["board"]+" "+i["against"],n(i["reserve"])) for m,i in zip(members,r["closest"])])+
        "<small>余量为实距减要求。各件分别对全套装配查找最紧约束。零余量刚好达到设定下限。</small>")
    if r["changes"] or r["revisions"]:
        def show(src):
            return FACES[src["face"]]+" "+seq(src["shape"]) if src else "—"
        changes=table("孔窗标记 变更前 变更后 ΔU ΔV",[(c["feature"],show(c["old"]),show(c["new"]),
                    *map(n,c["delta"] or [None,None])) for c in r["changes"]])
        section("与基准版对比",'<p>改动元件　'+"、".join(c["id"] for c in r["revisions"])+'</p>'+changes+
            '<small>'+("按同一元件编号、面和用途一对一匹配。" if reuse else "按元件编号与孔窗次序匹配。")+
            '换面或增删时不计算跨面位移。仅外形变化时请核对占位。</small>')
    clips=[(m["id"],seq(lib[m["part"]]["fixed_clip"]["xyz"]),len(m["service"]))
           for m in members if "fixed_clip" in lib[m["part"]]]
    if clips:
        section("机壳固定线夹",table("元件 线夹XYZ_mm 走线包络数",clips)+
                "<small>坐标相对于机壳。此处仅复核保守占位，线长、导向误差与弯曲请对照同次走线记录。改变安装位置后须重新走线。</small>")
    c=r["cooling"]
    if c:
        desc={"insufficient":"自由风量上限不足","unknown":"未提供自由风量","unverified":"实际工作点待实测"}[c["status"]]
        hits="、".join(f'{a["board"]} {escape(a["ref"])} 距 {n(a["distance_mm"])} mm' for a in c["obstructions"])
        shadow="　".join(f'{k} {v:.2f}%' for k,v in c["projection_pct"].items())
        section("风口与遮挡",
            f'<p>{c["fan"]}　风口 {n(c["area_mm2"])} mm²，向内预留 {n(c["depth"])} mm。原曲线自由风量 {n(c["free_air_m3h"]) if c["free_air_m3h"] else "未知"} m³/h。</p>'+
            f'<p>投影覆盖估算　{shadow}。相交区域每版只计一次。此比例不能换算为风量损失。</p>'+
            '<p class="notice">'+("直投影遇到 "+hits if hits else "指定范围内未见已建模障碍。")+'</p>')
        if c["intakes"]:
            section("进风框与外贴面积",table("进风框 安装面 开窗mm² 预留区投影覆盖 最近占位",[
                (o["id"],FACES[o["face"]],n(o["area_mm2"]),"　".join(f"{k} {v:.2f}%" for k,v in o["projection_pct"].items()),
                 "、".join(sorted(set(i["ref"] for i in o["obstructions"]))) or "无") for o in c["intakes"]])+
                f'<p>开窗合计 {n(c["opening_mm2"])} mm²。平贴滤棉的有效迎风面积还应扣除压边和遮挡。外部安装空间需另测。</p>')
        if "thermal" in c:
            section("风阻与温升　·　"+FLAGS[c["thermal"]["status"]],report_section(c,table))
        else:
            section("通风初筛　·　"+desc,
                f'<p>需带走 {n(c["watts"])} W，允许温升 {n(c["rise"])} K。估算风量 3.1 × 热量 ÷ 温升 = {n(c["required_m3h"])} m³/h。</p>'+
                '<small>'+c["limit"]+"</small>")
    if released:
        section('孔窗坐标　/　<a href="孔窗坐标.csv">CSV 表格 ↗</a>',table("特征 面 类型 U V 尺寸mm",
            [(label,FACES[m["face"]],"安装孔" if "/H" in label else "开窗",n(h[0]),n(h[1]),("Ø" if len(h)==3 else "")+seq(h[2:]))
                for m in members for label,h in shapes(m)])+
            "<small>只用 MOUNT 和 CUTOUT 核对新增孔窗。其他图层为辅助线。DXF 为内腔投影参考，展开、镜像、加工公差与紧固方式须另核。</small>")
    for name,trial in doc["trial"].items():
        section(f'局部试打　/　<a href="{name}">{name} ↗</a>',
            f'<p>{seq(trial["size_mm"])} mm　·　单一闭合件　·　{len(trial["holes"])} 个圆形，{len(trial.get("rectangles",[]))} 个矩形。实际打印待实测。</p>'+
            '<small>'+escape(" ".join(trial["unverified"]))+"</small>")
    section("尺寸来源与适用范围",table("编号 包络mm 依据",[(p["id"],seq(p["size"]),p["source"]) for p in lib.values()])+
            "<p>"+escape(" ".join(scene["notes"]))+"</p><small>仅覆盖输入的包络、预留区与面板几何。装配顺序、线缆弯曲、紧固件、电气、热性能和整机实物待实测。</small>")
    page.append('<small>工作文件　<a href="plan.json">方案</a>　<a href="layout.json">复核数据与校验值</a></small></main></html>')
    links="".join(f'<a href="#{key}">{escape(name)}</a>' for key,name in navigation
                  if name in {"改版复核","旧壳孔窗","冲突清单","接线预留对比","风阻与温升","孔窗坐标","尺寸来源与适用范围"})
    page.insert(directory_index,'<nav aria-label="报告目录">'+links+'</nav>')
    return "".join(page)
