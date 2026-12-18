"""An offline sheet. Only static markup, no external resources or local paths."""
from html import escape

from .bench_fit import ACTIONS, RESULTS, HEAD, NAMES
from .bench_geometry import FIELDS, STEPS
from .bench_record import entry, rows, label, mm, STATE, impact


def table(headers, lines, kind=""):
    def row(cells, tag):
        bad = (kind == "steps" and cells[-1] == "受阻") or (kind == "issues" and cells[0] == "需改")
        markup = '<tr class="bad">' if bad else "<tr>"
        for key, value in zip(headers, cells):
            caption = f' data-field="{escape(key)}"' if tag == "td" else ""
            markup += f'<{tag}{caption}>{escape(str(value))}</{tag}>'
        return markup+"</tr>"
    return (f'<table class="{kind}"><thead>'+row(headers, "th")+"</thead><tbody>"+
            "".join(row(cells, "td") for cells in lines)+"</tbody></table>")


def recommendation(s):
    if not s:
        return ""
    field = "横筋左边 X" if s["key"] == "rib_x" else "直退行程"
    return f'{field} 试调至 {s["value"]:.2f} mm（{s["delta"]:+.2f}）'


def render(doc):
    r, form = doc["result"], doc["form"]
    cfg = r["settings"]
    out = ["""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>双板共壳 · 装配复核</title><style>
*{box-sizing:border-box}body{max-width:1100px;margin:auto;padding:24px;color:#172635;
font:14px/1.6 'Segoe UI','Microsoft YaHei UI',sans-serif}h1{font-size:24px;margin:4px 0}
h2{font-size:17px;margin:22px 0 8px}p{margin:6px 0}small{color:#526477;overflow-wrap:anywhere}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:6px 8px;text-align:left;border-bottom:1px solid #d6dde7;overflow-wrap:anywhere}
th{background:#eef2f7}tr{break-inside:avoid}b{color:#155fba}h2{break-after:avoid}
tr.bad{color:#aa2923;background:#fff5f3}tr.bad td:last-child{font-weight:600}
.steps :is(td,th):nth-child(n+5):nth-child(-n+7),.reads :is(td,th):not(:first-child){
text-align:right;white-space:nowrap;font-family:Consolas,'Segoe UI',monospace}
.steps td:first-child,.steps td:last-child,.issues td:first-child{white-space:nowrap}
p{overflow-wrap:anywhere}
@page{size:A4;margin:12mm}@media print{body{padding:0;font-size:10pt}th,td{padding:3px 5px}
.next{break-before:page}h2{margin:12px 0 4px}}
@media screen and (max-width:700px){body{padding:12px;font-size:13px}h1{font-size:21px}
th,td{padding:5px 3px}.steps,.steps tbody,.issues,.issues tbody{display:block}
.steps thead,.issues thead{display:none}
.steps tr,.issues tr{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));
padding:9px 6px;border-bottom:1px solid #cad5e1;align-items:start}
.steps td,.issues td{border:0;padding:1px 3px}
.steps td:first-child{grid-column:1;grid-row:1;font-weight:600}
.steps td:first-child:after{content:" 版"}
.steps td:nth-child(2){grid-column:2;grid-row:1;text-align:center;font-weight:600}
.steps td:last-child{grid-column:3;grid-row:1;text-align:right}
.steps td:nth-child(3){grid-column:1/3}
.steps td:nth-child(4){text-align:right}
.steps td:nth-child(n+5):nth-child(-n+7):before{content:attr(data-field);display:block;font:12px/1.5 'Microsoft YaHei',sans-serif;color:#526477}
.issues td:nth-child(2){grid-column:2/4;font-weight:600}
.issues td:nth-child(n+3){grid-column:1/4}
.issues td:nth-child(4):before{content:"下一步：";color:#526477}
.reads{font-size:12px}.reads th,.reads td{padding:4px 1px}}
</style><body>""",
           f'<small>钣金协同工作台　/　板壳校核 {doc["version"]}　　单位 mm</small>',
           f'<h1>双板共壳 · 操作路径　{STATE[r["status"]]}</h1>',
           f'<p>排布静态：{"存在冲突" if not r["mechanical"] else "当前排布满足" if r["has_plan"] else "未带入额外排布"}'
           f'　｜　前窗要求 ≥ {mm(r["required"])}　｜　操作要求 ≥ {mm(cfg["gap"])}'
           f'　｜　{"已核尺寸" if cfg["confirmed"] else "示例或待核尺寸"}</p>',
           ]
    if r["issues"]:
        bad = sum(i["level"] == "需改" for i in r["issues"])
        out.append(f'<p>原设计工程：需改 {bad}　待核 {len(r["issues"])-bad}。详见末页，操作结论不代表整机通过。</p>')
    out.extend(["<h2>改版影响</h2>", table(["项目", "A 版", "B 版", "处理 / 窗宽 × 高"], impact(r))])
    if doc["suggestion"]:
        out.append("<p><b>试算：</b>"+recommendation(doc["suggestion"])+"。两版已复算，未改动模型。</p>")
    out.append("<h2>操作路径与最小净距</h2><section>")
    checks = []
    for key in rows(r):
        for k, b in r["boards"].items():
            s = entry(b, key)
            checks.append([k, label(key), s["part"], s["object"], mm(s["clearance"]), mm(s["required"]),
                           mm(s["margin"]), STATE[s["status"]]])
    out.append(table(["版", "工序", "位置", "限制对象", "净距", "要求", "差额", "判定"], checks, "steps"))
    out.append("</section><p>负差额为不足量。负净距表示包络重叠；顶盖未拆表示通道封闭。"
               "仅计算直线进线、竖直工具和先升后横移；不含弯线、手部姿态或扭矩验证。</p>")
    out.append('<h2 class="next">装配条件</h2>')
    values = [(title, f"{cfg[k]:g}") for k, title, *_ in FIELDS if cfg["rib"] or not k.startswith("rib_")]
    out.append(table(["尺寸", "值", "尺寸", "值"], [(*a, *b) for a,b in zip(values[::2], (values+[("", "")])[1::2])]))
    removed = "、".join(r["removed"]) or "无"
    out.append(f'<p>{"已开盖" if cfg["lid_open"] else "未开盖"}；随盖移除：{escape(removed)}。'
               f'{"固定附加横筋至腔顶" if cfg["rib"] else "无附加横筋"}。前窗试件仅供局部验证，不含工装和附加横筋。</p>')
    out.append("<h2>实测记录</h2>")
    out.append("<p>"+"　".join(n+"："+escape(form[k] or "未填") for k,n in zip(HEAD, NAMES))+"</p>")
    for k, e in form["boards"].items():
        f = doc["observations"][k]
        span = f'{mm(f["low"])} 至 {mm(f["high"])}' if "low" in f else f["reason"]
        out.append(f'<p><b>{k} 版　{f["state"]}</b>　{span}　E：{escape(e["error"] or "未填")}　'
                   f'{"定位已确认" if e["seated"] else "定位待核"}</p>')
        out.append(table(["次", "左", "右", "下", "上", "最小"],
                         [[n, *row, mm(m) if m is not None else "—"]
                          for n,(row,m) in enumerate(zip(e["readings"], f["minima"]),1)], "reads"))
        out.append("<p>"+f["trial"]+"　"+"　".join(STEPS[a]+"："+RESULTS[e["actions"][a]] for a in ACTIONS)
                   +"　"+escape(e["note"])+"</p>")
    if r["issues"]:
        out.append('<h2 class="next">原设计工程 · 未关闭问题</h2>')
        out.append(table(["分类", "对象", "依据", "下一步"],
                         [[i["level"], i["title"], i["basis"], i["action"]] for i in r["issues"]], "issues"))
    out.append(f'<small>试件 SHA-256　{r["trial_sha256"]}<br>工单校验　{doc["checksum"]}</small></body></html>')
    return "\n".join(out)
