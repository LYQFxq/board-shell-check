"""Offline HTML for a joint design review."""
from html import escape


from .joint_clearance import measure_text, limit_text
from .shared_preview import mesh_view
from .shared_projection import projection, STYLE as PROJECTION_STYLE


STYLE = """
*{box-sizing:border-box}body{margin:0;background:#edf2f6;color:#163047;font:15px/1.66 "Microsoft YaHei UI","PingFang SC",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1220px;margin:auto;padding:26px}header{background:#102d47;color:white;padding:14px 0}
header>div{margin:auto;max-width:1220px;padding:0 26px}header span{color:#b8d2e9;font-size:13px}
.bar,.buttons,.links{display:flex;align-items:center;flex-wrap:wrap;gap:9px}.bar{justify-content:space-between}
h1,h2,h3,p{margin:0}h1{font-size:clamp(22px,2.8vw,32px);letter-spacing:-.035em;line-height:1.35;margin:9px 0}h2{font-size:18px;margin-bottom:8px}
a{color:#115f9c;text-underline-offset:4px}a:focus-visible,button:focus-visible,canvas:focus-visible{outline:2px solid #1770ba;outline-offset:2px}
.note,small{color:#536b80;font-size:13px}.tag,button{font:inherit;font-size:13px;padding:5px 11px;border-radius:6px;background:white;border:1px solid #b3c7d8;color:#244662}button{cursor:pointer}
button[aria-pressed=true]{background:#144c7f;color:white;border-color:#144c7f}
.tag{font-weight:700;border:none;background:#dcf2e8;color:#096543}.bad{background:#ffe7e4;color:#973128}
.card{background:white;border:1px solid #d3dfe9;border-radius:12px;padding:20px;margin-top:17px;min-width:0}
.two{display:grid;grid-template-columns:1.14fr 1fr;gap:17px}.hero{margin-top:0;padding:8px 0 0}
.metric{font-size:28px;font-weight:700;line-height:1.35;margin:6px 0 9px}.metric span{font-size:14px;color:#496884}
.panel{background:#eef6fd;border-left:3px solid #2c75b1;margin:12px 0 0;padding:9px 13px}
.row{display:grid;grid-template-columns:95px 1fr;gap:8px;align-items:center;font-size:13px;margin:8px 0}
.track{height:30px;position:relative;background:#f0f4f7;border-radius:3px;overflow:hidden}.seg{position:absolute;top:3px;bottom:3px;border-radius:3px;background:#477ba3;color:white}
.old{background:#fff;border:1px dashed #627e96}.new{background:#167864}
.rule{border-top:1px solid #dce5ec;margin:14px 0 10px}.num{font-weight:600;color:#105c99}
.scroll{overflow:auto}table{border-collapse:collapse;width:100%;font-size:14px;white-space:nowrap}td,th{text-align:left;padding:10px 11px;border-bottom:1px solid #dfe7ee}th{background:#f1f6fa;color:#3a546e;font-size:13px}
tr.chosen{background:#e6f2fc}td.wrap{min-width:148px;white-space:normal}table a{font-weight:600}
canvas{display:block;width:100%;height:clamp(220px,26vw,326px);border-radius:8px;margin:12px 0;touch-action:none;cursor:grab}
.links{margin-top:12px}.links a{display:inline-block;text-decoration:none;background:#eaf3fb;padding:6px 11px;border-radius:5px;font-size:14px}
footer{padding:21px 0 10px;overflow-wrap:anywhere}.stamp{font:12px/1.6 Consolas,monospace;word-break:break-all;color:#385d76}
ul{margin:4px 0;padding-left:19px}label{display:block;font-size:13px}input{margin:4px 0;width:100%;border:1px solid #acbed1;border-radius:6px;padding:9px;font:inherit;min-width:70px}input[type=checkbox]{min-width:0;width:auto}
.fields{display:grid;grid-template-columns:repeat(3,1fr);gap:9px}output{display:block;font-weight:600;margin-top:7px}
@media(max-width:940px){.two{display:block}main,header>div{padding-left:14px;padding-right:14px}.card{padding:15px}.fields{grid-template-columns:1fr}.row{grid-template-columns:75px 1fr}.tag{white-space:normal}.metric{font-size:23px}}
@media print{body{background:white;font-size:10pt}main{padding:0}.card{break-inside:avoid}.buttons{display:none}.two{display:block}.scroll{overflow:visible}td,th{padding:4px;font-size:10pt}header{color:#123;background:white}canvas{height:180px}}
"""


def esc(value):
    return escape(str(value))


def number(n, digits=3):
    if n is None:
        return "—"
    if n == 0:
        return "0"
    shown = f"{n:.{digits}f}".rstrip("0").rstrip(".")
    if shown in ("0","-0"):
        return f"{n:.3g}"
    return shown


def interval(v):
    return f"{number(v[0],5)} ~ {number(v[1],5)}" if v else "不可用"


def _table(heads,rows):
    return '<div class="scroll"><table><thead><tr>'+''.join(f"<th>{h}</th>" for h in heads)+(
        "</tr></thead><tbody>"+''.join(rows)+"</tbody></table></div>")


def _comparison(data):
    limits = data["limits"]
    ob = limits["original"]
    rows = []
    bars = [("原前窗",ob[0],ob[2],"old")]
    for team,board in limits["boards"].items():
        p = board["port"]
        m = p["margins_mm"]
        env = p["envelope_uz_mm"]
        if p["orientation_passed"]:
            bars.append((team+" 版需求",env[0]-limits["required_mm"],env[2]+limits["required_mm"],""))
        state = "" if p["passed"] else ' style="background:#ffefea;color:#992e23"'
        rows.append(f'<tr{state}><td>{team} 版</td><td>{number(board["anchor"][0],5)}</td>'
                    f'<td>{number(m["left"],5)} / {number(m["right"],5)}</td>'
                    f'<td>{number(p["recess_mm"],5)}</td><td>{"符合" if p["orientation_passed"] else "不符"}</td></tr>')
    if data.get("print"):
        v = data["selected"]["window"]
        bars.append(("共用前窗",v[0],v[2],"new"))
    lo,hi = min(s[1] for s in bars)-1,max(s[2] for s in bars)+1
    plot = ''.join(f'<div class="row"><span>{name}</span><div class="track" title="{left:.5f} 至 {right:.5f}">'
                   f'<div class="seg {css}" style="left:{100*(left-lo)/(hi-lo):.4f}%;width:{100*(right-left)/(hi-lo):.4f}%">'
                   '</div></div></div>' for name,left,right,css in bars)
    return (f'<section class="card"><h2>01　原窗的适配情况</h2>{plot}'
            f'<p class="note">统一横轴 {number(lo)} ~ {number(hi)} mm。蓝条含两侧预留，朝向不符时不画需求。</p>'
            '<div class="rule"></div>'+_table(["板","锚点 X","左 / 右余量","凹入","朝向"],rows)+'</section>')


def return_hint(board, label="B"):
    if "height" in board["blockers"]:
        return "先核对上下净距，平移无法解决。"
    if "orientation" in board["blockers"]:
        return "请先核对接口朝向。"
    if board["return_dx"] is None:
        return "当前窗口过窄。"
    moves = []
    for axis,minus,plus in (("x","左","右"),("y","前","后")):
        value = board["return_d"+axis]
        if value is not None and abs(value)>1e-8:
            moves.append(f"{axis.upper()} 向{minus if value<0 else plus} {number(abs(value),5)} mm")
    return f"原窗下 {label} 至少回调 "+"，".join(moves) if moves else f"原窗下 {label} 无需回调。"


def _reverse(data):
    b = data["limits"]["boards"]["B"]
    target = return_hint(b)
    new = data.get("post_constraints",{}).get("B",{})
    heights = data["heights"]
    zones = "".join(f' · {esc(z["id"])} 下方 {number(z["max_height_mm"])} mm' for z in heights["zones"])
    return f"""<section class="card"><h2>02　壳体反推布局</h2>
    <p class="note">原窗允许的 {esc(data['limits']['ref'])} 板上锚点 X</p>
    <div class="metric">{interval(b['anchor_x_range'])} <span>mm</span></div>
    <p>允许的 Y　{interval(b['anchor_y_range'])} mm</p><p>{target}</p>
    <div class="panel">修改后允许的 X　<b>{interval(new.get('anchor_x_range'))}</b></div>
    <div class="rule"></div><p>顶面限高　{number(heights['nominal_lid_limit_mm'])} mm{zones}</p>
    <small>仅限已声明朝向的接口包络。Y 区间按凹入范围计算。移动元件仍需复查板边、邻件与布线。局部限高按投影重叠计算。</small></section>"""


def _choices(data):
    rows = []
    for key,p in data["limits"]["solutions"].items():
        w = p["window"]
        seg = "—" if not w else interval((w[0],w[2]))
        result = "端口可行" if p["feasible"] else esc("；".join(p["reasons"]))
        chosen = data["lock"]==key
        cls = "chosen" if chosen else ""
        rows.append(f'<tr class="{cls}"><td>{esc(p["name"])}{" · 已选" if chosen else ""}</td>'
                    f'<td>{seg}</td><td>{number(p["width_mm"]) if p["feasible"] else "—"}</td>'
                    f'<td>{number(p["center_shift_mm"])}</td><td class="wrap">{result}</td></tr>')
    s = data["limits"]
    return (f'<section class="card"><h2>03　两版板反求共用前窗</h2>'
            f'<p class="note">基础净距 {number(s["base_mm"])} + 每侧附加预留 {number(s["reserve_mm"])} = {number(s["required_mm"])} mm'
            f'　·　最小留边 {number(s["edge_mm"])} mm　·　宽度上限 {number(s["max_width_mm"])}　·　高度与基准不变</p>'
            +_table(["设计限制","窗口 X 范围","宽度","中心偏移","仅前窗判断"],rows)+
            '<small>宽度和位置按 0.01 mm 网格向外取整。是否可出试件还取决于版本、定位孔、板框、高度和障碍复核。</small></section>')


def _reviews(data):
    rows = []
    states = {"pass":"通过","blocked":"拦截","incomplete":"资料不足","fail":"不通过","not-configured":"未配置"}
    def flag(state):
        return (f'<td style="color:#087155">{states[state]}</td>' if state=="pass"
                else f'<td style="color:#a93129;font-weight:700">{states.get(state,"需复核")}</td>')

    states["confirmed-none"] = "已声明无"
    critical = []
    phases = dict(data["review"])
    if data.get("candidate_review"):
        phases["candidate"] = data["candidate_review"]
    for phase,boards in phases.items():
        for label,reply in boards.items():
            tag = ("修改前" if phase=="before" else "修改后")+" · "+label
            link = (f'仅试算 · {label}' if phase=="candidate" else
                    f'<a href="{phase}-{label}/检查报告.html">{tag} ↗</a>')
            rows.append(f'<tr><td>{link}</td>'
                        f'<td>{reply["holes_ok"]} / 4</td><td>{"通过" if reply["outline"] else "越界"}</td>'
                        f'<td>{reply["heights_ok"]}</td>{flag(reply["local"])}'
                        f'{flag(reply["port"])}{flag(reply.get("joint_status",reply["status"]))}</tr>')
            metric = reply.get("critical_pair")
            if metric:
                title = metric["obstacle_id"]+" × "+metric["ref"]
                badge = "　两版均有此风险" if metric["same_class_both"] and metric["status"]=="fail" else ""
                critical.append(f'<tr><td>{tag if phase!="candidate" else "仅试算 · "+label}</td>'
                                f'<td>{esc(title)}</td><td>{esc(measure_text(metric,number)+badge)}</td>'
                                f'<td>{esc(limit_text(metric,number))}</td></tr>')
    detail = ('<h3>每版重点复核的局部包络</h3>'+_table(
        ["阶段","障碍 × 对象","净距或重叠","保持元件位置时的局部约束"],critical)+
        '<small>优先显示一组干涉或余量最小的包络。底面限值基于声明的 Z 区间和净距。调整后仍需重新校核其他部位。</small>'
        if critical else '<p class="note">局部障碍按所提供的资料标注。请核对无障碍声明或补齐几何。</p>')
    return '<section class="card"><h2>04　逐板复查</h2>'+_table(
        ["打开明细","通过孔数","板框","通过高度数","局部障碍","端口","共壳复核"],rows)+detail+'</section>'



def _changes(data):
    changes = data["changes"]
    result = []
    for item in changes["changed"]:
        pins = "、".join(esc(k) for k in item["moved_pins"]) or "无"
        result.append(f'<b>{esc(item["ref"])}</b>　ΔX {number(item["dx_mm"],5)} mm　'
                      f'ΔY {number(item["dy_mm"],5)} mm　Δ角 {number(item["angle_deg"])}°　移动引脚 {pins}')
    text = "<br>".join(result) or "未检测到可比较的位姿变化"
    outline = "未变" if changes["outline_kept"] else "需复查"
    pins = "对应一致" if changes["pins_preserved"] else "需复查"
    return (f'<p>{text}</p><p class="note">板框{outline}　·　{changes["mounts_kept"]} 个安装孔位置保留　·　'
            f'{changes["unchanged_parts"]} / {changes["part_count"]} 个元件位姿未变　·　'
            f'{changes["pin_count"]} 个引脚{pins}。不含铜线及电气检查。</p>')


def _measurement(data):
    h1 = data["print"]["datum_holes_mm"][0][0]
    sides = data["selected"]["window"]
    readings = [number(sides[i]-h1,5) for i in (0,2)]
    limits = data["limits"]
    ports = [row["port"]["envelope_uz_mm"] for row in limits["boards"].values()]
    # Use the same coordinates as the nominal projected geometry. Values shown are instructions only.
    bounds = [[port[i]-h1 for i in (0,2)] for port in ports]
    return f"""<div class="rule"></div><h3>试打后核对左右余量</h3>
    <p class="note">从前排左孔心沿 +X 量至开口左右边，名义值为 {readings[0]} 和 {readings[1]} mm。
    先确认两孔定位、支承和方向。误差按每侧最不利累计值填写，包含定位、安装和测量偏差。</p>
    <div class="fields"><label>到左边 / mm<input id="ml" type="number" step="any"></label>
    <label>到右边 / mm<input id="mr" type="number" step="any"></label>
    <label>每侧误差 / mm<input id="me" type="number" min="0" step="any"></label></div>
    <output id="measured" aria-live="polite"></output>
    <small>只复算水平方向，使用名义端子投影。输入仅在本页临时使用，不改变设计结论。</small>
    <script>const nominal={bounds},thresholds={[limits["base_mm"],limits["required_mm"]]},
    couponLimits={[data["print"]["origin_mm"][0]-h1,data["print"]["origin_mm"][0]+data["print"]["print_size_mm"][0]-h1]};</script>"""+MEASURE


MEASURE = r"""<script>
(()=>{
const boxes=['ml','mr','me'].map(i=>document.getElementById(i)),out=document.getElementById('measured');
function read(){
 const [l,r,e]=boxes.map(t=>t.valueAsNumber);
 if(![l,r,e].every(Number.isFinite)){out.textContent='等待三项实测输入';return}
 if(r<=l || e<0){out.textContent='右边读数须大于左边，误差须为非负数。';return}
 if(l<=couponLimits[0]||r>=couponLimits[1]){out.textContent='读数超出试件名义外廓，请核对前排左孔基准、方向及单位。';return}
 const checks=nominal.map(([u,v])=>Math.min(u-l-e,r-v-e));
 const low=Math.min(...checks);
 const label=low+1e-9<thresholds[0]?'低于基础净距':low+1e-9<thresholds[1]?'满足基础，附加预留不足':'满足所选水平净距';
 const fmt=x=>Math.abs(x)<.00005&&x!==0?x.toExponential(3):x.toFixed(4);
 out.textContent='A 最小 '+fmt(checks[0])+' mm　B 最小 '+fmt(checks[1])+' mm　·　'+label;
}
boxes.forEach(t=>t.addEventListener('input',read));read();
})();</script>"""


def _trial(data,directory):
    part = data["print"]
    width = " × ".join(number(x) for x in part["print_size_mm"])
    origin = "，".join(number(x) for x in part["origin_mm"])
    window = part["measured_window_mm"]
    holes = part["datum_holes_mm"]
    info = data["trial"]
    sides = {"left":"左","right":"右","top":"上","bottom":"下"}
    critical = "　·　".join(f'{k} 版靠{ sides[v["side"]] }边 {number(v["margin_mm"],5)} mm'
                          for k,v in info["critical"].items())
    return f"""<section class="card"><h2>05　局部试件　·　未实物试装</h2>
    <div class="two"><div>{mesh_view(directory)}</div><div>
    <p class="note">同一前窗，保留两个定位孔</p><div class="metric">{width} <span>mm</span></div>
    <p><b>最小余量　{critical}</b></p>
    <p>试件原点在壳体坐标 ({origin})，轴向不变。</p>
    <p>前壁厚 {number(part["wall_mm"])} mm　底厚 {number(part["floor_mm"])} mm</p>
    <p>两孔中心距 {number(holes[1][0]-holes[0][0])} mm　孔径约 {number(part["diameters_mm"][0])} mm</p>
    <p>回读窗宽 {number(window[2]-window[0])} mm　窗高 {number(window[3]-window[1])} mm</p>
    <p class="note">最大数字回读偏差 {part["max_deviation_mm"]:.8f} mm，未包含打印或装配误差。</p>
    <p>几何体积 {info["coupon_mm3"]/1000:.2f} / {info["tray_mm3"]/1000:.2f} cm³，约占下壳 {info["fraction"]:.1%}。</p>
    <p class="note">仅比较模型实体体积，实际耗材和工时需由切片和试打核实。</p>
    <div class="panel">两版板分别定位。支柱高 {number(info["standoff_mm"])} mm，后方另加等高支撑，避免悬臂压紧。
    试件仅覆盖前排孔与前壁，不能代替整壳、上盖、工具及线缆试装。</div></div></div>
    <nav class="links"><a href="front-coupon.stl" download>局部试件 STL</a><a href="revised-tray.stl" download>改版下壳 STL</a>
    <a href="layout-reference.dxf" download>板坐标参考 DXF</a><a href="revised-front.dxf" download>前窗 DXF</a>
    <a href="revised-assembly.json" download>改版装配条件</a></nav>{projection(data,number)}{_measurement(data)}</section>"""


def render(data,directory):
    accepted = data["status"]=="pass"
    selected = data["selected"]
    headline = "两版通过复核" if accepted else "已拦截出件"
    desc = (f'窗口宽 {number(selected["width_mm"])} mm　·　中心偏移 {number(selected["center_shift_mm"])} mm' if accepted
            else "请先处理以下限制")
    problems = "" if accepted else '<ul>'+''.join('<li>'+esc(line)+'</li>' for line in data["reasons"])+'</ul>'
    trial = _trial(data,directory) if accepted else ""
    inputs = "".join(f'<div class="stamp">{esc(key)}　{esc(v["sha256"])}</div>' for key,v in data["boards"].items())
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
    <title>两版板共用前窗 · 板壳校核</title><style>{STYLE}{PROJECTION_STYLE}</style><body>
    <header><div class="bar"><b>钣金协同工作台　/　板壳校核</b><span>设计评审　v{esc(data["version"])}　·　毫米</span></div></header>
    <main><div class="hero"><div class="bar"><h1>两版板共用前窗　·　{esc(selected["name"])}</h1>
    <span class="tag {'' if accepted else 'bad'}">{headline}</span></div>{_changes(data)}
    <div class="panel"><b>{desc}</b>{problems}</div></div>
    <div class="two">{_comparison(data)}{_reverse(data)}</div>{_choices(data)}{_reviews(data)}{trial}
    <footer><a href="review.json">查看计算记录与文件校验值</a><p class="note">同基准静态投影与已声明几何，未实物试装。
    数字显示经过取舍，详细结果以计算记录为准。下列值依次为原生工程与原壳的 SHA-256。</p>
    {inputs}<div class="stamp">壳　{esc(data["shell_sha256"])}</div></footer></main></body></html>"""
