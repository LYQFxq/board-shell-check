"""Portable, interactive engineering sheet; no external fetches or absolute paths."""
import base64
import json
import sys
from array import array
from .curve_fit import STATES
from .curve_graphics import DRAW
from .curve_controls import CONTROLS


def offline(study):
    xyz = array("f",(v for tri in study.mesh["triangles_mm"] for p in tri for v in p))
    if sys.byteorder != "little":
        xyz.byteswap()
    payload = json.dumps(dict(study.report,labels=STATES), ensure_ascii=False,
                         allow_nan=False, separators=(",",":")).replace("<","\\u003c")
    return PAGE + '<script id="data" type="application/json">'+payload+'</script><script>\n' + (
        "const vertices='"+base64.b64encode(xyz.tobytes()).decode("ascii")+"';\n"+DRAW+CONTROLS+
        '</script></body></html>')


PAGE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';script-src 'unsafe-inline';connect-src 'none';base-uri 'none'">
<title>曲面试装 · 钣金协同工作台</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#eff3f7;color:#182f44;font:14px/1.55 'Microsoft YaHei UI',sans-serif}
button,select,input{font:inherit;color:inherit}button,select{border:1px solid #c7d4df;border-radius:6px;padding:7px 12px;background:white;cursor:pointer}
button:hover{border-color:#168887}button.active{background:#143c58;color:#fff;border-color:#143c58}
header{background:#102c42;color:#e6f1fa;padding:14px max(3vw,18px);display:flex;gap:16px;align-items:center}
header strong{font-size:17px}header span{color:#c2d3e0}header small{margin-left:auto;color:#9de1d8}
main{max-width:1740px;padding:22px 3vw 14px;margin:auto}h1,h2,p{margin:0}h1{font-size:25px;letter-spacing:.5px}h2{font-size:17px}
.heading,.tools,.tags,.focus,#metrics{display:flex;align-items:center;gap:9px;flex-wrap:wrap}
.heading{justify-content:space-between;margin-bottom:18px}.sub{color:#546b7c;margin-top:5px;overflow-wrap:anywhere}
.tags span{border:1px solid #d7e0e8;background:#fff;padding:8px 13px;border-radius:7px}.tags b{font:600 21px/1.2 'Segoe UI';padding-left:8px}
.hit,.inside{--tone:#bd353e;--tint:#ffebee}.tight,.touch,.outside,.unknown{--tone:#985700;--tint:#fff2d6}
.clear{--tone:#097765;--tint:#e0f5ee}.tags span,.pill,.state{color:var(--tone)}
.grid{display:grid;grid-template-columns:clamp(330px,27vw,438px) minmax(0,1fr);gap:16px}
.panel{border:1px solid #d3dfe7;border-radius:11px;background:#fff;overflow:hidden;min-width:0}
.bar{padding:14px 16px;border-bottom:1px solid #dbe4ec;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
#list{overflow:auto;max-height:clamp(365px,59vh,780px);scrollbar-width:thin}
.col,.unit{display:grid;grid-template-columns:minmax(92px,1fr) 86px 73px;column-gap:4px;align-items:center;text-align:left}
.col{color:#5f7486;background:#f5f8fa;font-size:12px;padding:9px 15px 9px 20px}.col span:last-child,.unit>span:last-child{text-align:right;font-variant-numeric:tabular-nums}
.unit{border:0;border-bottom:1px solid #e9eff3;border-left:4px solid transparent;border-radius:0;width:100%;padding:11px 15px;transition:background-color .13s ease,border-color .13s ease}
.unit:hover{background:#f5f9fa}.unit[aria-pressed=true]{border-left-color:var(--tone);background:var(--tint)}
.ref{overflow-wrap:anywhere;font-weight:600}.mark{font-size:12px;border-radius:4px;background:#e7eef6;padding:2px 5px;margin-right:8px;color:#29465b}
.pill{font-size:13px}.summary{padding:12px 16px;border-top:1px solid #e5edf1;color:#586f80;font-size:13px}
.stage{position:relative;isolation:isolate;background-color:#f6f9fb;background-image:linear-gradient(#8faec120 1px,transparent 1px),linear-gradient(90deg,#8faec120 1px,transparent 1px);background-size:32px 32px;height:clamp(335px,49vh,690px)}
.stage canvas{position:absolute;width:100%;height:100%;inset:0;touch-action:none}
#ink{cursor:grab}#ink:active{cursor:grabbing}
.chip{position:absolute;pointer-events:none;top:13px;left:15px;background:#fffE;color:#28485d;border:1px solid #d3e1e8;padding:5px 11px;border-radius:6px;font-size:13px}
.legend{position:absolute;pointer-events:none;bottom:10px;right:15px;font-size:12px;color:#546b7e;background:#ffffffde;border-radius:6px;padding:4px 8px}
.focus{border-top:1px solid #dae6ec;padding:12px 16px;justify-content:space-between}.title{font-weight:700;font-size:16px;overflow-wrap:anywhere}
.state{font-size:14px;padding-left:10px}#metrics{gap:20px;align-items:baseline}
#metrics span{font-size:12px;color:#576f83}#metrics b{font:600 18px 'Segoe UI';display:block;color:#18374b;font-variant-numeric:tabular-nums}
#detail{margin:0 16px 14px;color:#52687b;overflow-wrap:anywhere}
footer{margin-top:14px;color:#536c7e;font-size:13px}footer summary{cursor:pointer;font-weight:600;color:#254461}
#sources{overflow-wrap:anywhere}#notes{margin:7px 0;padding-left:18px}.toggler{display:flex;gap:5px;align-items:center;cursor:pointer}
input{accent-color:#087770}.tools button{font-size:13px;padding:6px 10px}
@media(max-width:980px){.grid{grid-template-columns:1fr}.viewer{grid-row:1}#list{max-height:320px}.stage{height:44vh}.tags span{padding:5px 9px}.sub{font-size:12px}header small{display:none}.heading{gap:10px}}
@media(max-width:570px){main{padding:10px}.bar,.focus{padding:10px}.stage{height:320px}h1{font-size:20px}header{padding:12px}#metrics{gap:14px}.tools{gap:4px}.tools button{padding:6px 7px}.legend{font-size:11px}}
@media(prefers-reduced-motion:reduce){.unit{transition:none}}
@media print{.stage{height:420px}#list{max-height:none;overflow:visible}.unit{break-inside:avoid}.tools,.toggler{display:none}.grid{display:block}.panel{margin-bottom:10px}}
</style></head>
<body><header><strong>钣金协同工作台</strong><span>板壳校核　/　曲面试装</span><small>本地离线评审 · 单壳静态包络</small></header>
<main><div class="heading"><div><h1 id="name"></h1><p class="sub" id="subtitle"></p></div><div class="tags" id="tabs"></div></div>
<div class="grid"><aside class="panel"><div class="bar"><h2>检查对象</h2><label class="toggler"><input type="checkbox" id="only">仅需处理</label></div>
<div class="col"><span>版次 / 位号</span><span>判断</span><span>余量 mm</span></div><div id="list"></div>
<p class="summary">点击一行定位。余量为 XYZ 三轴同时向两侧扩张至接触的单侧增量。异形板保留外缘凹口，内孔未扣除。</p>
</aside><section class="panel viewer"><div class="bar"><h2 id="viewtitle">内壁定位</h2>
<div class="tools"><button id="solid">整壳</button><button id="cut" class="active">剖开</button><button id="line">正剖面</button>
<select id="axis" aria-label="剖切方向"><option value="1">XZ 正视</option><option value="0">YZ 侧视</option><option value="2">XY 俯视</option></select>
<button id="near">放大此处</button><button id="reset">复位</button></div></div>
<div class="stage" id="stage"><canvas id="gl"></canvas><canvas id="ink"></canvas>
<div class="chip" id="chip"></div><div class="legend" id="legend"></div></div>
<div class="focus"><div class="title" id="focus"></div><div id="metrics"></div></div><div id="detail"></div></section>
</div><footer><strong>仅覆盖当前模型、基准和包络。实物打印与装配待验证。</strong>
<details><summary>查看输入依据、计算范围与限制</summary><ul id="notes"></ul><p id="sources"></p></details></footer></main>"""
