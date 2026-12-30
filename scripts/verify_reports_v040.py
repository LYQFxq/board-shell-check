"""Read-only STL-section report verifier; stdlib plus project geometry code.

Uses the explicit sibling scripts/verify_reports_v02.py for its existing
HTML/SVG parser and DXF/assembly checks; no package download or EDA invocation.
Analytical self-tests are kept in work/, never recorded as native evidence.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime
from html import escape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import runpy
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from board_shell import DESKTOP_BUILD, __version__
from board_shell.core import check_geometry
from board_shell.review import issues, scope_summary
from board_shell.ui_outline import outline_items

COMMON = runpy.run_path(str(ROOT / "scripts" / "verify_reports_v02.py"), run_name="report_verifier_shared")
Parsed, require, near = (COMMON[key] for key in ("Parsed", "require", "near"))
Error, digest, ABSOLUTE = (COMMON[key] for key in ("VerificationError", "digest", "ABSOLUTE"))
fmt, state = (COMMON[key] for key in ("fmt", "state"))


def no_mesh_arrays(value):
    if isinstance(value, dict):
        for key, item in value.items():
            require(not (key in {"triangles", "vertices", "faces", "raw_bytes", "raw_data"} and isinstance(item, (dict, list))), "报告包含原始三角网格数据")
            no_mesh_arrays(item)
    elif isinstance(value, list):
        for item in value:
            no_mesh_arrays(item)


def precision_table(report):
    holes = {hole["id"]: hole for hole in report["panel"]["holes"]}
    output = [["孔", "网格质量", "孔近似量", "误差预算 e", "中心距区间", "拟合残差", "弦差量", "判定 / 说明"]]
    for row in report["result"]["rows"]:
        hole = holes[row["panel_id"]]
        interval = row["distance_interval_mm"]
        output.append([row["name"], row["quality"], fmt(hole["approximation_mm"], 6), fmt(row["error_budget_mm"], 6),
                       f"[{fmt(interval[0],6)}, {fmt(interval[1],6)}]", fmt(hole.get("fit_residual_mm"), 6),
                       fmt(hole.get("max_chord_error_mm"), 6), state(row["status"]) + (" · " + row["message"] if row.get("message") else "")])
    return output


def verify_stl_html(content, report):
    parsed = Parsed()
    parsed.feed(content)
    require(not parsed.problems and not ABSOLUTE.search(content), "HTML含主动内容、外部资源或本机绝对路径")
    expected = COMMON["expected_tables"](report["result"])
    labels = {"pass": "通过", "fail": "超差", "incomplete": "信息不完整"}
    for wanted, row in zip(expected[0][1:], report["result"]["rows"]):
        wanted[-1] = labels[row["status"]]
    expected.insert(1, precision_table(report))
    local = report["result"].get("assembly", {}).get("obstacle_check")
    if local:
        wanted = [["障碍","对象","平面净距","竖向净距","高度方向重叠","最小净距","要求","判定"]]
        for row in local["rows"]:
            wanted.append([row["obstacle_id"], row["ref"],
                *[fmt(row.get(key)) for key in ("xy_gap_mm","z_gap_mm","z_overlap_mm","clearance_mm","required_clearance_mm")],
                row["message"]])
        expected.insert(2, wanted)
        require(local["failed_count"]==sum(r["status"]=="fail" for r in local["rows"]), "局部失败数错误")
        require(local["incomplete_count"]==sum(r["status"]=="incomplete" for r in local["rows"]), "局部未知数错误")
        require(f'已知不通过 {local["failed_count"]} 项，资料不足 {local["incomplete_count"]} 项。' in content,
                "局部信息不足掩盖了确定的冲突")
        require(local["scope"] in content, "缺失局部判断范围")
    elif report["result"].get("assembly"):
        require("局部障碍未判断" in content, "未配置障碍误作通过")
    require(parsed.tables == expected, "STL报告的孔/精度/装配表格与JSON不一致")
    require(parsed.status_text.strip() == state(report["result"]["status"]), "STL报告整体状态错误")
    require(len(parsed.pres) == 3, "STL摘要、复算参数或来源摘要缺失")
    require([json.loads(value) for value in parsed.pres] == [report["panel"]["mesh_metadata"], report["config"], report["sources"]], "HTML截面/配置/来源参数与JSON不一致")
    meta = report["panel"]["mesh_metadata"]
    joined = "\n".join(parsed.all_text)
    for value in (report["panel"].get("source_name"), report["panel"].get("source_sha256"), meta.get("declared_units"), meta.get("axis")):
        require(value is not None and str(value) in joined, "STL来源、单位或截面轴未展示")
    require("原 CAD / 实物几何误差：未知，不能按零处理" in joined if meta.get("source_geometry_error_mm") is None else "原 CAD / 实物几何误差" in joined, "原始CAD误差未知状态未明确")
    require("不还原 CAD 圆" in joined and "fine仅表示针对网格" in joined, "STL判定范围说明缺失")
    edge_text = " / ".join(f"{key}: {float(value):.4f} mm" for key, value in report["result"]["board_overrun"].items())
    require(edge_text in parsed.paragraphs, "STL包围框越界数值与JSON不一致")
    for issue in report["result"].get("mechanical_issues", []):
        require("未支持机械特征："+str(issue.get("id", ""))+" · "+str(issue.get("reason", "")) in joined, "未支持机械特征未明确展示")
    for issue in report["result"].get("outline_violations", []):
        require("板框越出实际截面边界：" + json.dumps(issue, ensure_ascii=False, sort_keys=True) in joined, "实际多边形越界被包围框数值掩盖")
    require(parsed.svgs and not parsed.svgs[0]["attrs"].get("aria-label"), "STL缺少二维叠图")
    overlay = deepcopy(parsed.svgs[0])
    panel_count = len(report["panel"]["holes"])
    colors = {"pass": "#276b99", "fail": "#c5303b", "incomplete": "#9a6619"}
    for index, row in enumerate(report["result"]["rows"]):
        color = colors[row["status"]]
        for item, attr in ((overlay["shapes"]["circle"][panel_count+index], "stroke"),
                           (overlay["shapes"]["line"][index], "stroke"), (overlay["shapes"]["text"][index], "fill")):
            require(item["attrs"].get(attr) == color, "信息不完整孔被画成确定通过/超差颜色")
            # Existing geometric checks independently verify every coordinate;
            # normalize only after explicitly checking the new amber state.
            if row["status"] == "incomplete":
                item["attrs"][attr] = "#c5303b"
    COMMON["verify_overlay"](overlay, report)
    cursor = 1
    assembly = report["result"].get("assembly")
    if assembly:
        valid = [row for row in assembly.get("height_rows", []) if row.get("status") != "incomplete" and "z_max_mm" in row]
        if valid and "lid_inner_z_mm" in assembly.get("stack", {}):
            require(cursor < len(parsed.svgs) and parsed.svgs[cursor]["attrs"].get("aria-label") == "元件安装高度与盖板间隙图", "STL报告缺少装配高度图")
            COMMON["verify_height"](parsed.svgs[cursor], assembly)
            cursor += 1
        else:
            require("没有足够的尺寸生成高度投影。" in parsed.paragraphs, "未知高度未说明不绘图")
        for row in assembly.get("port_rows", []):
            ready = row.get("status") != "incomplete" and all(key in row for key in ("envelope_uz_mm", "opening_uz_mm"))
            if ready:
                require(cursor < len(parsed.svgs) and parsed.svgs[cursor]["attrs"].get("aria-label") == "接口与侧板开孔投影", "STL报告缺少侧板投影图")
                COMMON["verify_port"](parsed.svgs[cursor], row)
                cursor += 1
            else:
                require(str(row.get("id", "接口"))+"：信息不足，未绘制投影。" in parsed.paragraphs, "未知接口未说明不绘图")
    require(cursor == len(parsed.svgs), "STL报告存在多余或未知数据伪造的图形")
    return {"tables": len(parsed.tables), "svg_count": len(parsed.svgs), "hole_rows": len(report["result"]["rows"]),
            "incomplete_holes": sum(row["status"] == "incomplete" for row in report["result"]["rows"]),
            "stl_metadata_and_precision_equal_json": True, "polygon_violations_not_hidden": True,
            "table_values_equal_json": True, "svg_values_equal_json": True,
            "no_raw_mesh_arrays": True, "no_external_resources": True, "no_private_absolute_paths": True}


class Navigation(HTMLParser):
    """Inspect the saved document independently of the HTML writer."""
    def __init__(self):
        super().__init__()
        self.ids, self.links, self.findings, self.marks = [], [], [], []
        self.pairs, self.ranges, self.overlaps, self.positions = [], [], [], []
        self.mark = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.append(a["id"])
        if tag == "a":
            self.links.append(a.get("href", ""))
            if "data-finding" in a:
                self.findings.append((a["data-finding"], a["href"], a.get("class")))
        if "data-mark" in a:
            self.mark = []
            self.marks.append((a["data-mark"], self.mark))
        if tag == "path" and self.mark is not None:
            self.mark.append(a.get("d"))
        if "data-local-pair" in a:
            self.pairs.append(a["data-local-pair"])
        if "data-layer" in a:
            self.ranges.append((a["data-layer"], a.get("data-z")))
        if "data-z-overlap" in a:
            self.overlaps.append(a["data-z-overlap"])
        if tag == "i" and "style" in a:
            self.positions.append(a["style"])

    def handle_endtag(self, tag):
        if tag == "g":
            self.mark = None


def verify_navigation(content, report):
    doc = Navigation()
    doc.feed(content)
    doc.close()
    require('<meta name="viewport" content="width=device-width, initial-scale=1">' in content,
            "报告缺少窄屏适配")
    require(len(set(doc.ids)) == len(doc.ids) and all(link.startswith("#") and link[1:] in doc.ids
            for link in doc.links), "报告锚点重复、失效或指向外部")
    result = report["result"]
    require(re.findall(r'<p class="summary">(.*?)</p>',content) == [escape(scope_summary(result))],
            "报告检查范围与界面不一致")
    findings = issues(result)
    anchors = {"hole":"holes", "outline":"outline", "model":"outline", "height":"heights",
               "port":"ports", "obstacle":"local-obstacles", "stack":"heights"}
    expected = []
    for item in findings:
        kind, index = item["locate"]
        color = "bad" if item["status"] == "fail" else "pending"
        expected.append((f"{kind}-{index}", "#" + anchors[kind], "reading " + color))
    require(doc.findings == expected, "报告问题顺序、状态或跳转与 F8 不一致")
    failed = sum(item["status"] == "fail" for item in findings)
    require(f'>已知问题 {failed}</b>' in content and f'>待补充 {len(findings)-failed}</b>' in content,
            "报告首屏问题统计不一致")
    required = {"#top","#overlay","#holes","#outline","#settings","#source-files"}
    assembly = result.get("assembly") or {}
    if assembly:
        required.update({"#heights","#ports"})
    if report["panel"].get("format") == "stl-section/1":
        required.add("#stl-hole-precision")
    local = assembly.get("obstacle_check") or {}
    if local:
        required.add("#local-obstacles")
    require(required.issubset(doc.links), "报告导航缺少已检查的章节")

    marks = []
    for index, item in enumerate(outline_items(result), 1):
        point = item.get("point") or item.get("sample_point")
        if not point:
            continue
        paths = []
        if item.get("segment"):
            (x0,y0), (x1,y1) = item["segment"]
            lo, hi = item.get("outside_t", (0,1))
            paths.append(f"M {x0+(x1-x0)*lo:.5f} {-(y0+(y1-y0)*lo):.5f} "
                         f"L {x0+(x1-x0)*hi:.5f} {-(y0+(y1-y0)*hi):.5f}")
        paths.append(f"M {point[0]:.5f} {-point[1]-1:.5f} l 1 1 -1 1 -1 -1 z")
        marks.append((f"B{index}", paths))
    require(marks == doc.marks, "图示越界点或越界边段与 JSON 不符")

    pairs, ranges, overlaps, positions = [], [], [], []
    valid = [r for r in local.get("rows", []) if r["status"] != "incomplete"
             and r.get("clearance_mm") is not None and r.get("required_clearance_mm") is not None]
    if valid:
        conflicts = [r for r in valid if r["status"] == "fail"]
        row = conflicts[0] if conflicts else min(valid, key=lambda r: r["clearance_mm"]-r["required_clearance_mm"])
        # Targets and obstacles occupy distinct namespaces, even if labels coincide.
        target = {item["id"]:item for item in local["targets"]}[row["target_id"]]
        obstacle = {item["id"]:item for item in local["obstacles"]}[row["obstacle_id"]]
        a,b = target["z_range_mm"]
        c,d = obstacle["z_range_mm"]
        origin, span = min(a,c), max(b,d)-min(a,c)
        pairs.append(row["obstacle_id"]+" × "+row["ref"])
        for layer,low,high in (("target",a,b),("obstacle",c,d)):
            ranges.append((layer, f"{low:.6f},{high:.6f}"))
            positions.append(f"left:{(low-origin)/span*100:.6f}%;width:{(high-low)/span*100:.6f}%")
        low,high = max(a,c), min(b,d)
        if row.get("xy_overlap") and row.get("z_overlap_mm", 0)>0:
            overlaps.append(f"{high-low:.6f}")
            positions.append(f"left:{(low-origin)/span*100:.6f}%;width:{(high-low)/span*100:.6f}%")
    require((doc.pairs,doc.ranges,doc.overlaps,doc.positions) == (pairs,ranges,overlaps,positions),
            "局部包络配对、Z 高度、重叠或图示比例与 JSON 不符")
    return {"anchors": len(doc.links), "findings": len(findings), "outline_marks": len(marks),
            "height_intervals": len(ranges), "overlap_bands": len(overlaps),
            "scope_and_f8_order_equal": True, "all_local_links_resolve": True}


def verify_one(file, analytical=False):
    file = Path(file)
    html_file = file.with_name("检查报告.html")
    before = {"json": digest(file), "html": digest(html_file)}
    raw = file.read_text("utf-8-sig")
    require(not ABSOLUTE.search(raw), "JSON包含本机绝对路径")
    report = json.loads(raw)
    # v040 is the test suite name. The desktop build and the report writer
    # have separate version histories. Match the complete persisted identifier.
    require(report.get("software") == "钣金协同工作台 · 板壳校核 " + __version__,
            "导出程序标识或报告版本不符，应使用本轮报告写入版本 " + __version__)
    require(report.get("schema") == "board-shell-check/report-2", "不支持的报告schema")
    content = html_file.read_text("utf-8-sig")
    if report["panel"].get("format") != "stl-section/1":
        require("本次只检查二维孔位与板框" in content or report["result"].get("assembly"), "缺二维范围说明")
        for i, point in enumerate(report["result"].get("outline_violations", []), 1):
            require(f'B{i} · 顶点 ({point["point"][0]:.5f}, {point["point"][1]:.5f}) 至允许范围最近距离 {point["distance_mm"]:.6f} mm' in content, "DXF 顶点证据不符")

        verdict = COMMON["verify_one"](file, analytical=analytical)
        verdict["html"]["navigation"] = verify_navigation(content, report)
        require(before == {"json": digest(file), "html": digest(html_file)}, "DXF 报告验证期间发生变化")
        return verdict
    if not analytical:
        require(not str(report["pcb"].get("eda_version", "")).startswith("ANALYTICAL"), "分析fixture不可记为原生报告验收")
    no_mesh_arrays(report)
    recomputed = check_geometry(report["pcb"], report["panel"], report["config"])
    require(recomputed == report["result"], "STL JSON全对象复算不一致")
    summary = verify_stl_html(content, report)
    summary["navigation"] = verify_navigation(content, report)
    require(before == {"json": digest(file), "html": digest(html_file)}, "报告只读验证期间发生变化")
    return {"json_sha256": before["json"], "html_sha256": before["html"], "full_result_recomputation_equal": True,
            "result_status": report["result"]["status"], "reports_unchanged": True, "html": summary}


def fixture():
    pcb, panel, config = COMMON["fixture"]()
    panel.update(format="stl-section/1", source_name="analytical-section-only.stl", source_sha256="a"*64,
                 unsupported_features=[], mesh_metadata={"source_format": "ascii-stl", "declared_units": "mm", "scale_to_mm": 1,
                 "bounds_mm": {"min": [0,0,0], "max": [120,100,2]}, "counts": {"triangles": 256, "section_loops": 2},
                 "quality": {"watertight": True}, "axis": "z", "level_mm": 1,
                 "basis": {"normal": "Z", "u": "X", "v": "Y"}, "max_chord_error_mm": .05,
                 "observed_max_chord_error_mm": .01, "scope": "selected-section-only", "source_geometry_error_mm": None})
    panel["holes"][0].update(quality="fine", approximation_mm=.02, fit_residual_mm=.005, max_chord_error_mm=.01)
    return pcb, panel, config


def self_test():
    from board_shell.report import export_report
    base = ROOT/"work"/"qa040"/"report-verifier-selftest"/datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    base.mkdir(parents=True)
    cases = []
    for label in ("fine", "coarse", "boundary-uncertain", "definite-fail", "unsupported-slot", "concave-outline", "inch-units", "axis-x", "no-assembly", "private-metadata", "local-interval"):
        pcb, panel, config = fixture()
        if label == "coarse": panel["holes"][0].update(quality="coarse", approximation_mm=.6)
        if label == "boundary-uncertain": panel["holes"][0]["x"] += .3
        if label == "definite-fail": panel["holes"][0]["x"] += 2
        if label == "unsupported-slot": panel["unsupported_features"] = [{"id": "slot-1", "reason": "analytical unsupported slot", "points": [[30,30],[35,30],[35,32],[30,32]]}]
        if label == "concave-outline": panel["areas"][0]["points"] = [[18,18],[102,18],[102,82],[65,82],[65,55],[55,55],[55,82],[18,82]]
        if label == "inch-units": panel["mesh_metadata"].update(declared_units="in", scale_to_mm=25.4)
        if label == "axis-x": panel["mesh_metadata"].update(axis="x", level_mm=2.5, basis={"normal":"X", "u":"Y", "v":"Z"})
        if label == "no-assembly": config.pop("assembly")
        if label == "local-interval":
            model = config["assembly"]
            source = model["component_profiles"]["U1"]["source"]
            for profile in model["component_profiles"].values():
                profile["xy_envelope"] = {"shape":"circle", "radius_mm":3, "center_xy_mm":[0,0], "source":source}
            model["obstacles"] = [{"id":"R1", "kind":"solid", "shape":"circle", "center_xy_mm":[60,50],
                                   "radius_mm":2, "z_range_mm":[13,17], "required_clearance_mm":1, "source":source}]
        if label == "private-metadata":
            panel["mesh_metadata"]["quality"].update(debug_path="C:/private-do-not-include/data", triangles=[[[0,0,0],[1,0,0],[0,1,0]]])
            panel["triangles"] = [[[0,0,0],[1,0,0],[0,1,0]]]
        result = check_geometry(pcb, panel, config)
        if label in {"coarse", "boundary-uncertain", "unsupported-slot"}: require(result["status"] == "incomplete", "不确定分析用例被判通过/确定超差")
        if label == "concave-outline": require(max(result["board_overrun"].values()) == 0 and result["outline_violations"], "分析凹多边形用例未触发实际边界越界")
        case = base/label
        export_report(case, pcb, panel, config, result, {"mechanical": "C:/private-source/analytical-section-only.stl"})
        verify_one(case/"检查结果.json", analytical=True)
        cases.append(label)
    original = (base/"coarse"/"检查报告.html").read_text("utf-8")
    payload = json.loads((base/"coarse"/"检查结果.json").read_text("utf-8"))
    mutations = {"uncertainty-budget": original.replace("<td>0.600000</td>", "<td>0.000000</td>", 1),
                 "incomplete-shown-as-pass": original.replace("<td>信息不完整</td>", "<td>通过</td>", 1),
                 "amber-shown-as-red": original.replace('stroke="#9a6619"', 'stroke="#c5303b"', 1),
                 "unknown-cad-error": original.replace("原 CAD / 实物几何误差：未知，不能按零处理", "原 CAD / 实物几何误差：0 mm", 1)}
    rejected = []
    for label, modified in mutations.items():
        require(modified != original, "分析变异未生效")
        try: verify_stl_html(modified, payload)
        except Error: rejected.append(label)
        else: raise Error("未拦截分析报告变异："+label)
    for label, folder, old, new in (
            ("broken-link", "fine", 'href="#overlay"', 'href="#missing"'),
            ("stale-summary", "coarse", '<p class="summary">', '<p class="summary">通过'),
            ("wrong-finding", "definite-fail", 'data-finding="hole-0"', 'data-finding="hole-9"'),
            ("wrong-target", "definite-fail", 'href="#holes"', 'href="#outline"'),
            ("wrong-mark", "concave-outline", 'data-mark="B1"', 'data-mark="B2"'),
            ("wrong-partial-line", "concave-outline", '<path d="M ', '<path d="M 999 '),
            ("missing-interval", "local-interval", 'data-layer="target"', 'data-layer="unknown"'),
            ("false-height", "local-interval", 'data-z-overlap="', 'data-z-overlap="100'),
            ("wrong-scale", "local-interval", '<i style="left:', '<i style="left:100')):
        page = (base/folder/"检查报告.html").read_text("utf-8")
        data = json.loads((base/folder/"检查结果.json").read_text("utf-8"))
        changed = page.replace(old, new, 1)
        require(changed != page, "分析变异未生效 "+label)
        try: verify_navigation(changed, data)
        except Error: rejected.append(label)
        else: raise Error("未拦截导航或图示变异 "+label)
    summary = {"schema": "v0.4.0-report-verifier-analytical-selftest/1", "passed": True,
               "evidence_kind": "ANALYTICAL ONLY NOT NATIVE OR STL READER ACCEPTANCE", "valid_cases": cases,
               "rejected_mutations": rejected, "native_reports_verified": False}
    (base/"selftest-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2)+"\n", "utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT/"evidence"/"v0.4.0-native-regression")
    parser.add_argument("--output", type=Path, default=ROOT/"evidence"/"v0.4.0-report-verification.json")
    parser.add_argument("--expected-cases", type=int, default=19)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test: return self_test()
    summary = {"schema": "board-shell-check/report-verification-v040-1", "passed": False,
               "version": __version__, "desktop_build": DESKTOP_BUILD,
               "verified_local": datetime.now().astimezone().isoformat(timespec="seconds"), "reports": [],
               "scope": "Saved reports only. Full computation, STL uncertainty, tables, SVG, navigation, summary, marked segments and local Z layers. No EDA, browser, STL reader or physical acceptance."}
    try:
        require(args.input.is_dir(), "实际报告目录不存在，未核查原生报告")
        files = sorted(args.input.rglob("检查结果.json"))
        require(files and (args.expected_cases is None or len(files) == args.expected_cases), "实际报告数量与本轮要求不符")
        tracked = {path: digest(path) for file in files for path in (file, file.with_name("检查报告.html"))}
        for file in files:
            row = verify_one(file)
            row["case"] = file.parent.relative_to(args.input).as_posix()
            summary["reports"].append(row)
        require(all(digest(path) == value for path, value in tracked.items()), "报告集合验证期间发生变化")
        summary.update(passed=True, reports_unchanged=True, read_only_report_file_count=len(tracked))
    except (Error, ValueError, OSError, KeyError, TypeError, IndexError) as error:
        summary["error"] = str(error) if isinstance(error, Error) else type(error).__name__+"：报告读取或结构失败"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False)+"\n", "utf-8")
    print(json.dumps({"passed": summary["passed"], "reports": len(summary["reports"]), "error": summary.get("error")}, ensure_ascii=False))
    return 0 if summary["passed"] else 1


if __name__ == "__main__": raise SystemExit(main())
