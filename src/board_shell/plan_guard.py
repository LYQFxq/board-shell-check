"""Check the actual trial snapshot against permissions, not just the winning score."""
from __future__ import annotations

from .core import ValidationError
from .prescreen import cooling, inventory, stacks, um
from .rear_map import evaluate


def _require(ok, issue):
    if not ok:
        raise ValidationError(f"改动复核未通过。{issue} 已停止导出，请保留原始记录。")


def _fixtures(before, after, choice, permissions):
    _require(len(before.spots) == len(after.spots), "支点数量变化。")
    allowed = {t.ref: t for t in permissions}
    plan = {m["ref"]: m for m in choice["moves"]}
    _require(len(allowed) == len(permissions) <= 2 and len(plan) == len(choice["moves"]),
             "支点重复或超出数量限制。")
    _require(set(plan) <= set(allowed) <= {s.ref for s in before.spots if not s.mounted},
             "只能调整明确允许的自由支点。")
    directions = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0)}
    initial = evaluate(before.plate, before.spots, before.offset, before.extra)
    final = evaluate(after.plate, after.spots, after.offset, after.extra)
    moved, fixed = [], []
    for old, new, a, b in zip(before.spots, after.spots, initial, final):
        ref = old.ref
        _require((ref, old.mounted, old.d) == (new.ref, new.mounted, new.d),
                 f"{ref} 编号、安装方式或头径变化。")
        if ref not in plan:
            _require(old == new, f"{ref} 未列入改动，位置必须保持不变。")
            fixed.append(ref)
        else:
            step, rule = plan[ref], allowed[ref]
            way = step["direction"]
            _require(way in directions and rule.direction in (way, "all"), f"{ref} 方向超出允许范围。")
            distance = um(step["shift_mm"], "位移", positive=True)
            limit = um(rule.maximum, "最大行程", positive=True)
            _require(distance <= limit <= 5000 and (distance == limit or distance % 50 == 0),
                     f"{ref} 位移超出允许行程或偏离采样点。")
            dx, dy = directions[way]
            target = round(old.x + dx*distance/1000, 9), round(old.y + dy*distance/1000, 9)
            _require((new.x, new.y) == target == (step["x_mm"], step["y_mm"]), f"{ref} 实际中心与位移不符。")
            moved.append(dict(ref=ref, direction=way, shift_mm=distance/1000, maximum_mm=limit/1000,
                              from_mm=[old.x, old.y], to_mm=[new.x, new.y], before_nearest=a.nearest,
                              before_gap_mm=round(a.gap, 9), after_nearest=b.nearest, after_gap_mm=round(b.gap, 9)))
        _require(b.usable, f"{ref} 仍有干涉或待查孔。")
    _require(choice["shifted"] == len(moved)
             and choice["travel_mm"] == round(sum(m["shift_mm"] for m in moved), 3), "总行程不符。")
    worst = min(range(len(final)), key=lambda i: final[i].gap)
    plane = round(final[worst].gap - before.extra, 9)
    who = before.spots[worst].ref
    _require((choice["margin_mm"], choice["plane_limited_by"], choice["nearest"]) ==
             (plane, who, final[worst].nearest), "支点最小余量或对应位置不符。")
    return fixed, moved, (plane, who)


def _dimensions(before, after, choice, other_height, plane):
    dims = before.dims
    height = um(after.installed, "试装架高", positive=True)
    washer = um(choice["washer_mm"], "垫片")
    current = um(before.installed, "原架高") if before.installed else None
    _require((height, washer) in stacks(dims) and choice["height_mm"] == height/1000
             and choice["base_spacer_mm"] == (height-washer)/1000, "架高或垫片与原库存不符。")
    _require(choice["height_changed"] is (None if current is None else height != current)
             and choice["height_delta_mm"] == (None if current is None else (height-current)/1000),
             "架高变化与原始记录不符。")
    target = old = um(dims["stack"], "原总高")
    expected = dict(dims)
    other_limits = False
    if other_height is None:
        _require(choice["sink_mm"] is None and not choice["sink_changed"], "未允许更换散热片。")
    else:
        base = um(dims["base"], "固定高度")
        other = um(other_height, "其他最高件")
        sink = um(choice["sink_mm"], "散热片")
        changed = base+sink != old
        _require(other <= old and changed == choice["sink_changed"], "换片状态与原始限高不符。")
        _require(not changed or sink in inventory(dims["sinks"], "裸散热片"), "裸片未在原库存中。")
        target = max(base+sink, other)
        other_limits = base + sink < other
        if other_limits:
            # After the limiting component changes, the old base can no longer
            # be subtracted from the overall stack to infer a bare sink.
            expected.pop("base")
            expected.pop("sinks")
    expected["stack"] = str(target/1000)
    _require(after.dims == expected and choice["stack_mm"] == target/1000,
             "总高、壳内尺寸、预留或库存发生额外变化。")
    inner, thick, leg, head, tolerance, reserve = (
        um(dims[k], k) for k in ("inner","thickness","leg","head","error","margin"))
    top = inner - thick - height - target - tolerance
    bottom = height - leg - head - tolerance
    _require(min(top, bottom) >= reserve and
             (choice["top_mm"], choice["bottom_mm"], choice["extra_lid_mm"], choice["extra_floor_mm"]) ==
             (top/1000, bottom/1000, (top-reserve)/1000, (bottom-reserve)/1000), "上下间隙与回读值不符。")
    weakest = min(plane, ((top-reserve)/1000, "上盖"), ((bottom-reserve)/1000, "底部"),
                  key=lambda item: item[0])
    _require((choice["weakest_mm"], choice["limited_by"]) == weakest, "最小余量或限位对象不符。")
    return other_limits


def audit_changes(before, after, choice, permissions, other_height):
    _require(before.shell == after.shell, "外壳编号变化。")
    _require(before.plate.complete and before.plate == after.plate,
             "板图不完整，或板框、安装孔、板背标记、来源发生变化。")
    _require(before.extra == after.extra and before.offset == after.offset, "平面预留或偏差变化。")
    expected = {k: v for k, v in before.thermal.items() if k in ("watts", "rise")}
    _require(after.thermal == expected, "原热负荷变化或误用了旧风量、测温记录。")
    heat = cooling(before.thermal)
    _require(heat and heat.air and heat.air.get("margin_m3h") is not None and heat.air["margin_m3h"] >= 0,
             "原通风工况不足或不完整。")
    fixed, moved, plane = _fixtures(before, after, choice, permissions)
    other_limits = _dimensions(before, after, choice, other_height, plane)
    _require(choice["changes"] == len(moved)+bool(choice["height_changed"])+choice["sink_changed"],
             "改动数量不符。")
    board = before.plate
    return dict(board=dict(vertices=len(board.outline), holes=len(board.holes), marks=len(board.marks)),
                fixed=fixed, moved=moved, reset=sorted(set(before.thermal)-set(after.thermal)),
                other_limits_height=other_limits, height_before_mm=float(before.installed) if before.installed else None,
                height_after_mm=float(after.installed), stack_before_mm=float(before.dims["stack"]),
                stack_after_mm=float(after.dims["stack"]))
