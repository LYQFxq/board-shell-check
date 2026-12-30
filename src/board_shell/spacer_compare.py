"""Compare a finite inventory of shims on one registered set of through holes."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import tempfile

from .core import ValidationError
from .curve_study import _read
from .input_guard import check_destination
from .module_library import val
from .retro_board import pose, posts
from .retro_export import KNOWN_FILES, _digest, _files, _json, publish, replay
from .retro_input import from_snapshot, snapshot
from .retro_options import air
from .retrofit import Result, _CoverBatch, study

SCHEMA = "board-shell/spacers-1"
LOCKED_SCHEMA = "board-shell/spacers-2"
PARAMS = {"spacers", "floor_z", "max_edits", "reserve", "power", "rise", "flow"}


@dataclass
class Comparison:
    report: dict
    best: Result | None


def parameters(*, spacers, floor_z, max_edits, power, rise, flow=None, reserve=0., tolerance=None):
    if not isinstance(spacers, (list, tuple)) or not 1 <= len(spacers) <= 12:
        raise ValidationError("请给出 1 至 12 个隔套高度。")
    sizes = sorted(val(h, "隔套高度", .3, 10.) for h in spacers)
    if any(b-a < .001-1e-9 for a, b in zip(sizes, sizes[1:])):
        raise ValidationError("隔套高度重复或相差不足 0.001 mm。")
    if type(max_edits) is not int or not 0 <= max_edits <= 10000:
        raise ValidationError("最多改动处数应为非负整数，填 0 表示不许改壳。")
    if power is None:
        raise ValidationError("请填写整机发热功率。")
    heat = air(power, rise, flow)
    output = dict(spacers=sizes, floor_z=val(floor_z, "底盖内表面 Z"),
                max_edits=max_edits, reserve=val(reserve, "附加预留", 0., 20.),
                power=heat["power_w"], rise=heat["rise_k"], flow=heat.get("measured_m3h"))
    if tolerance is not None:
        from .tolerance_fit import validate
        if max_edits:
            raise ValidationError("偏差复核须锁定上盖，请把最多改动处数设为 0。")
        output["tolerance"] = validate(tolerance)
    return output


def seating(r):
    """Do not invent a datum for an adapter, unknown pin or uneven set of posts."""
    if r["options"].get("frame") or r["options"].get("pad"):
        raise ValidationError("支架和导热接触方案不能用等高隔套替代，请单独复核。")
    board = r["board"]
    if board.get("blank") or board["missing"] or len(board["items"]) < 2:
        raise ValidationError("请先补齐器件包络和背面尺寸，不能用裸板选隔套。")
    if r["conflicts"]:
        raise ValidationError("元件包络相互重叠，请先核对板上尺寸。")
    hot = r["options"]["hot"]
    if hot and not any(x["ref"] == hot for x in board["items"][1:]):
        raise ValidationError("热源位号不在当前板上。")
    if not r["mounts"]["aligned"]:
        raise ValidationError("安装孔尚未对齐原柱，请先对孔。")
    found = posts(r["features"])
    heights = [found[p["post"]-1]["z_mm"] for p in r["mounts"]["pairs"]]
    if max(heights)-min(heights) > .01:
        raise ValidationError("配对柱端不等高，需逐孔量测，不能共用一种隔套。")
    return min(heights)


def _closest(check):
    rows = [x for x in check["rows"] if x.get("margin_mm") is not None]
    if not rows:
        return None
    v = min(rows, key=lambda x: x["margin_mm"])
    return dict(ref=v["ref"], margin_mm=v["margin_mm"])


def _row(result, h, p):
    r, files = result.report, result.files
    sink, seats = r["sink"], r["seats"]
    changes = r["changes"]
    bottom = min(result.board.items, key=lambda x: x["box"][2])
    clearance = bottom["box"][2]-p["floor_z"]
    blocked = []
    # LockedFit checks the worst floor with the same round-off allowance as
    # its interval endpoints. Keep the nominal v1 comparison byte-compatible.
    if "tolerance" not in p and clearance < r["required_mm"]:
        blocked.append("floor")
    if len(changes) > p["max_edits"]:
        blocked.append("budget")
    if r["decision"] not in ("retain", "relieve"):
        blocked.append("shell")
    else:
        if (seats.get("count") != len(result.board.holes)
                or abs(seats.get("height_mm", -1)-h) > .001
                or any(abs(s["gap_mm"]-h) > .01 for s in seats.get("locations", ()))
                or "spacer.stl" not in files):
            blocked.append("seat")
        if not {"gauge.stl", "mockup.stl"} <= files.keys() or (changes and "cover.stl" not in files):
            blocked.append("parts")
        if r["options"].get("sink_size"):
            if sink.get("status") != "fits" or "sink-gauge.stl" not in files:
                blocked.append("sink")
        elif r["options"]["hot"] and sink.get("height_mm") is None:
            blocked.append("hot")
        if r["accessory"] and not r["accessory"].get("options"):
            blocked.append("module")
    if r["air"]["status"] != "estimate":
        blocked.append("air_"+r["air"]["status"])
    return dict(spacer_mm=h, bottom_mm=clearance, lowest_z_mm=bottom["box"][2], lowest=bottom["ref"],
                edits=len(changes), changes=changes, removed_mm3=r["removed_mm3"],
                decision=r["decision"], closest=_closest(r["after"]), before=_closest(r["before"]),
                seat_count=seats.get("count"), sink_cap_mm=sink.get("height_mm"),
                sink_rotation=sink.get("rotation"), blocked=blocked)


def _alternative(locked, batch, source, options, params, post_z, progress):
    """Run the ordinary selection checks again. Do not publish substituted parts."""
    from .tolerance_fit import LockedFit
    tried = set()
    for height, spacer, board in locked.lower_sinks(progress):
        if (height, spacer) in tried:
            continue
        tried.add((height, spacer))
        revised = dict(options, sink_size=[*options["sink_size"][:2], height])
        fresh = LockedFit(batch, board, post_z, revised, params)
        test = study(source, board, **fresh.for_stock(revised, spacer), _batch=batch)
        row = _row(test, spacer, params)
        if row["blocked"]:
            continue
        fresh.screen(test, row)
        if not row["blocked"]:
            return dict(spacer_mm=spacer, height_mm=height, rotation=row["sink_rotation"],
                        clearance_mm=row["worst"]["sink_mm"], bottom_mm=row["bottom_mm"])
    return None


def _named(result, name, digest):
    # Display-only basename, exactly as in the original analysis. Never used as a path.
    if (not isinstance(name, str) or not name or len(name) > 255 or Path(name).name != name
            or any(ord(c) < 32 for c in name)):
        raise ValidationError("原壳显示名称无效。")
    if result.report["before"]["source_sha256"] != digest:
        raise ValidationError("原壳内容已变化，请重新计算。")
    for key in ("before", "after"):
        if result.report[key]["source_sha256"] == digest:
            result.report[key]["source"] = name
    return result


def compare(source, base, *, spacers, floor_z, max_edits, power, rise, flow=None,
            reserve=0., tolerance=None, progress=None, collect=None, _batch=None):
    p = parameters(spacers=spacers, floor_z=floor_z, max_edits=max_edits,
                   power=power, rise=rise, flow=flow, reserve=reserve, tolerance=tolerance)
    r = base.report
    digest = _digest(source)
    if digest != r["before"]["source_sha256"] or r["board"] != snapshot(base.board):
        raise ValidationError("原壳或当前板位与记录不一致，请重新校核。")
    z = seating(r)
    options = dict(r["options"], mode="fixed", drop=0., gap=r["required_mm"]+p["reserve"],
                   power=p["power"], rise=p["rise"], flow=p["flow"])
    # The UI may already have decoded this cover while computing the baseline.
    # Always check the disk digest above and again after the last candidate.
    batch = _batch
    if batch is None:
        if progress:
            progress("正在准备上盖和各档共用的三角网格…")
        batch = _CoverBatch(source, options["units"], options["part"])
    if batch.mesh["source_sha256"] != digest:
        raise ValidationError("上盖已变化，请重新载入。")
    locked = None
    if tolerance is not None:
        from .tolerance_fit import LockedFit
        options["allow"] = False
        locked = LockedFit(batch, base.board, z, options, p)
    heat = air(p["power"], p["rise"], p["flow"])
    heat["minimum_rounded_up_m3h"] = math.ceil(heat["required_m3h"]*100)/100
    best = rank = chosen_cover = None
    rows = []
    for n, h in enumerate(p["spacers"], 1):
        if progress:
            progress(f"隔套 {h:g} mm · 正在复核第 {n}/{len(p['spacers'])} 个板位…")
        actual = pose(base.board, z=z-base.board.pcb["box"][5]-h)
        trial_options = locked.for_stock(options, h) if locked else options
        candidate = _named(study(source, actual, **trial_options, _batch=batch), r["before"]["source"], digest)
        row = _row(candidate, h, p)
        if locked:
            locked.screen(candidate, row)
        if collect is not None:
            collect(candidate, row, batch.mesh, batch.last_cover)
        rows.append(row)
        if row["blocked"]:
            continue
        key = row["edits"], row["removed_mm3"], -row["bottom_mm"], h
        if rank is None or key < rank:
            best, rank, chosen_cover = candidate, key, batch.last_cover
    alternate = None
    if locked and not best and locked.retained:
        alternate = _alternative(locked, batch, source, options, p, z, progress)
    if best and best.report["changes"]:
        if progress:
            progress("正在生成选定档位改前、改后的局部试件…")
        batch.finish(best, chosen_cover)
    if _digest(source) != digest:
        raise ValidationError("对比过程中原壳内容已变化，已停止选型。")
    baseline = dict(label=base.board.label, source=r["before"]["source"],
                    input=r["input"], options=r["options"], board=r["board"],
                    changes=r["changes"], edits=len(r["changes"]), removed_mm3=r["removed_mm3"],
                    decision=r["decision"], air=r["air"], z_mm=z, closest=_closest(r["after"]))
    document = dict(schema=SCHEMA, source_sha256=digest, baseline=baseline, parameters=p,
                    required_mm=options["gap"], air=heat, rows=rows,
                    selected_mm=rank[-1] if rank is not None else None,
                    status="trial" if best else "blocked", physical="pending")
    if locked:
        document.update(schema=LOCKED_SCHEMA, ranges=locked.ranges, notes=locked.notes,
                        alternative=alternate, section=locked.section)
    return Comparison(json.loads(_json(document)), best)


def _pages(result):
    from .spacer_report import html
    return {"compare.json": _json(result.report), "compare.html": html(result.report).encode("utf8")}


def _check_files(dest, files):
    for name, data in files.items():
        path = dest/name
        if (path.is_symlink() or not path.is_file() or path.stat().st_size != len(data)
                or _digest(path) != hashlib.sha256(data).hexdigest()):
            raise ValidationError(f"隔套对比中的 {name} 已变化，请从原始输入重新生成。")
    for child in dest.iterdir():
        if child.name.casefold() in KNOWN_FILES and child.name not in files:
            raise ValidationError(f"混入了其它方案的 {child.name}，请另存后再复核。")


def export_comparison(result, source, folder):
    dest = Path(folder).absolute()
    if dest.exists() or dest.is_symlink():
        raise ValidationError("对比目录已存在，请换一个新目录，旧结果会保留。")
    check_destination(dest, [source])
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="spacers-", dir=dest.parent) as tmp:
        stage = Path(tmp)/"new"
        stage.mkdir()
        if result.best:
            publish(result.best, source, stage/"trial")
        pages = _pages(result)
        for name, data in pages.items():
            (stage/name).write_bytes(data)
        _check_files(stage, pages)
        if _digest(source) != result.report["source_sha256"]:
            raise ValidationError("原壳内容已变化，已取消导出。")
        stage.rename(dest)
    return dest/"compare.html"


def verify_comparison(source, original, folder, progress=None):
    dest = Path(folder)
    if dest.name == "compare.json" and dest.is_file():
        dest = dest.parent
    doc = _read(dest/"compare.json", "隔套对比记录")
    p, baseline = doc.get("parameters"), doc.get("baseline")
    schema = doc.get("schema")
    if schema == LOCKED_SCHEMA:
        if not isinstance(p, dict) or not isinstance(p.get("tolerance"), dict):
            raise ValidationError("缺失隔套偏差记录。")
        keys = PARAMS | {"tolerance"}
    else:
        keys = PARAMS
    if (schema not in (SCHEMA, LOCKED_SCHEMA) or not isinstance(p, dict) or set(p) != keys
            or not isinstance(baseline, dict) or _digest(source) != doc.get("source_sha256")):
        raise ValidationError("请核对原壳与隔套对比记录。")
    if original is not None:
        base = replay(source, original, progress)
    else:
        opts = baseline.get("options")
        keys = {"part", "units", "mode", "gap", "wall", "allow", "module", "power", "rise", "flow", "hot"}
        if not isinstance(opts, dict) or set(opts)-{"drop", "sink_size", "sink_rotation"} != keys:
            raise ValidationError("缺失原始换板条件。")
        base = study(source, from_snapshot(baseline.get("input")), **opts, progress=progress)
        _named(base, baseline.get("source"), doc["source_sha256"])
    expected = compare(source, base, **p, progress=progress)
    _check_files(dest, _pages(expected))
    trial = dest/"trial"
    if trial.is_symlink() or (not expected.best and trial.exists()):
        raise ValidationError("目录混有无效的试装文件，请先另存。")
    if expected.best:
        if not trial.is_dir():
            raise ValidationError("缺少选定的试装目录。")
        _check_files(trial, _files(expected.best))
    return expected
