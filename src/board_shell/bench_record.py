"""Portable work-order inputs, independent checks and deterministic replay."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from . import __version__
from .bench import evaluate, alternative
from .bench_fit import inspect, blank
from .bench_geometry import STEPS
from .core import ValidationError
from .design_review import format_mm
from .input_guard import read_object
from .layout_project import as_bytes
from .service_project import fingerprint, digest
from .tray import read_tray, coupon_bytes

SCHEMA = "board-shell/bench-1"
DOCUMENT = "装配工单.json"
SHEET = "装配复核.html"
COUPON = "front-coupon.stl"
STATE = {"blocked": "受阻", "clear": "净距满足", "pending": "尺寸待核"}
ROWS = ("wire1", "wire2", "drive1", "drive2", "return1", "return2", "rib")


def label(key):
    return "横筋静态" if key == "rib" else ("左位" if key[-1] == "1" else "右位")+" · "+STEPS[key[:-1]]


def entry(board, key):
    return board["static"] if key == "rib" else board["steps"][key]


def rows(report):
    return [k for k in ROWS if k != "rib" or report["rib"]]


def worst(report):
    return min(((key, k) for key in rows(report) for k in "AB"),
               key=lambda pair: entry(report["boards"][pair[1]], pair[0])["margin"])


def mm(x):
    return format_mm(x)


def impact(r):
    c = r["changes"]
    a, b = r["boards"].values()
    old, new = r["original"], r["window"]
    def size(w):
        return f"{w[2]-w[0]:.2f} × {w[3]-w[1]:.2f}"
    def risky(board):
        return "、".join(label(k) for k in board["blocked"]) or "未见阻挡"
    def smallest(board, key):
        return mm(min(board[key].values()))
    return [
        ("板框与安装孔", f'{c["mounts_kept"]} 孔', "保持", "沿用装配基准"),
        ("端子中心 X", mm((a["face"][0]+a["face"][2])/2), mm((b["face"][0]+b["face"][2])/2),
         f'ΔX {c["changed"][0]["dx_mm"]:+.3f}，复查两极'),
        ("原窗最小余量", smallest(a, "original"), smallest(b, "original"), size(old)),
        ("共窗最小余量", smallest(a, "revised"), smallest(b, "revised"), size(new)),
        ("操作与横筋", risky(a), risky(b), "复核实际工装和顺序"),
        ("前窗试件", "共用", "共用", "改窗需换件" if old != new else "未改窗"),
    ]


def create(base, settings, form=None):
    report = evaluate(base, settings)
    form = deepcopy(blank() if form is None else form)
    findings = inspect(report, form)
    value = dict(schema=SCHEMA, version=__version__, result=report,
                 suggestion=alternative(base, settings), form=form, observations=findings)
    return dict(value, checksum=fingerprint(value))


def load_json(path):
    p = Path(path)
    if p.stat().st_size > 2*1024*1024:
        raise ValidationError("工单或设置超过 2 MB。")
    return read_object(p.read_bytes(), "装配工单或设置")


def replay(base, path):
    saved = load_json(path)
    try:
        if saved["schema"] != SCHEMA or saved["result"]["basis"] != base.stamp:
            raise ValidationError("工单与本次 A/B 来源或排布不符。请打开原设计工程，勿沿用本次读数。")
        fresh = create(base, saved["result"]["settings"], saved["form"])
        # 0.9.2 and 0.9.3 share the unmodified work-order calculation.
        # Recreate the previous label and checksum, then compare every field.
        if __version__ == "0.9.3" and saved.get("version") == "0.9.2":
            fresh.pop("checksum")
            fresh["version"] = "0.9.2"
            fresh["checksum"] = fingerprint(fresh)
        if fingerprint(fresh) != fingerprint(saved):
            raise ValidationError("工单与复算结果不一致，请使用原始工单。")
    except (KeyError, TypeError, RecursionError) as exc:
        raise ValidationError("工单缺少必需字段或记录格式错误。") from exc
    return fresh


def export(base, settings, form, destination):
    from .bench_print import render
    target = Path(destination)
    if target.exists():
        raise ValidationError("请为本次工单选择新目录，原有记录不会覆盖。")
    doc = create(base, settings, form)
    coupon = coupon_bytes(read_tray(base.scene.proof.path)[0])[0]
    if digest(coupon) != doc["result"]["trial_sha256"]:
        raise ValidationError("复算试件与当前前窗不一致。")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent, prefix=".bench-") as tmp:
        stage = Path(tmp)/"job"
        stage.mkdir()
        for name, data in [(DOCUMENT, as_bytes(doc)), (COUPON, coupon), (SHEET, render(doc).encode("utf-8"))]:
            (stage/name).write_bytes(data)
        verify(base, stage/DOCUMENT)
        base.verify()
        if target.exists():
            raise ValidationError("目录已被占用，请另选位置。")
        stage.rename(target)
    return doc


def verify(base, path):
    from .bench_print import render
    doc = replay(base, path)
    root = Path(path).parent
    for name, expected in [(COUPON, doc["result"]["trial_sha256"]), (SHEET, digest(render(doc).encode("utf-8")))]:
        p = root/name
        if not p.is_file() or p.stat().st_size > 64*1024**2 or digest(p.read_bytes()) != expected:
            raise ValidationError(f"{name} 缺失或与工单不一致。")
    return doc
