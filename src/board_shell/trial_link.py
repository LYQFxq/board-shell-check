"""Carry selected source identities through STL generation into datum-based checks."""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import hashlib
import math

from . import __version__
from .cohousing import digest
from .core import ValidationError, _number
from .input_guard import read_object
from .trial import Hole, inspect_part, crop, skeleton
from .trial_output import volume, bounds, READBACK_MM
from .stl import slice_stl


@dataclass(frozen=True)
class Reference:
    files: tuple
    boards: dict
    window: tuple = ()
    front_y: float = 0.
    preset: tuple = ()
    project: tuple = ()
    standoff: float | None = None


def verify(part):
    if part is None:
        return
    files = [(part.path, part.mesh["source_sha256"])]
    if part.reference:
        files.extend(part.reference.files)
        if part.reference.project:
            from .eda import project_matches_snapshot
            if not project_matches_snapshot(*part.reference.project):
                raise ValidationError("原生 PCB 或关联文件已经变化，请回到单板页重新读取。")
    if any(not path.is_file() or digest(path) != sha for path, sha in files):
        raise ValidationError("原模型或关联复核资料已改变，请重新读取后再生成。")


def _load(path, expected=None):
    if path.stat().st_size > 24*1024**2:
        raise ValidationError("复核文件过大，请重新导出。")
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if expected and expected != sha:
        raise ValidationError("共壳复核文件与记录不符，请重新导出。")
    return read_object(raw, "共壳复核"), sha


def _with_reference(part, reference):
    named = []
    for h in part.holes:
        names = []
        for board in reference.boards.values():
            rows = [r for r in board["rows"] if r["panel_id"] == h.source_id]
            if len(rows) != 1 or math.dist(h.xy, (rows[0]["panel_x"], rows[0]["panel_y"])) > .001:
                raise ValidationError("孔位与关联截面不一致，请重新读取。")
            row = rows[0]
            if abs(row["panel_diameter"]-h.diameter) > .001:
                raise ValidationError("关联截面的孔径已改变，请重新读取。")
            names.append(row["name"])
        if len(set(names)) != 1:
            raise ValidationError("两版孔号不一致，不能自动合并。")
        named.append(replace(h, label=names[0]))
    if not named or len({h.label for h in named}) != len(named):
        raise ValidationError("没有可唯一关联的孔，请重新检查孔位配对。")
    return replace(part, holes=tuple(named), reference=reference)


def from_single(part, pcb, panel, config, project):
    """Re-evaluate the current single board without fitting the selected points."""
    from .core import check_geometry
    from .eda import project_matches_snapshot
    if not project_matches_snapshot(project,pcb) or panel.get("source_sha256")!=part.mesh["source_sha256"]:
        raise ValidationError("单板与机械输入版本不一致，请重新执行单板校核。")
    result=check_geometry(pcb,panel,config)
    data=dict(rows=result["rows"],tolerance_mm=result["tolerance_mm"],sha256=pcb["source_sha256"],
              level=part.level,original_status=result["status"])
    matched = {row["panel_id"] for row in result["rows"]}
    selected = tuple(h for h in part.holes if h.source_id in matched)
    if not selected:
        raise ValidationError("单板中配对的孔均不满足试打识别条件，请核对孔型与截面。")
    note = () if len(selected)==len(part.holes)==len(matched) else ("只显示已配对且可识别的孔。",)
    return _with_reference(replace(part,holes=selected,notes=part.notes+note),
                           Reference((),{"PCB":data},project=(Path(project),pcb)))


def from_review(folder):
    """Load just the fixed A/B proof paths. Never follow paths from the JSON."""
    root = Path(folder)
    meta, sha = _load(root/"review.json")
    files = [(root/"review.json", sha)]
    if (meta.get("status") != "pass" or meta.get("units") != "mm" or
            meta.get("schema") != "board-shell-cohousing-report/1"):
        raise ValidationError("仅可关联通过复核的共壳输出，未通过时请先解决设计问题。")
    boards = {}
    try:
        revised = meta["revised_sha256"]
        if meta["files"]["revised-tray.stl"] != revised:
            raise ValidationError("改版壳体与复核清单不一致。")
        for key in ("A", "B"):
            name = f"after-{key}/检查结果.json"
            doc, sha = _load(root/name, meta["files"][name])
            files.append((root/name, sha))
            pcb, panel, checked = doc["pcb"], doc["panel"], doc["result"]
            section = panel["mesh_metadata"]
            if (doc["schema"] != "board-shell-check/report-2" or checked["status"] != "pass" or
                    checked["passed"] is not True or panel["source_sha256"] != revised or
                    section["axis"] != "z" or pcb["source_sha256"] != meta["boards"][key]["sha256"] or
                    pcb["pcb_id"] != meta["boards"][key]["id"] or
                    any(r["passed"] is not True for r in checked["rows"])):
                raise ValidationError(f"{key} 版工程、壳体或配对证明无效。")
            tol = _number(checked["tolerance_mm"], "孔位公差")
            if tol < 0 or tol != doc["config"]["tolerance_mm"] or tol != meta["registration"]["tolerance_mm"]:
                raise ValidationError(f"{key} 版公差不一致。")
            assembly = checked["assembly"]
            port = meta["post_constraints"][key]["port"]
            stack = assembly["stack"]
            if (assembly["passed"] is not True or assembly["port_rows"] != [port]
                    or port["passed"] is not True or port["wall_id"] != "front"
                    or port["opening_uz_mm"] != meta["revised_shell"]["window"]
                    or stack["standoff_mm"] != meta["trial"]["standoff_mm"]
                    or stack["standoff_mm"] != doc["config"]["assembly"]["stack"]["standoff_mm"]):
                raise ValidationError(f"{key} 版前窗或柱高与装配复核不一致，请重新导出。")
            boards[key] = dict(rows=checked["rows"], tolerance_mm=tol,
                               sha256=pcb["source_sha256"], level=section["level_mm"],
                               port=port)
        if boards["A"]["level"] != boards["B"]["level"]:
            raise ValidationError("A 版和 B 版使用了不同的截面。")
        part = inspect_part(root/"revised-tray.stl", "mm", "z", boards["A"]["level"])
        if part.mesh["source_sha256"] != revised or len(part.holes) != 4:
            raise ValidationError("改版壳体或四孔已改变，请重新读取共壳设计。")
        shell = meta["revised_shell"]
        y = shell["inside"][1]-shell["wall"]/2
        start = meta["print"]["origin_mm"]
        preset = tuple(start+[a+s for a, s in zip(start, meta["print"]["print_size_mm"])])
        return _with_reference(part, Reference(tuple(files), boards, tuple(shell["window"]), y, preset,
                                              standoff=_number(meta["trial"]["standoff_mm"],"PCB 隔柱高")))
    except (TypeError, KeyError, IndexError) as exc:
        raise ValidationError("共壳复核资料不完整，请重新导出共壳结果。") from exc


def _compare(rows, source):
    checks = []
    limit = source["tolerance_mm"]
    for row in rows:
        if row["origin"] not in ("mesh","dxf"):
            continue
        matches = [s for s in source["rows"] if s["panel_id"] == row["source_id"]]
        if len(matches) != 1:
            raise ValidationError("配对资料已失效，请复核。")
        base = matches[0]
        delta = [base[coord]-v for coord, v in zip(("pcb_x","pcb_y"), row["measured_uv_mm"])]
        distance = math.hypot(*delta)
        margin = max(row["input_margin_mm"], base.get("error_budget_mm", 0)) + row["mesh_margin_mm"]
        ok = distance+margin <= limit
        checks.append(dict(label=row["label"], delta_uv_mm=delta, distance_mm=distance,
                           margin_mm=margin, within=ok, pcb_diameter_mm=base["pcb_diameter"],
                           measured_diameter_mm=row["measured_diameter_mm"]))
    status = ("outside" if any(not c["within"] for c in checks) else
              "partial" if len(checks) != len(rows) else "within" if checks else "none")
    return dict(rows=checks, status=status, tolerance_mm=limit, sha256=source["sha256"],
                original_status=source.get("original_status","pass"))


def _check_front(trial, reference):
    report = trial.report
    x, y, z = report["origin_mm"]
    X, Y, Z = [a+b for a, b in zip(report["origin_mm"], report["size_mm"])]
    l, b, r, t = reference.window
    if not (x < l < r < X and z < b < t < Z and y < reference.front_y < Y):
        report["unverified"].append("未完整覆盖前窗参考截面，本次不核验接口净距。")
        return
    mesh = dict(units="mm", source_name="trial.stl", source_sha256=report["sha256"],
                format="binary-stl", declared_units="mm", scale_to_mm=1.,
                triangles_mm=trial.triangles, quality=report["topology"],
                bounds_mm=bounds(trial.triangles), counts={"triangles": len(trial.triangles)})
    section = slice_stl(mesh, "y", reference.front_y-y)
    loops = section["unsupported_features"]
    loops = [loop for loop in loops if len(loop["points"]) == 4 and
             any(math.dist((v+x,u+z),(l,b)) <= READBACK_MM for u,v in loop["points"])]
    if len(loops) != 1:
        raise ValidationError("前窗被切开或轮廓异常，无法复核。请扩大范围。")
    pts = [(v+x, u+z) for u, v in loops[0]["points"]]
    if any(min(math.dist(p, q) for p in pts) > READBACK_MM for q in ((l,b),(r,b),(r,t),(l,t))):
        raise ValidationError("裁切后的前窗坐标与共壳设计不符。")
    rows = {}
    L, B = map(min, zip(*pts))
    R, T = map(max, zip(*pts))
    for label, board in reference.boards.items():
        port = board["port"]
        a, d, c, f = port["envelope_uz_mm"]
        height=report.get("upright",{}).get("post_height_mm")
        if height and reference.standoff is not None:
            d += height-reference.standoff
            f += height-reference.standoff
        gaps = dict(left=a-L, right=R-c, bottom=d-B, top=T-f)
        required = port["required_clearance_mm"]
        gap = min(gaps.values())
        rows[label] = dict(critical=min(gaps, key=gaps.get), gap_mm=gap, required_mm=required,
                           gaps_mm=gaps, envelope_mm=[a,d,c,f], within=gap+1e-5 >= required)
    report["front"] = dict(measured_mm=[L,B,R,T], boards=rows, level_y_mm=reference.front_y,
                           numerical_limit_mm=1e-5, scope="single-wall-section")


def design(part, mode, selected=None, manual=(), **settings):
    """Build from the explicit selection. A manual point never inherits a source match."""
    verify(part)
    if part and part.mesh["format"]=="dxf" and mode!="frame":
        raise ValidationError("DXF 只提供平面孔位，立板与裁切需导入原件 STL。")
    available = {h.label:h for h in part.holes} if part else {}
    all_points = list(available)
    for h in manual:
        if h.origin != "manual" or h.label in available or h.source_id:
            raise ValidationError("手工孔不能覆盖已识别的孔号或关联来源。")
        available[h.label] = h
    if mode in ("frame","upright"):
        if selected is None and part and part.holes and not part.suggested:
            raise ValidationError(part.selection_hint+" 命令行请用 --select 指定孔号。")
        if selected is None and part and part.holes:
            labels = list(part.suggested)+[h.label for h in manual]
        else:
            labels = list(available) if selected is None else list(selected)
        if any(label not in available for label in labels):
            raise ValidationError("所选孔号已失效，请重新选择。")
        points = [available[label] for label in labels]
        if mode == "upright":
            from .trial_upright import upright
            if not part:
                raise ValidationError("一体立板需要载入带直壁的 STL。")
            ref_height=part.reference.standoff if part.reference else None
            if ref_height is not None:
                settings.setdefault("post_height",ref_height)
            trial = upright(part, points, **settings)
            post=trial.report["upright"]["post_height_mm"]
            if ref_height is not None and post!=ref_height:
                if not post:
                    trial.report["upright"]["external_spacer_mm"]=ref_height
                    trial.report["unverified"].append(f"试装另配 {ref_height:g} mm 隔柱，接口复核按该高度计算。")
                else:
                    trial.report["unverified"].append("柱高与原设计不同，按新高度复查前窗，整壳高度与其他避让需另核。")
        else:
            trial = skeleton(points, **settings)
    elif mode == "crop" and part is not None:
        if selected is not None or manual:
            raise ValidationError("原件按范围裁切，不能把手工点写入原件。")
        trial = crop(part, **settings)
        labels = [h["label"] for h in trial.report["holes"]]
    else:
        raise ValidationError("请选择骨架，或先载入 STL 再框选原件。")
    report = trial.report
    report.update(version=__version__, selected=labels, omitted=[h for h in all_points if h not in labels],
                  boards={}, source=None)
    if part:
        source = report["source"] = dict(sha256=part.mesh["source_sha256"], units=part.mesh["declared_units"],
            axis=part.axis, level_mm=part.level, notes=list(part.notes), detected=all_points)
        source["format"]=part.mesh["format"]
        if part.mesh["triangles_mm"]:
            report["source_volume_mm3"] = abs(volume(part.mesh["triangles_mm"]))
        if part.reference:
            source["proofs"] = [sha for _, sha in part.reference.files]
            for key, board in part.reference.boards.items():
                report["boards"][key] = _compare(report["holes"], board)
                if board.get("original_status","pass")!="pass":
                    report["unverified"].append("原单板校核未通过，本次选孔结果不能改变原结论。")
            if (mode == "crop" or trial.report.get("upright",{}).get("side") == "front") and part.reference.window:
                _check_front(trial, part.reference)
    if any(row["origin"] == "manual" for row in report["holes"]):
        report["unverified"].append("手工孔只核对输入尺寸，未与 PCB 或原模型配对。")
    verify(part)
    return trial
