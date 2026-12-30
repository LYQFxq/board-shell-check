"""Offline review of the material shipped with the independent contest project."""
import argparse
import hashlib
import json
import math
import re
import subprocess
import tempfile
from pathlib import Path
import sys
from urllib.parse import urlsplit

TOPIC = "#嘉立创EDA AI生态热身赛"


CASES = {
    "test-hot": ("cool --no-change --drop 3 --hot U2 --sink-size 18 12 22 --power 8 --rise 12 --flow 1", 3, "15.9"),
    "test-fit": ("cool --no-change --drop 3 --hot U2 --sink-size 18 12 14 --power 8 --rise 12 --flow 2.4", 0, "9.93"),
    "test-stop": ("bump --drop 3 --frame --avoid 21 21 8 8", 3, "frame.stl"),
}
PLANS = {
    "plan-fit": ("--demo", 0, "trial_only", "1.413"),
    "plan-hot": ("--demo --power 36", 3, "blocked", "4.725"),
    "plan-closed": ("--demo --sealed", 4, "measure", "密闭"),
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
    for name, (args, rc, _, signal) in PLANS.items():
        command = "run.py plan " + args + " --output " + name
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


def exercise(root, exe):
    # Never execute command text read from Markdown. Use isolated output for every run.
    prefix = [str(exe.resolve())] if exe else [sys.executable, "-B", "-X", "utf8", "run.py"]
    with tempfile.TemporaryDirectory(prefix="hesun-review-") as folder:
        yield from exercise_plans(root, prefix, folder)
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--materials-only", action="store_true")
    parser.add_argument("--exe", type=Path, help="用便携版的 BoardShellCLI.exe 复核")
    args = parser.parse_args()
    errors = list(materials(args.root))
    if not args.materials_only and not errors:
        errors.extend(exercise(args.root.resolve(), args.exe))
    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        return 1
    print("README、验收条目及演示说明格式通过。实物、播放和评审状态须另验。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
