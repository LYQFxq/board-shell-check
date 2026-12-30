"""Three auditable choices from one inventory, never a second geometry solver."""
from __future__ import annotations

from dataclasses import dataclass

from .fit_scene import contours, cutting_plane, scene
from .spacer_compare import Comparison, compare, seating
from .spacer_report import LOCKED_REASONS


TITLES = {"retain": "保留原壳", "minimal": "少改结构", "cooling": "散热空间优先"}


def _why_unavailable(rows):
    if not rows:
        return "库存中没有符合条件的档位"
    issues = sorted({LOCKED_REASONS.get(code, code) for row in rows for code in row["blocked"]})
    return "、".join(issues) or "未得到可用尺寸"


def strategies(rows, original_mm, hot):
    """Use the assembled height, not the order of the incoming stock list."""
    answers, taken = [], {}
    for key, title in TITLES.items():
        pool = [r for r in rows if key != "retain" or not r["edits"]]
        eligible = [r for r in pool if not r["blocked"]]
        entry = dict(key=key, title=title, status="blocked", spacer_mm=None, same_as=None,
                     reason=_why_unavailable(pool), cost="不生成试件")
        answers.append(entry)
        if key == "cooling":
            if not hot:
                entry.update(status="missing", reason="请指定板上热源位号")
                continue
            if eligible and all(r["sink_cap_mm"] is None for r in eligible):
                entry.update(status="missing", reason=f"{hot} 散热空间待核")
                continue
            eligible = [r for r in eligible if r["sink_cap_mm"] is not None]
        if not eligible:
            if key == "retain" and not pool:
                entry["reason"] = "所有档位都需要改壳"
            continue

        def rank(r):
            move = abs(r["spacer_mm"]-original_mm)
            changes = (r["edits"], r["removed_mm3"])
            if key == "cooling":
                return (-r["sink_cap_mm"], *changes, -r["bottom_mm"], move, r["spacer_mm"])
            if key == "minimal":
                return (*changes, -r["bottom_mm"], move, r["spacer_mm"])
            return (move, -r["bottom_mm"], r["spacer_mm"])

        row = min(eligible, key=rank)
        h = row["spacer_mm"]
        if key == "retain":
            reason = f"保持原壳，板位移动 {abs(h-original_mm):.3g} mm"
        elif key == "minimal":
            reason = f"改动 {row['edits']} 处，去料 {row['removed_mm3']:.3g} mm³"
        else:
            reason = f"{hot} 可用高度 {row['sink_cap_mm']:.4g} mm"
        cost = f"底隙 {row['bottom_mm']:.3f} mm"
        if key != "minimal":
            cost += f" · 改 {row['edits']} 处"
        elif row["sink_cap_mm"] is not None:
            cost += f" · 可用高 {row['sink_cap_mm']:.3f} mm"
        entry.update(status="trial", spacer_mm=h, reason=reason, cost=cost, same_as=taken.get(h))
        taken.setdefault(h, key)
    return answers


@dataclass
class Review:
    table: Comparison
    original: dict
    scenes: list
    plans: list


def review(source, base, *, progress=None, **params):
    """Hold only display data for non-winning stock. Re-solve on export."""
    r = base.report
    height = seating(r)-base.board.pcb["box"][5]
    plane = cutting_plane(r)
    covers, scenes = {}, []
    original = None

    def cover(mesh, changes):
        digest = mesh["source_sha256"]
        if digest not in covers:
            covers[digest] = contours(mesh, plane, r["features"], changes)
        return covers[digest]

    def capture(result, row, start, end):
        nonlocal original
        if original is None:
            original = scene(r, cover(start, []), height, original=True, floor=float(params["floor_z"]))
        design = result.report
        shape = cover(end, design["changes"])
        from .trial_reuse import fingerprints
        trial=scene(design, shape, row["spacer_mm"], row=row, floor=float(params["floor_z"]))
        trial["part_digests"]=fingerprints(result.files) if not row["blocked"] else {}
        scenes.append(trial)

    table = compare(source, base, progress=progress, collect=capture, **params)
    plans = strategies(table.report["rows"], height, r["options"].get("hot"))
    return Review(table, original, scenes, plans)
