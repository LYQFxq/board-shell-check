"""Read-only v0.2 JSON/HTML/SVG verification; standard library, no EDA calls.

--self-test uses clearly marked analytical fixtures under work/, never the
native evidence output. Normal mode only writes the sanitized verification
summary, and confirms that all inspected report bytes remain unchanged.
"""
from __future__ import annotations
import argparse
from copy import deepcopy
from datetime import datetime
import hashlib
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from board_shell.core import check_geometry, transform_point


class VerificationError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise VerificationError(message)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def near(actual, expected, label, tolerance=1e-8):
    try:
        a, b = float(actual), float(expected)
    except (TypeError, ValueError):
        raise VerificationError(label + "不是有效数字") from None
    require(math.isfinite(a) and math.isfinite(b) and abs(a-b) <= tolerance, label + "数值不一致")


def fmt(value, places=3):
    return "—" if value is None else f"{float(value):.{places}f}"


def state(value):
    return {"pass":"检查通过", "fail":"发现装配偏差", "incomplete":"信息不完整，无法判定通过"}.get(value, value)


ABSOLUTE = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z]:[\\/]|\\\\[^\\\s]+[\\/]|file:/{1,3}|/(?:Users|home|tmp|mnt|private)/)", re.I)


class Parsed(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.svgs, self.tables, self.paragraphs, self.pres = [], [], [], []
        self.current_svg = self.current_table = self.current_row = None
        self.cell = self.svg_text = self.paragraph = self.pre = None
        self.status_text, self.status_depth = "", 0
        self.all_text, self.problems = [], []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {"script", "iframe", "object", "embed", "base", "link", "img"}:
            self.problems.append("存在非预期的主动内容或外部资源标签")
        for key, value in attrs.items():
            if key.startswith("on"):
                self.problems.append("存在事件处理代码")
            if key in {"src", "href", "xlink:href", "srcset", "action"} and value and not value.startswith("#"):
                self.problems.append("存在非内联资源引用")
            if value and ABSOLUTE.search(value):
                self.problems.append("属性包含本机绝对路径")
        if tag == "svg":
            require(self.current_svg is None, "报告含嵌套SVG")
            self.current_svg = {"attrs":attrs, "shapes":{n:[] for n in ("polygon","circle","line","rect","text")}}
            self.svgs.append(self.current_svg)
        elif self.current_svg and tag in self.current_svg["shapes"]:
            item = {"attrs":attrs, "text":""}
            self.current_svg["shapes"][tag].append(item)
            if tag == "text":
                self.svg_text = item
        if tag == "table":
            require(self.current_table is None, "报告含嵌套表格")
            self.current_table = []; self.tables.append(self.current_table)
        if self.current_table is not None and tag == "tr":
            self.current_row = []
        if self.current_table is not None and tag in {"th","td"}:
            self.cell = ""
        if tag == "p": self.paragraph = ""
        if tag == "pre": self.pre = ""
        if "status" in attrs.get("class", "").split(): self.status_depth = 1
        elif self.status_depth: self.status_depth += 1

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs); self.handle_endtag(tag)

    def handle_data(self, data):
        self.all_text.append(data)
        if self.cell is not None: self.cell += data
        if self.svg_text is not None: self.svg_text["text"] += data
        if self.paragraph is not None: self.paragraph += data
        if self.pre is not None: self.pre += data
        if self.status_depth: self.status_text += data
        if re.search(r"@import\b|url\(\s*['\"]?(?:https?:|file:|//|[A-Za-z]:[\\/])", data, re.I):
            self.problems.append("CSS引用外部资源")

    def handle_endtag(self, tag):
        if tag == "text": self.svg_text = None
        if tag == "svg": self.current_svg = None
        if tag in {"th","td"} and self.cell is not None:
            self.current_row.append(self.cell.strip()); self.cell = None
        if tag == "tr" and self.current_row is not None:
            self.current_table.append(self.current_row); self.current_row = None
        if tag == "table": self.current_table = None
        if tag == "p" and self.paragraph is not None:
            self.paragraphs.append(self.paragraph.strip()); self.paragraph = None
        if tag == "pre" and self.pre is not None:
            self.pres.append(self.pre); self.pre = None
        if self.status_depth: self.status_depth -= 1


def expected_tables(result):
    holes = [["孔","PCB X","PCB Y","底板 X","底板 Y","ΔX","ΔY","距离","PCB Ø","底板 Ø","判定"]]
    for row in result["rows"]:
        holes.append([str(row.get("name",row.get("pcb_id",""))),
                      *[f'{row[k]:.4f}' for k in ("pcb_x","pcb_y","panel_x","panel_y")],
                      *[f'{row[k]:+.4f}' for k in ("dx","dy")], f'{row["distance"]:.4f}',
                      f'{row["pcb_diameter"]:.3f}',f'{row["panel_diameter"]:.3f}',"通过" if row["passed"] else "超差"])
    if not result.get("assembly"):
        return [holes]
    assembly = result["assembly"]
    heights = [["位号","面","安装包络高","Z最低","Z最高","实际净距","所需净距","碰撞量","判定 / 缺项"]]
    ports = [["接口","侧板","左余量","右余量","下余量","上余量","凹入深度","朝向","判定 / 缺项"]]
    sources = [["对象","尺寸依据","说明"]]
    for row in assembly.get("height_rows", []):
        missing = " · " + ", ".join(row["missing"]) if row.get("missing") else ""
        heights.append([str(row.get("ref","—")),str(row.get("side","—")),
                        *[fmt(row.get(k)) for k in ("max_height_mm","z_min_mm","z_max_mm","clearance_mm","required_clearance_mm","actual_collision_mm")],
                        state(row["status"]) + missing])
    for row in assembly.get("port_rows", []):
        missing = " · " + ", ".join(row["missing"]) if row.get("missing") else ""
        orientation = "通过" if row.get("orientation_passed") else "—" if row["status"]=="incomplete" else "不符"
        ports.append([str(row.get("ref",row.get("id","—"))),str(row.get("wall_id","—")),
                      *[fmt(row.get("margins_mm",{}).get(k)) for k in ("left","right","bottom","top")],
                      fmt(row.get("recess_mm")),orientation,state(row["status"])+missing])
    for row in assembly.get("height_rows", []) + assembly.get("port_rows", []):
        source = row.get("source")
        sources.append([str(row.get("ref",row.get("id","—"))),
                        str(source.get("title","未提供")) if isinstance(source,dict) else "未提供",
                        str(source.get("notes","")) if isinstance(source,dict) else ""])
    return [holes,heights,ports,sources]


def shapes(svg, kind):
    return [s["attrs"] for s in svg["shapes"][kind]]


def viewbox(svg, expected, label):
    values = svg["attrs"].get("viewbox", "").replace(","," ").split()
    require(len(values)==4, label+"viewBox缺失")
    for a,b in zip(values,expected): near(a,b,label+"viewBox")


def verify_overlay(svg, report):
    pcb,panel,config,result = (report[k] for k in ("pcb","panel","config","result"))
    area = next(a for a in panel["areas"] if a["id"]==config["area_id"])
    outline = [transform_point(p,config) for p in pcb["outline"]]
    polygons = shapes(svg,"polygon")
    require(len(polygons)==2,"二维叠图轮廓数量错误")
    require(not shapes(svg,"rect"),"二维叠图含多余矩形")
    for actual, expected in zip(polygons,[area["points"],outline]):
        points = [p.split(",") for p in actual.get("points","").split()]
        require(len(points)==len(expected),"二维叠图顶点数量错误")
        for p,q in zip(points,expected):
            require(len(p)==2,"二维叠图顶点格式错误")
            near(p[0],q[0],"二维叠图X",1e-5);near(p[1],-q[1],"二维叠图Y",1e-5)
    circles = shapes(svg,"circle")
    require(len(circles)==len(panel["holes"])+len(result["rows"]),"二维叠图圆孔数量错误")
    expected_circles = [(h["x"],-h["y"],h["diameter"]/2,"#808890") for h in panel["holes"]]
    expected_circles += [(r["pcb_x"],-r["pcb_y"],r["pcb_diameter"]/2,"#276b99" if r["passed"] else "#c5303b") for r in result["rows"]]
    for actual, expected in zip(circles,expected_circles):
        for attr,value in zip(("cx","cy","r"),expected[:3]):near(actual.get(attr),value,"二维叠图孔 "+attr)
        require(actual.get("stroke")==expected[3],"二维叠图孔判定颜色错误")
    lines = shapes(svg,"line")
    require(len(lines)==len(result["rows"]),"二维叠图偏差线数量错误")
    for actual,row in zip(lines,result["rows"]):
        for attr,value in zip(("x1","y1","x2","y2"),(row["panel_x"],-row["panel_y"],row["pcb_x"],-row["pcb_y"])):
            near(actual.get(attr),value,"二维叠图偏差线 "+attr)
        require(actual.get("stroke") in {"#276b99" if row["passed"] else "#c5303b"},"偏差线判定颜色错误")
    require([t["text"] for t in svg["shapes"]["text"]]==[r["name"] for r in result["rows"]],"二维叠图孔标签错误")
    pts=outline+area["points"]+[[h["x"],h["y"]] for h in panel["holes"]]
    xs,ys=[p[0] for p in pts],[p[1] for p in pts]
    viewbox(svg,[min(xs)-5,-max(ys)-5,max(xs)-min(xs)+10,max(ys)-min(ys)+10],"二维叠图")


def verify_height(svg, assembly):
    # An incomplete row must have no synthetic zero-height rectangle or label.
    valid=[r for r in assembly.get("height_rows",[]) if r.get("status")!="incomplete" and all(k in r for k in ("z_min_mm","z_max_mm"))]
    require(len(shapes(svg,"rect"))==len(valid),"高度图包含缺失元件假包络或漏画已知包络")
    require(not shapes(svg,"polygon") and not shapes(svg,"circle"),"高度图有非预期几何")
    stack=assembly["stack"]
    values=[stack["base_z_mm"],stack["lid_inner_z_mm"]]+[r[k] for r in valid for k in ("z_min_mm","z_max_mm")]
    z0,z1=min(values)-3,max(values)+4
    width=max(80,len(valid)*10+12)
    viewbox(svg,[0,-z1,width,z1-z0],"高度图")
    lines=shapes(svg,"line");require(len(lines)==3,"高度图基准线数量错误")
    labels=[]
    for line,key,label in zip(lines,("base_z_mm","pcb_top_z_mm","lid_inner_z_mm"),("底板","PCB顶面","盖板内面")):
        for attr,value in (("x1",1),("x2",width-1),("y1",-stack[key]),("y2",-stack[key])):
            near(line.get(attr),value,"高度图基准线 "+key+" "+attr)
        labels.append(f'{label} Z={stack[key]:.2f}')
    for index,(rect,row) in enumerate(zip(shapes(svg,"rect"),valid)):
        for attr,value in (("x",8+index*10),("y",-row["z_max_mm"]),("width",6),("height",row["z_max_mm"]-row["z_min_mm"])):
            near(rect.get(attr),value,"高度图包络 "+attr)
        require(rect.get("stroke")==("#2d7a56" if row["passed"] else "#bd3038"),"高度图包络判定颜色错误")
        labels.append(row["ref"])
    require([t["text"] for t in svg["shapes"]["text"]]==labels,"高度图标签与已知行不一致")
    return len(valid)


def verify_port(svg, row):
    require(row["status"]!="incomplete","未完整接口被绘成假图")
    rects=shapes(svg,"rect");require(len(rects)==2,"接口图应有开口和包络两个矩形")
    require(not shapes(svg,"polygon") and not shapes(svg,"circle") and not shapes(svg,"line"),"接口图含多余几何")
    for actual,box,color in zip(rects,(row["opening_uz_mm"],row["envelope_uz_mm"]),("#808890","#276b99" if row["passed"] else "#bd3038")):
        for attr,value in (("x",box[0]),("y",-box[3]),("width",box[2]-box[0]),("height",box[3]-box[1])):
            near(actual.get(attr),value,"接口U-Z矩形 "+attr)
        require(actual.get("stroke")==color,"接口U-Z矩形判定颜色错误")
    e,o=row["envelope_uz_mm"],row["opening_uz_mm"]
    u0,z0,u1,z1=min(e[0],o[0])-3,min(e[1],o[1])-3,max(e[2],o[2])+3,max(e[3],o[3])+3
    viewbox(svg,[u0,-z1,u1-u0,z1-z0],"接口图")
    label=str(row.get("ref",row["id"]))+" · 灰色开口 / 彩色接口包络"
    require([t["text"] for t in svg["shapes"]["text"]]==[label],"接口图标签错误")


def verify_html(content, report):
    parsed=Parsed();parsed.feed(content);parsed.close()
    require(not parsed.problems,"HTML有主动内容、非内联资源或绝对路径")
    require(not ABSOLUTE.search(content),"HTML包含私有绝对路径")
    expected=expected_tables(report["result"])
    require(len(parsed.tables)==len(expected),"HTML表格数量错误")
    for index,(actual,wanted) in enumerate(zip(parsed.tables,expected)):
        require(actual==wanted,f"HTML第{index+1}张表的表头、数值、来源或判定与JSON不一致")
    require(parsed.status_text.strip()==state(report["result"]["status"]),"HTML整体状态与JSON不一致")
    require(len(parsed.pres)==2,"HTML复算配置与输入指纹区缺失")
    require(json.loads(parsed.pres[0])==report["config"],"HTML复算参数与JSON不同")
    require(json.loads(parsed.pres[1])==report["sources"],"HTML输入指纹与JSON不同")
    edge_text=" / ".join(f"{k}: {float(v):.4f} mm" for k,v in report["result"]["board_overrun"].items())
    require(edge_text in parsed.paragraphs,"HTML板框四向越界数值错误")
    require(parsed.svgs and not parsed.svgs[0]["attrs"].get("aria-label"),"缺少原二维叠图")
    verify_overlay(parsed.svgs[0],report)
    cursor=1;height_count=0;port_count=0
    assembly=report["result"].get("assembly")
    if assembly:
        valid=[r for r in assembly.get("height_rows",[]) if r.get("status")!="incomplete" and "z_max_mm" in r]
        if valid and "lid_inner_z_mm" in assembly.get("stack",{}):
            require(cursor<len(parsed.svgs) and parsed.svgs[cursor]["attrs"].get("aria-label")=="元件安装高度与盖板间隙图","缺少高度图")
            height_count=verify_height(parsed.svgs[cursor],assembly);cursor+=1
        else:
            require("没有足够的尺寸生成高度投影。" in parsed.paragraphs,"无高度图时未说明尺寸不足")
        for row in assembly.get("port_rows",[]):
            ready=row.get("status")!="incomplete" and all(k in row for k in ("envelope_uz_mm","opening_uz_mm"))
            if ready:
                require(cursor<len(parsed.svgs) and parsed.svgs[cursor]["attrs"].get("aria-label")=="接口与侧板开孔投影","缺少接口U-Z图")
                verify_port(parsed.svgs[cursor],row);cursor+=1;port_count+=1
            else:
                text=str(row.get("id","接口"))+"：信息不足，未绘制投影。"
                require(text in parsed.paragraphs,"缺失接口未说明不绘制投影")
    require(cursor==len(parsed.svgs),"报告含多余或未完整行的假投影")
    return {"tables":len(parsed.tables),"hole_rows":len(report["result"]["rows"]),
            "height_rows":len(assembly.get("height_rows",[])) if assembly else 0,
            "drawn_known_height_rows":height_count,"drawn_complete_ports":port_count,
            "svg_count":len(parsed.svgs),"table_values_equal_json":True,"svg_values_equal_json":True,
            "incomplete_rows_not_drawn_as_fake_geometry":True,"no_external_resources":True,"no_private_absolute_paths":True}


def verify_one(json_path, html_path=None, analytical=False):
    json_path=Path(json_path);html_path=Path(html_path) if html_path else json_path.with_name("检查报告.html")
    before={"json":digest(json_path),"html":digest(html_path)}
    raw=json_path.read_text("utf-8-sig")
    require(not ABSOLUTE.search(raw),"报告JSON包含私有绝对路径")
    report=json.loads(raw)
    require(report.get("schema")=="board-shell-check/report-2","报告schema不是v0.2 report-2")
    if not analytical:
        require(not str(report.get("pcb",{}).get("eda_version","")).startswith("ANALYTICAL"),"分析fixture不能记为原生报告验证")
    recomputed=check_geometry(report["pcb"],report["panel"],report["config"])
    require(recomputed==report["result"],"JSON重算check_geometry全对象不一致")
    html_summary=verify_html(html_path.read_text("utf-8-sig"),report)
    require(before=={"json":digest(json_path),"html":digest(html_path)},"只读核查时报告发生变化")
    return {"json_sha256":before["json"],"html_sha256":before["html"],
            "full_result_recomputation_equal":True,"result_status":report["result"]["status"],
            "reports_unchanged":True,"html":html_summary}


def fixture():
    source={"kind":"assembly_spec","title":"ANALYTICAL FIXTURE ONLY","notes":"Artificial dimensions for verifier self-test; not EDA or physical evidence."}
    pcb={"pcb_id":"analytical-only","eda_version":"ANALYTICAL_FIXTURE_NOT_NATIVE","component_count":2,"coverage":{"status":"complete"},
         "outline":[[0,0],[80,0],[80,60],[0,60],[0,0]],
         "holes":[{"id":"h1","name":"H1","x":5,"y":5,"diameter":3.2}],
         "components":[{"id":"c-u1","ref":"U1","side":"top","x":40,"y":30,"rotation_deg":0},
                       {"id":"c-j1","ref":"J1","side":"top","x":20.04,"y":12,"rotation_deg":0}]}
    panel={"areas":[{"id":"area","layer":"PCB_AREA","points":[[18,18],[102,18],[102,82],[18,82]]}],
           "holes":[{"id":"p1","layer":"H1","x":25,"y":25,"diameter":3.2}],"units":"mm"}
    assembly={"schema":"board-shell-assembly/1","units":"mm",
              "stack":{"base_z_mm":0,"standoff_mm":8,"pcb_thickness_mm":1.6,"lid_inner_z_mm":32,"required_top_clearance_mm":1,"required_bottom_clearance_mm":1},
              "component_profiles":{"U1":{"max_height_mm":5.5,"side":"top","source":source},"J1":{"max_height_mm":14.3,"side":"top","source":source}},
              "walls":[{"id":"front","anchor_xy_mm":[0,18],"outward_xy":[0,-1],"u_axis_xy":[1,0],"openings":[{"id":"opening","layer":"PORT_J1","points":[[32.96,7.6],[47.12,7.6],[47.12,25.4],[32.96,25.4]]}]}],
              "ports":[{"id":"J1","component_ref":"J1","wall_id":"front","datum_local_xy_mm":[0,-4.6],"outward_local_xy":[0,-1],"u_axis_local_xy":[1,0],"u_limits_mm":[-5.08,5.08],"z_limits_mm":[0,13.8],"opening_layer":"PORT_J1","required_clearance_mm":0.5,"recess_limits_mm":[0,12],"source":source}]}
    config={"area_id":"area","selected_hole_ids":["h1"],"pairs":{"h1":"p1"},"origin_x":20,"origin_y":20,"rotation_deg":0,"tolerance_mm":.3,"edge_tolerance_mm":.01,"assembly":assembly}
    return pcb,panel,config


def self_test():
    from board_shell.report import export_report
    base=ROOT/"work"/"v0.2-report-verifier-selftest"/datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    base.mkdir(parents=True)
    successes=[]
    for label in ("normal","low-lid","missing-height","footprint-profile-mismatch","missing-port","all-heights-missing","bad-opening","rotated90","native-j1-rotation","native-j1-offset","no-assembly"):
        pcb,panel,config=deepcopy(fixture());assembly=config["assembly"]
        if label=="low-lid":assembly["stack"]["lid_inner_z_mm"]=22
        if label=="missing-height":assembly["component_profiles"]["U1"]["max_height_mm"]=None
        if label=="footprint-profile-mismatch":
            pcb['components'][0]['footprint_id']='different-native-local-id'
            assembly['component_profiles']['U1']['footprint_id']='profile-bound-local-id'
        if label=="all-heights-missing":
            for value in assembly["component_profiles"].values():value["max_height_mm"]=None
        if label=="missing-port":assembly["ports"][0]["datum_local_xy_mm"]=None
        if label=="bad-opening":
            for point in assembly["walls"][0]["openings"][0]["points"]:point[0]+=3
        if label=="rotated90":
            config.update(rotation_deg=90,origin_x=80,origin_y=20)
            panel["areas"][0]["points"]=[[18,18],[82,18],[82,102],[18,102]];panel["holes"][0].update(x=75,y=25)
            assembly["walls"][0].update(id="right",anchor_xy_mm=[82,0],outward_xy=[1,0],u_axis_xy=[0,1]);assembly["ports"][0]["wall_id"]="right"
        if label=="native-j1-rotation":pcb['components'][1]['rotation_deg']=90
        if label=="native-j1-offset":pcb['components'][1]['x']+=3
        if label=="no-assembly":config.pop("assembly")
        result=check_geometry(pcb,panel,config);case=base/label
        if label in {'native-j1-rotation','native-j1-offset'}:
            require(all(r['passed'] for r in result['assembly']['height_rows']), 'J1变位分析用例的高度不应失败')
            require(result['status']=='fail', 'J1变位分析用例应由接口失败阻止通过')
        if label=='native-j1-rotation':
            require(result['assembly']['port_rows'][0]['orientation_passed'] is False, 'J1旋转分析用例应朝向失败')
        if label=='native-j1-offset':near(result['assembly']['port_rows'][0]['margins_mm']['right'],-1,'J1位移分析用例右余量')
        export_report(case,pcb,panel,config,result)
        verify_one(case/"检查结果.json",analytical=True);successes.append(label)
    original=(base/"normal"/"检查报告.html").read_text("utf-8")
    payload=json.loads((base/"normal"/"检查结果.json").read_text("utf-8"))
    mutations={
        "height-table-number":original.replace('<td>14.300</td>','<td>99.000</td>',1),
        "height-svg-value":re.sub(r'(<rect x="8" y=")[^"]+',r'\g<1>-999',original,count=1),
        "port-svg-value":re.sub(r'(<svg[^>]+aria-label="接口与侧板开孔投影">\s*<rect x=")[^"]+',r'\g<1>-999',original,count=1),
        "external-resource":original.replace('</header>','</header><img src="https://invalid.example/tracker">',1),
        "private-path":original.replace('</header>','</header><p>C:/private-sensitive/project</p>',1),
    }
    rejected=[]
    for label,modified in mutations.items():
        require(modified!=original,"自测变异未生效")
        try:verify_html(modified,payload)
        except VerificationError:rejected.append(label)
        else:raise VerificationError("校验器未拦截分析样例的"+label)
    unknown=(base/"missing-height"/"检查报告.html").read_text("utf-8")
    unknown_payload=json.loads((base/"missing-height"/"检查结果.json").read_text("utf-8"))
    fake=re.sub(r'(<svg[^>]+aria-label="元件安装高度与盖板间隙图">)',r'\g<1><rect x="8" y="0" width="6" height="0"/>',unknown,count=1)
    try:verify_html(fake,unknown_payload)
    except VerificationError:rejected.append("fake-missing-height-rectangle")
    else:raise VerificationError("校验器未拦截未知高度假图")
    bad=deepcopy(payload);bad["result"]["rows"][0]["distance"]=99
    (base/"normal"/"检查结果.json").write_text(json.dumps(bad,ensure_ascii=False),"utf-8")
    try:verify_one(base/"normal"/"检查结果.json",analytical=True)
    except VerificationError:rejected.append("tampered-json-result")
    else:raise VerificationError("校验器未拦截JSON结果篡改")
    summary={"schema":"v0.2-report-verifier-analytical-selftest/1","passed":True,"evidence_kind":"ANALYTICAL ONLY NOT NATIVE",
             "valid_render_cases":successes,"rejected_mutations":rejected,"native_reports_verified":False}
    (base/"selftest-summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n","utf-8")
    print(json.dumps(summary,ensure_ascii=False));return 0


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input",type=Path,default=ROOT/"evidence"/"v0.2-native-regression")
    parser.add_argument("--output",type=Path,default=ROOT/"evidence"/"v0.2-report-verification.json")
    parser.add_argument("--expected-cases",type=int,default=8)
    parser.add_argument("--self-test",action="store_true")
    args=parser.parse_args(argv)
    if args.self_test:return self_test()
    result={"schema":"board-shell-check/report-verification-v02-1","passed":False,
            "verified_local":datetime.now().astimezone().isoformat(timespec="seconds"),"reports":[],
            "scope":"保存的实际报告JSON全对象复算、HTML全部表格和三类SVG数值；无EDA调用，不替代原生来源真实性、浏览器渲染或实体检验"}
    try:
        require(args.input.is_dir(),"实际报告目录不存在，未执行原生报告核查")
        files=sorted(args.input.rglob("检查结果.json"))
        require(len(files)==args.expected_cases,"实际报告数量与本轮预期不符")
        tracked={p:digest(p) for file in files for p in (file,file.with_name('检查报告.html'))}
        for file in files:
            item=verify_one(file);item["case"]=file.parent.relative_to(args.input).as_posix();result["reports"].append(item)
        require(all(digest(p)==value for p,value in tracked.items()),'完整只读验证期间报告集合发生变化')
        result.update(passed=True,reports_unchanged=True,read_only_report_file_count=len(tracked))
    except (VerificationError,OSError,ValueError,KeyError,TypeError,IndexError) as exc:
        result["error"]=str(exc) if isinstance(exc,VerificationError) else type(exc).__name__+"：报告结构或读取失败"
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+"\n","utf-8")
    print(json.dumps({"passed":result["passed"],"reports":len(result["reports"]),"error":result.get("error")},ensure_ascii=False))
    return 0 if result["passed"] else 1


if __name__=="__main__":raise SystemExit(main())
