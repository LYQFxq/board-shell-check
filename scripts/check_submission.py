"""Offline review of the material shipped with the independent contest project."""
import argparse
import hashlib
import json
import math
import re
import subprocess
import shutil
import tempfile
from pathlib import Path
import sys
from urllib.parse import urlsplit

TOPIC = "#嘉立创EDA AI生态热身赛"


CASES = {
    "test-hot": ("cool --no-change --drop 3 --hot U2 --sink-size 18 12 22 --power 8 --rise 12 --flow 1", 3, "15.9"),
    "test-fit": ("cool --no-change --drop 3 --hot U2 --sink-size 18 12 14 --power 8 --rise 12 --flow 2.4", 0, "9.93"),
    "test-pad": ("contact --hot T1 --pad 2 10 30 0.1", 0, "contact-gauge.stl"),
    "test-frame": ("bump --drop 3 --frame --avoid 38 22 11 10", 0, "DXF"),
    "test-stop": ("bump --drop 3 --frame --avoid 21 21 8 8", 3, "frame.stl"),
}
PLANS = {
    "plan-fit": ("--demo", 0, "trial_only", "1.413"),
    "plan-hot": ("--demo --power 36", 3, "blocked", "4.725"),
    "plan-closed": ("--demo --sealed", 4, "measure", "密闭"),
}
FIELD = {
    "field-board": ("path --demo", 3, "21.000"),
    "field-cut": ("path --demo --adopt 2", 0, "0.800"),
    "field-lid": ("path --lid-demo", 3, "25.698"),
    "field-lip": ("path --lid-demo --adopt 2.7", 0, "0.700"),
    "field-air": ("heat --demo", 0, "B2"),
    "field-sealed": ("heat --demo --sealed", 0, "密闭"),
    "field-blank": ("heat --blank", 4, "待补"),
}
VIDEO = "docs/演示视频.md"


def read(root, name):
    path = root / name
    return path.read_text(encoding="utf-8-sig") if path.is_file() else ""


def has_video_link(text):
    # Offline format check only. Playback and visibility need a separate review.
    for url in re.findall(r"(?<!!)\[[^\]\n]+\]\((https://[^\s)]+)\)", text):
        try:
            target = urlsplit(url)
            host = target.hostname or ""
        except ValueError:
            continue
        if ("." not in host or target.username is not None or
                host in {"example.com", "example.net", "example.org", "127.0.0.1"} or
                host.endswith((".local", ".localhost", ".invalid", ".test"))):
            continue
        path = target.path.strip("/")
        if (path.lower().endswith((".mp4", ".webm", ".mov")) or
                (host in {"www.bilibili.com", "bilibili.com", "www.douyin.com"} and
                 path.startswith("video/") and len(path) > 6) or
                (host in {"b23.tv", "v.douyin.com", "youtu.be"} and path) or
                (host in {"www.youtube.com", "youtube.com"} and path == "watch" and "v=" in target.query)):
            return True
    return False


def materials(root):
    readme = read(root, "README.md")
    if TOPIC not in map(str.strip, readme.splitlines()):
        yield f"README.md 请单独一行写全 {TOPIC}"
    if "目标验收表" not in readme or "预期结果" not in readme:
        yield "README.md 缺少目标验收表或预期结果"
    if not all(word in readme for word in ("安装", "Python 3.12", "run.py")):
        yield "README.md 请说明安装步骤、Python 版本和启动命令"
    for name, (args, rc, signal) in CASES.items():
        command = "adapt run --sample " + args + " --output " + name
        if not any(line.endswith(" " + command) for line in readme.splitlines()):
            yield f"README.md 缺少受测命令 {name}"
        if not any(line.startswith("|") and name in line and signal in line and
                   line.rstrip().endswith(f"| {rc} |") for line in readme.splitlines()):
            yield f"README.md 缺少 {name} 的预期结果 {signal} 或退出码 {rc}"
    if not any(line.endswith(" adapt replay --stl samples/curved/dome.stl --record test-frame")
               for line in readme.splitlines()):
        yield "README.md 缺少 adapt replay 复查支架的命令"
    if not any(line.startswith("|") and "复核试件" in line and "拒绝" in line and
               line.rstrip().endswith("| 0 |") for line in readme.splitlines()):
        yield "README.md 缺少 adapt replay 的预期结果与退出码"
    scenarios = [("plan", name, args, rc, tag) for name, (args, rc, _, tag) in PLANS.items()]
    scenarios.extend(("field", name, *values) for name, values in FIELD.items())
    for mode, name, args, rc, signal in scenarios:
        command = f"run.py {mode} {args} --output {name}"
        if not any(line.endswith(" " + command) for line in readme.splitlines()):
            yield f"README.md 缺少受测命令 {name}"
        if not any(line.startswith("|") and name in line and signal in line and
                   line.rstrip().endswith(f"| {rc} |") for line in readme.splitlines()):
            yield f"README.md 缺少 {name} 的预期结果 {signal} 或退出码 {rc}"
    clip = read(root, VIDEO)
    if VIDEO not in readme or TOPIC not in map(str.strip, clip.splitlines()):
        yield f"请在 README.md 链接 {VIDEO}，在演示视频简介中写全 {TOPIC}"
    if not has_video_link(clip):
        yield f"{VIDEO} 缺少演示视频链接，请提供可播放的 HTTPS 视频或发布页"
    for label in ("场景", "操作", "结果", "异常", "限制", "复现"):
        if label not in clip:
            yield f"{VIDEO} 需要说明{label}"


def check_case(name, code, out):
    expected = CASES[name][1]
    if code != expected:
        yield f"{name} 退出码 {code}，预期 {expected}"
        return
    try:
        report = json.loads((out / "retrofit.json").read_bytes())
        page = (out / "换板报告.html").read_bytes()
        if not page or hashlib.sha256(page).hexdigest() != report["files"]["换板报告.html"]:
            yield f"{name} 报告缺失或不匹配"
        if report["physical"] != "pending":
            yield f"{name} 样例未做实物验证"
        if name == "test-hot":
            if (report["air"]["status"] != "short" or report["sink"]["height_mm"] != 15.9
                    or set(report["readiness"]["blockers"]) != {"sink", "flow"}
                    or (out / "sink-gauge.stl").exists()):
                yield f"{name} 应同时拦住高度与风量，并撤下散热片试件"
        elif name == "test-fit":
            if (report["readiness"]["blockers"] or report["sink"]["rotation"] != 90
                    or report["air"]["status"] != "estimate"
                    or round(report["air"]["estimated_rise_k"], 2) != 9.93
                    or (out / "sink-gauge.stl").stat().st_size <= 84):
                yield f"{name} 应转 90°、估算 9.93 K 并输出试件"
        elif name in ("test-pad", "test-frame"):
            if name == "test-pad":
                item = report["contact"]
                if (report["decision"] != "retain" or item["status"] != "profile"
                        or item["flat_possible"] is not False or item["ref"] != "T1"
                        or item["physical"] != "pending" or item["thermal_test"] != "pending"
                        or item["pad"] != [2, 10, 30, .1] or item["area_mm2"] != 100):
                    yield "test-pad 应显示平顶不可用、随形待验证"
                parts = ("contact-gauge.stl",)
            else:
                item = report["frame"]
                if (report["decision"] != "frame" or item["physical"] != "pending"
                        or item["size_mm"] != [78, 66, 9.5] or len(item["supports"]) != 8
                        or [38, 22, 49, 32] not in [b["bounds"] for b in item["avoided"]]):
                    yield "test-frame 未保留预期支架尺寸、支座或禁入区"
                parts = ("frame.stl", "frame.dxf", "frame-profile.dxf")
            for file in parts:
                data = (out / file).read_bytes()
                digest = hashlib.sha256(data).hexdigest()
                if digest != report["files"][file]:
                    yield f"{name} 文件内容与清单不符 {file}"
                if file.endswith(".stl"):
                    triangles = int.from_bytes(data[80:84], "little")
                    if not triangles or len(data) != 84 + 50 * triangles or digest != item["sha256"]:
                        yield f"{name} 无法核对试件 {file}"
                elif not data.rstrip().endswith(b"EOF"):
                    yield f"{name} DXF 缺少结束标记 {file}"
        elif name == "test-stop":
            if (report["decision"] != "noframe" or "支座 1" not in report["frame"]["reason"]
                    or (out / "frame.stl").exists()):
                yield f"{name} 应提示支座 1 受阻，禁止生成支架"
    except (OSError, KeyError, ValueError, TypeError) as exc:
        yield f"{name} 结果不完整，无法复核 {exc}"


def check_demo_physics(name, data):
    """Fixed teaching fixture only. Compare reported quantities without the solver."""
    def near(number, expected):
        # Plan lengths are rounded to nine decimal places.
        return type(number) in (int, float) and abs(number - expected) <= 1e-9

    prefix = f"{name} 独立验算"
    if (data["thermal_verified"] is not False or data["production_ready"] is not False
            or data["can_export_gauge"] is not (name == "plan-fit")):
        yield f"{prefix}未通过，试件权限或实测标记错误"

    # S2 starts at (49, 34). J2.1's closest corner is (52.19-.85, 35-.85).
    # Reserve includes a .0508 corner radius, a 5.7 head, .25 offset and .20 gap.
    radius = .0508 + 5.7 / 2 + .25 + .20
    threshold = math.sqrt(radius**2 - 2.34**2) - .15
    first_step = math.ceil(threshold * 20) / 20
    # Expected picks are fixed by the public sample, not read back from its report.
    picks = (("minimal", first_step, 6, 14.3), ("margin", 4, 6, 12), ("cooling", 4, 5, 16))
    for item, (goal, stroke, height, sink) in zip(data["choices"], picks, strict=True):
        plane = math.sqrt(2.34**2 + (.15 + stroke)**2) - radius
        stack = max(16.6, 3.9 + sink)
        top = 27.3 - 1.6 - height - stack - .2
        bottom = height - 2.6 - 1.2 - .2
        wanted = dict(travel_mm=stroke, margin_mm=plane, sink_mm=sink, stack_mm=stack,
                      height_mm=height, top_mm=top, bottom_mm=bottom,
                      weakest_mm=min(plane, top - .5, bottom - .5))
        if (item["goal"] != goal or item["nearest"] != "J2.1"
                or item["moves"] != [dict(ref="S2", direction="down", shift_mm=stroke,
                                          x_mm=49, y_mm=34-stroke)]):
            yield f"{prefix}未通过，{goal} 方向、落点或最近对象有误"
        for key, value in wanted.items():
            if not near(item[key], value):
                yield f"{prefix}未通过，{goal} {key} 与样例尺寸不符"

    heat = data["heat"]
    if name == "plan-closed":
        if heat["kind"] != "sealed" or any(heat[k] is not None for k in ("nominal", "doubled", "capacity_w")):
            yield f"{prefix}未通过，密闭盒不能沿用通风结果"
        return
    # Air carries all heat in this exercise. This predicts air rise only.
    watts = 36 if name == "plan-hot" else 18
    per_flow = 1.2 * 1007 / 3600
    if heat["kind"] != "vented" or not near(heat["capacity_w"], 6 * per_flow * 10):
        yield f"{prefix}未通过，通风条件不符"
    for field, power in (("nominal", watts), ("doubled", 2 * watts)):
        required = power / (per_flow * 10)
        wanted = dict(power_w=power, rise_k=10, measured_m3h=6, required_m3h=required,
                      margin_m3h=6-required, estimated_rise_k=power/(6*per_flow))
        row = heat[field]
        if row["status"] != ("short" if required > 6 else "estimate"):
            yield f"{prefix}未通过，{field} 风量判断错误"
        for key, value in wanted.items():
            if not near(row[key], value):
                yield f"{prefix}未通过，{field} {key} 与通风工况不符"


def check_plan(name, code, out):
    try:
        _, expected, status, _ = PLANS[name]
        data = json.loads((out/"plan.json").read_bytes())["result"]
        pieces = {p.name for p in out.glob("*.stl")}
        yield from check_demo_physics(name, data)
        if code != expected or data["status"] != status or data["production_ready"]:
            yield f"{name} 结论、退出码或实物标记与验收表不符"
        if not (out/"方案对比.html").is_file() or data["physical"] != "pending":
            yield f"{name} 缺少方案对比报告或误标实测"
        if name == "plan-fit":
            first, margin, tall = data["choices"]
            if (pieces != {"stack-gauge.stl", "spacer-gauge.stl", "support-map.stl"}
                    or not (out/"待测记录.csv").is_file() or first["travel_mm"] != 2.25
                    or round(margin["weakest_mm"], 3) != 1.413 or tall["sink_mm"] != 16
                    or data["heat"]["doubled"]["status"] != "short"):
                yield "plan-fit 选件或打印资料不符"
            review = data["changes_review"]
            if (review["fixed"] != ["S1"] or review["board"]["holes"] != 4
                    or review["board"]["marks"] != 20 or review["reset"] != ["flow"]
                    or len(review["moved"]) != 1 or review["moved"][0]["ref"] != "S2"
                    or review["moved"][0]["from_mm"] != [49, 34]
                    or review["moved"][0]["to_mm"] != [49, 30]
                    or review["moved"][0]["before_nearest"] != "JP2.2"
                    or review["moved"][0]["after_nearest"] != "J2.1"):
                yield "plan-fit 改动复核证据与示例不符"
        elif pieces or (out/"试装预检.json").exists() or data.get("changes_review") is not None:
            yield f"{name} 受阻或缺条件时不得夹带试件"
        elif name == "plan-hot" and (data["blockers"] != ["airflow"] or
                                   round(data["heat"]["nominal"]["margin_m3h"], 3) != -4.725):
            yield "plan-hot 未正确提示 36 W 有效风量不足"
        elif name == "plan-closed" and (data["missing"] != ["sealed_test"] or data["heat"]["nominal"]):
            yield "plan-closed 应停止通风估算并补量密闭工况"
    except (OSError, ValueError, KeyError, IndexError, TypeError, OverflowError) as exc:
        yield f"{name} 缺少可复核结果 {exc}"


def exercise_plans(root, prefix, folder):
    for name, (inputs, code, _, _) in PLANS.items():
        out = Path(folder)/name
        try:
            run = subprocess.run([*prefix, "plan", *inputs.split(), "--output", str(out)],
                                 cwd=root, capture_output=True, timeout=90)
            problems = list(check_plan(name, run.returncode, out))
            if not problems:
                repeat = subprocess.run([*prefix, "plan", "--check", str(out)], cwd=root,
                                        capture_output=True, timeout=90)
                if repeat.returncode != code or json.loads(repeat.stdout) != json.loads(run.stdout):
                    problems.append(f"{name} 复算不一致")
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            yield f"{name} 复算失败 {exc}"
            continue
        if not problems:
            print(f"{name} 退出码 {code}，报告和试件复算一致", flush=True)
        yield from problems


def check_field(name, code, out, result):
    """Check external reference values even when the report and replay agree."""
    def near(x, target):
        return type(x) in (int, float) and math.isclose(x, target, abs_tol=1e-8, rel_tol=0)

    try:
        record = json.loads((out/"复算.json").read_bytes())
        if (code != FIELD[name][1] or record["result"] != result
                or result["production_ready"] is not False or result["sample"] is not (name != "field-blank")):
            yield f"{name} 退出码、报告、练习或放行标志不符"
            return
        if name in ("field-board", "field-cut", "field-lid", "field-lip"):
            lid = name in ("field-lid", "field-lip")
            stage = "lid" if lid else "board"
            trim = {"field-cut": 2., "field-lip": 2.7}.get(name)
            before = result["before"]
            hit = before["stages"][stage]["first_contact"]
            # H + lower moving face - upper fixed face. Reverse the faces at exit.
            entry, exit_at, end = (30+5-9.302, 30+5.2-9.177, 9.177-5.2) if lid else (
                32+6-17, 32+7.6-15, 15-7.6)
            if (before["status"] != "blocked" or before["missing"] or not before["final_clear"]
                    or (hit["moving"], hit["fixed"]) != (("折边", "J1") if lid else ("PCB", "左筋"))
                    or not near(hit["contact_mm"], entry) or not near(hit["exit_mm"], exit_at)
                    or not near(hit["end_gap_mm"], end) or not near(result["suggested_mm"], 2.7 if lid else 1.9)):
                yield f"{name} 初触、离开、终点净距或退让下限不符"
            expected = {"装入输入.json", "复算.json", "装入复查.html"}
            if trim is not None:
                expected.update(("试改输入.json", "局部退让.dxf"))
                after = result["after"]
                if (after["status"] != "clear" or not near(result["selected_mm"], trim)
                        or not near(after["stages"][stage]["closest"]["min_gap_mm"], .7 if lid else .8)):
                    yield f"{name} 退让后的净距不符"
            if record["adopt"] != trim or {p.name for p in out.iterdir()} != expected:
                yield f"{name} 未区分原状报告和采用试改后的出图"
        else:
            if {p.name for p in out.iterdir()} != {"温升记录.csv", "复算.json", "温升对照.html"}:
                yield f"{name} 温升对照文件缺失或多余"
            air, surface = result["air"], result["surface"]
            if name == "field-blank":
                if result["status"] != "pending" or air or surface or record["confirmed"] is not False:
                    yield "空表不应带确认或温升结论"
                return
            if (result["status"] != "compared" or surface["values_k"] != [18,20,19,13,14,12]
                    or surface["differences_k"] != [-5,-6,-7] or surface["mean_delta_k"] != -6
                    or surface["error_bound_k"] != 2):
                yield f"{name} 三轮表面温升、平均差或误差界限不符"
            if name == "field-air" and (air["values_k"] != [12,13,11,8,11,7]
                    or not near(air["mean_b_k"], 26/3) or air["above_limit"] != ["A1","A2","A3","B2"]
                    or air["limit_k"] != 10 or air["verdict"] != "uncertain"):
                yield "空气温升平均值掩盖单轮超标或仪表误差"
            if name == "field-sealed" and air is not None:
                yield "密闭练习不能给出空气温升结论"
    except (OSError, KeyError, IndexError, TypeError, ValueError) as exc:
        yield f"{name} 复查记录不完整 {exc}"


def exercise_field(root, prefix, folder):
    for name, (args, _, _) in FIELD.items():
        out = Path(folder)/name
        try:
            run = subprocess.run([*prefix, "field", *args.split(), "--output", str(out)],
                                 cwd=root, capture_output=True, timeout=90)
            result = json.loads(run.stdout)
            problems = list(check_field(name, run.returncode, out, result))
            if not problems:
                repeat = subprocess.run([*prefix, "field", "check", str(out)], cwd=root,
                                        capture_output=True, timeout=90)
                if repeat.returncode or json.loads(repeat.stdout) != result:
                    problems.append(f"{name} 独立回读与初算不符")
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            yield f"{name} 复查失败 {exc}"
            continue
        if not problems:
            print(f"{name} 退出码 {run.returncode}，关键数值和报告回读一致", flush=True)
        yield from problems


# These are requests to the real offline stdio server. No external model is involved.
TOOLS = {"list_boards", "check_board", "check_cooling", "fit_stack", "compare_boards",
         "review_retrofit", "compare_installations"}
REJECTIONS = {"sealed-power": "密闭", "stale": "改变", "without-permission": "确认",
              "second-only": "first_move", "zero": "maximum_mm", "too-far": "maximum_mm"}


def mcp_cases():
    def move(length):
        return dict(support="S2", direction="down", maximum_mm=length)

    demo = dict(board_id="demo")
    local = dict(board_id="local:旧盒.json")
    saved = dict(local, use_saved_conditions=True, first_move=move(4), other_height_mm=16.6)
    return {
        "fit": demo, "hot": dict(demo, power_w=36), "closed": dict(demo, sealed=True),
        "sealed-power": dict(demo, sealed=True, power_w=36),
        "short": dict(demo, first_move=move(2.248)), "just": dict(demo, first_move=move(2.249)),
        "stale": dict(demo, expected_snapshot="1"*64), "locked": local,
        "without-permission": dict(local, power_w=18), "second-only": dict(local, second_move=move(4)),
        "saved-fit": saved, "saved-hot": dict(saved, power_w=36), "saved-closed": dict(saved, sealed=True),
        "zero": dict(saved, first_move=move(0)), "too-far": dict(saved, first_move=move(5.01)),
        "repeat": demo,
    }


def call_mcp(command, base):
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        folder = Path(tmp)
        record = folder/"旧盒.json"
        original = (base/"plan-fit"/"原始预检.json").read_bytes()
        record.write_bytes(original)
        init = dict(protocolVersion="2025-11-25", capabilities={}, clientInfo=dict(name="check", version="1"))
        requests = [dict(id=1, method="initialize", params=init), dict(method="notifications/initialized"),
                    dict(id=2, method="tools/list", params={})]
        for i, arguments in enumerate(mcp_cases().values(), 3):
            requests.append(dict(id=i, method="tools/call",
                                 params=dict(name="compare_installations", arguments=arguments)))
        wire = "".join(json.dumps(dict(jsonrpc="2.0", **q), ensure_ascii=False)+"\n" for q in requests)
        p = subprocess.run([*command, "--records", folder], input=wire, encoding="utf8", cwd=folder,
                           capture_output=True, timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if p.returncode or p.stderr:
            raise ValueError(f"工具进程异常，退出码 {p.returncode}。请核对版本和启动参数。")
        if list(folder.iterdir()) != [record] or record.is_symlink() or record.read_bytes() != original:
            raise ValueError("只读调用后，临时记录目录的内容发生变化")
        return [json.loads(line) for line in p.stdout.splitlines()]


def verify_mcp(rows, base):
    cases = mcp_cases()
    if (len(rows) != len(cases)+2 or
            any(r.get("jsonrpc") != "2.0" or type(r.get("id")) is not int or r["id"] != i
                or "error" in r or "result" not in r
                for i, r in enumerate(rows, 1))):
        raise ValueError("响应缺项、乱序或出现协议错误")
    handshake = rows[0]["result"]
    if (handshake["protocolVersion"] != "2025-11-25" or handshake["serverInfo"]["name"] != "hesun"
            or not handshake["serverInfo"]["version"]):
        raise ValueError("初始化结果无法确认协议、工具名称或版本")
    tools = rows[1]["result"]["tools"]
    if (len(tools) != len(TOOLS) or {t["name"] for t in tools} != TOOLS or
            any(t["annotations"]["readOnlyHint"] is not True for t in tools)):
        raise ValueError("只读工具清单变化，请审核权限")
    data = {}
    for (name, inputs), row in zip(cases.items(), rows[2:], strict=True):
        answer = row["result"]
        if len(answer["content"]) != 1 or answer["content"][0]["type"] != "text":
            raise ValueError(f"{name} 应只返回一份可核对的文本")
        text = answer["content"][0]["text"]
        if name in REJECTIONS:
            if answer["isError"] is not True or REJECTIONS[name] not in text or "structuredContent" in answer:
                raise ValueError(f"{name} 应明确拒绝，不能返回试装结论")
            continue
        d = data[name] = answer["structuredContent"]
        if (answer["isError"] is not False or json.loads(text) != d or d["board_id"] != inputs["board_id"]
                or d["used_saved_conditions"] is not (name != "locked")
                or any(d[key] is not False for key in ("production_ready", "files_written", "thermal_verified"))):
            raise ValueError(f"{name} 响应、记录权限或实测标记有误")
    for kind in ("fit", "hot", "closed"):
        report = json.loads((base/("plan-"+kind)/"plan.json").read_bytes())["result"]
        for key in ("status", "heat", "blockers", "missing", "choices", "positions", "can_export_gauge"):
            for name in (kind, "saved-"+kind):
                if type(data[name][key]) is not type(report[key]) or data[name][key] != report[key]:
                    raise ValueError(f"{name} 的 {key} 与离线方案不符")
    locked = data["locked"]
    if (locked["positions"]["tested"] != 1 or locked["choices"] or "dimensions" not in locked["missing"]
            or locked["can_export_gauge"] is not False):
        raise ValueError("未确认记录时应锁定支点，提示补量")
    a, b = data["short"], data["just"]
    if (a["status"] != "blocked" or a["blockers"] != ["travel"] or a["can_export_gauge"] is not False
            or b["status"] != "trial_only" or b["positions"]["least"]["travel_mm"] != 2.249
            or b["can_export_gauge"] is not True):
        raise ValueError("行程 2.248 和 2.249 mm 的临界判定有误")
    if data["repeat"] != data["fit"]:
        raise ValueError("连续提问后返回同一工况，结果有变化")


def exercise_mcp(root, base, exe, mcp_exe):
    commands = {"源码": [sys.executable, "-I", "-B", "-X", "utf8", root/"run.py", "mcp"]}
    if exe:
        commands["便携版"] = [exe.resolve(), "mcp"]
    if mcp_exe:
        commands["独立工具"] = [mcp_exe.resolve()]
    first = None
    for label, command in commands.items():
        try:
            rows = call_mcp(command, base)
            verify_mcp(rows, base)
            if first is not None and first != rows:
                raise ValueError("工具列表、版本或响应与源码不一致")
            first = rows
            print(f"{label} MCP 通过 16 项离线复查，含 6 项预期拒绝。", flush=True)
        except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, subprocess.TimeoutExpired) as exc:
            yield f"{label} MCP 复查失败 {exc}"


def exercise_replay(root, prefix, out):
    """Use the published replay command. Never alter the original or a visitor's files."""
    def run(record):
        return subprocess.run([*prefix, "adapt", "replay", "--stl", "samples/curved/dome.stl",
                               "--record", str(record)], cwd=root, capture_output=True, timeout=180)

    try:
        clean = run(out)
        if clean.returncode != 0 or json.loads(clean.stdout)["decision"] != "frame":
            yield "adapt replay 未能从样例上盖复算支架"
            return
        # out is a new sample inside exercise's TemporaryDirectory. Preserve the known good result.
        altered = out.with_name("altered-frame")
        shutil.copytree(out, altered, symlinks=True)
        part = altered / "frame.stl"
        if part.is_symlink() or not part.is_file():
            yield "复查样例需要普通的 frame.stl 文件"
            return
        body = bytearray(part.read_bytes())
        body[100] ^= 1
        part.write_bytes(body)
        bad = run(altered)
        if bad.returncode != 2 or b"frame.stl" not in bad.stderr:
            yield "adapt replay 未准确拒绝被改动的 frame.stl"
            return
        again = run(out)
        if again.returncode != 0 or json.loads(again.stdout) != json.loads(clean.stdout):
            yield "adapt replay 拒绝改动件后，原件复算结果不一致"
            return
        print("adapt replay 原支架复算 → 改动副本拒绝 → 原支架再复算，退出码 0 / 2 / 0", flush=True)
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError, IndexError) as exc:
        yield f"adapt replay 无法复核 {exc}"


def exercise(root, exe, mcp_exe=None):
    # Never execute command text read from Markdown. Use isolated output for every run.
    prefix = [str(exe.resolve())] if exe else [sys.executable, "-B", "-X", "utf8", "run.py"]
    with tempfile.TemporaryDirectory(prefix="hesun-review-") as folder:
        yield from exercise_field(root, prefix, folder)
        problems = list(exercise_plans(root, prefix, folder))
        yield from problems
        if not problems:
            yield from exercise_mcp(root, Path(folder), exe, mcp_exe)
        for name, (inputs, code, _) in CASES.items():
            out = Path(folder) / name
            try:
                result = subprocess.run([*prefix, "adapt", "run", "--sample", *inputs.split(),
                                         "--output", str(out)], cwd=root, capture_output=True, timeout=180)
            except (OSError, subprocess.TimeoutExpired) as exc:
                yield f"{name} 运行失败 {exc}"
                continue
            problems = list(check_case(name, result.returncode, out))
            if not problems:
                print(f"{name} 退出码 {code}，结果文件符合目标验收表", flush=True)
            yield from problems
            if name == "test-frame" and not problems:
                yield from exercise_replay(root, prefix, out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--materials-only", action="store_true")
    parser.add_argument("--exe", type=Path, help="用便携版的 BoardShellCLI.exe 复核")
    parser.add_argument("--mcp-exe", type=Path, help="同时对照独立构建的 HesunMCP.exe")
    args = parser.parse_args()
    errors = list(materials(args.root))
    if not args.materials_only and not errors:
        errors.extend(exercise(args.root.resolve(), args.exe, args.mcp_exe))
    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        return 1
    print("README、验收条目及演示说明格式通过。实物、播放和评审状态须另验。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
