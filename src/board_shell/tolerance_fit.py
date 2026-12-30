"""Rigid board placement on an existing, locked lid. All values are millimetres."""
from __future__ import annotations

import math

from .core import ValidationError
from .cooling_fit import assess
from .height_ranges import swept, windows
from .retro_board import pose, posts
from .retro_options import _separation
from .curve_fit import _row
from .module_library import val

FIELDS = {"height": "隔套实高", "x": "定位 X", "y": "定位 Y", "sink": "散热片叠高"}


def validate(values):
    if not isinstance(values, dict) or set(values) != set(FIELDS):
        raise ValidationError("请给出隔套实高、定位 X、定位 Y 和散热片叠高的偏差。")
    return {k: val(values[k], label+"偏差", 0., 20.) for k, label in FIELDS.items()}


class LockedFit:
    def __init__(self, batch, board, z, options, params):
        self.posts = posts(batch.caps)
        self.mesh = batch.mesh
        self.facets = batch.facets
        self.bounds = self.mesh["bounds_mm"]
        self.gap = options["gap"]
        self.tol = params["tolerance"]
        self.dz = self.tol["height"]
        self.dx, self.dy = self.tol["x"], self.tol["y"]

        self.rotation = options.get("sink_rotation")
        self.retained = []
        self.section = None
        self.ranges = []
        self.notes = []
        if options.get("module"):
            raise ValidationError("公差复核只检查已固定的板和散热片，请先取消活动附件。")
        if self.tol["sink"] and not options.get("sink_size"):
            raise ValidationError("先设置散热片尺寸，或把散热片叠高偏差填为 0。")
        shift = z-board.pcb["box"][5]
        parts = [(i["ref"], i, 0.) for i in pose(board, z=shift).items]
        self.sinks = {}
        if options.get("sink_size"):
            info = assess(self.mesh, board, options["hot"], options["sink_size"],
                          self.gap, facets=self.facets)
            if not info["orientations"]:
                self.notes.append(info["reason"])
            for option in info["orientations"]:
                angle = option["rotation"]
                if self.rotation is not None and angle != self.rotation:
                    continue
                if option["status"] not in ("fits", "short"):
                    self.notes.append(f"{angle}° · "+option["reason"])
                    continue
                box = list(option["box"])
                box[5] += self.tol["sink"]
                other = next((o["ref"] for o in board.items if o["ref"] != options["hot"]
                              and _separation(box, o["box"]) < self.gap-1e-7), None)
                if other:
                    self.notes.append(f"{angle}° · 叠高后与 {other} 的预留不足。")
                    continue
                box[2] += shift
                box[5] += shift
                self.sinks[angle] = {"box": box}
        else:
            self.sinks[None] = None
        for angle, sink in self.sinks.items():
            assembly = parts + ([("sink", sink, 0.)] if sink else [])
            self.ranges.extend(windows(self.facets, self.bounds, assembly, self.tol,
                                       params["floor_z"], self.gap, angle))

    def for_stock(self, options, h):
        # A rounded nominal cap can tie even when only one orientation
        # survives the sweep. Bind this choice before generating trial files.
        size = options.get("sink_size")
        if size and size[0] != size[1] and self.rotation is None:
            feasible = {band["rotation"] for band in self.ranges
                        if band["min_mm"]-1e-9 <= h <= band["max_mm"]+1e-9}
            if len(feasible) == 1:
                return dict(options, sink_rotation=next(iter(feasible)))
        return options

    def _check(self, item, extra=0.):
        tests = (_row(self.facets, self.bounds, box, self.gap, rim)
                 for box, rim in swept(item, self.tol, extra))
        return min(tests, key=lambda r: (r["state"] == "clear", r["margin_mm"] or 0.))

    def screen(self, result, row):
        reasons = row["blocked"]
        row["nominal_bottom_mm"] = row["bottom_mm"]
        row["bottom_mm"] -= self.dz
        row["lowest_z_mm"] -= self.dz
        mounts = result.report["mounts"]
        offsets = []
        for pair in mounts["pairs"]:
            x, y, _ = result.board.holes[pair["hole"]-1]
            a, b = self.posts[pair["post"]-1]["center"]
            offsets.append(math.hypot(abs(x-a)+self.dx, abs(y-b)+self.dy))
        offset = max(offsets)
        if offset > mounts["tolerance_mm"]+1e-9:
            reasons.append("registration")
        h = row["spacer_mm"]
        if h-self.dz < .3-1e-9 or h+self.dz > 10.+1e-9:
            reasons.append("stock_limit")
        if row["bottom_mm"] < self.gap-1e-9:
            reasons.append("floor")
        near = []
        for part in result.board.items:
            test = self._check(part)
            near.append(dict(ref=part["ref"], **test))
        closest = min(near, key=lambda r: (r["state"] == "clear", r["margin_mm"] or 0.))
        worst = row["worst"] = dict(closest=closest, sink_mm=None, offset_mm=offset,
                                    offset_limit_mm=mounts["tolerance_mm"])
        if closest["state"] != "clear":
            reasons.append("board_tolerance")
        info = result.report["sink"]
        cut = result.report.get("thermal_section", {})
        if cut.get("shell"):
            if self.section is None:
                self.section = dict(x=cut["x"], shell=cut["shell"])
            if self.section["x"] == cut["x"]:
                row["profile"] = dict(parts=cut["parts"], box=info["box"], ref=info["ref"])
        if info.get("status") == "fits":
            sink = self._check(info, self.tol["sink"])
            worst.update(sink_mm=sink["margin_mm"],sink_state=sink["state"],
                         sink_point=sink["witness_mm"])
            if sink["state"] != "clear" or info["rotation"] not in self.sinks:
                reasons.append("sink_tolerance")
        if reasons and set(reasons) <= {"sink", "sink_tolerance"}:
            self.retained.append((result.board, info, h))

    def lower_sinks(self, progress):
        """Preserve a stock size. Try shorter stacks in 0.1 mm steps.

        Only height changes. Every shorter box is contained in any taller
        box at this position, so a binary search is valid for this step.
        It would NOT be valid for the board translating past ribs.
        """
        suggestions = []
        for board, info, h in self.retained:
            if progress:
                progress(f"正在为 {h:g} mm 隔套复核较矮的散热片…")
            for orient in info["orientations"]:
                if self.rotation is not None and orient["rotation"] != self.rotation:
                    continue
                if orient["height_mm"] is None:
                    continue
                box = list(orient["box"])
                hi = min(round(orient["height_mm"]*10),
                         math.ceil(info["requested_mm"][2]*10-1e-7)-1)
                lo = 0
                others = [x["box"] for x in board.items if x["ref"] != info["ref"]]
                while lo < hi:
                    mid = (hi+lo+1)//2
                    box[5] = box[2]+mid/10+self.tol["sink"]
                    if (all(_separation(box, o) >= self.gap-1e-7 for o in others)
                            and self._check({"box": box})["state"] == "clear"):
                        lo = mid
                    else:
                        hi = mid-1
                if lo:
                    suggestions.append((lo/10, h, board))
        return sorted(suggestions, key=lambda e: (-e[0], e[1]))
