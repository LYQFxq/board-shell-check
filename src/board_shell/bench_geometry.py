"""Continuous, straight service strokes for the two-way front terminal (millimetres).

A vertical round tool translated in X sweeps a capsule in plan, extruded in Z.
The end positions alone are insufficient. All non-circular keep-outs are treated
as conservative axis-aligned boxes from the existing placement scene.
"""
from math import hypot

from .core import ValidationError
from .module_library import val

# Key, label, example, lower bound, upper bound. These are fixture inputs,
# not dimensions inferred from PCB pads or the terminal manufacturer's data.
FIELDS = (
    ("pitch", "两工位中心距", 5.08, .1, 200),
    ("depth", "螺钉距端面", 4.6, 0, 200),
    ("wire_z", "进线高于端面底", 6., 0, 200),
    ("wire_d", "进线外径", 4., .01, 100),
    ("shaft_d", "刀杆直径", 4., .01, 100),
    ("length", "刀杆工作长", 18., .01, 500),
    ("handle_d", "手柄直径", 24., .01, 200),
    ("handle_l", "手柄长度", 75., .01, 500),
    ("lift", "直退行程", 10., .01, 500),
    ("slide", "退后横移 ΔX", 0., -500, 500),
    ("gap", "操作净距", .5, .001, 50),
    ("rib_x", "横筋左边 X", 47., -10000, 10000),
    ("rib_y", "横筋前边 Y", 28., -10000, 10000),
    ("rib_z", "横筋底高 Z", 28., -10000, 10000),
    ("rib_w", "横筋宽 X", 4., .01, 1000),
    ("rib_d", "横筋深 Y", 8., .01, 1000),
)
FLAGS = ("lid_open", "rib", "confirmed")
STEPS = {"wire": "进线", "drive": "进刀", "return": "退刀"}
EPS = 1e-8


def example():
    return dict({k: x for k, _, x, *_ in FIELDS}, lid_open=True, rib=True, confirmed=False)


def parameters(data, cavity):
    if not isinstance(data, dict) or set(data) != set(example()):
        raise ValidationError("操作条件不全。请核对进线、刀具、开盖状态和附加横筋尺寸。")
    if not all(isinstance(data[k], bool) for k in FLAGS):
        raise ValidationError("请明确开盖、附加横筋和尺寸确认状态。")
    cfg = {k: val(data[k], label, lo, hi) for k, label, _, lo, hi in FIELDS}
    cfg.update({k: data[k] for k in FLAGS})
    if cfg["rib"]:
        b = brace(cfg, cavity)
        if any(b[i] < cavity[i] or b[i+3] > cavity[i+3] or b[i] >= b[i+3] for i in range(3)):
            raise ValidationError("附加横筋须在内腔中，底高低于盖内高。请核对 X、Y、Z 和宽深。")
    return cfg


def brace(c, cavity):
    x, y, z = (c["rib_"+k] for k in "xyz")
    return [x, y, z, x+c["rib_w"], y+c["rib_d"], cavity[5]]


def _combine(a, b):
    """Signed gap of two Cartesian products; outside distance is Euclidean."""
    return hypot(max(a, 0.), max(b, 0.)) + min(max(a, b), 0.)


def _interval(lo, hi, start, end):
    return max(start-hi, lo-end)


def capsule_gap(x, X, y, z, Z, r, obstacle):
    """Swept round shaft against a vertical disk or a box; X >= x."""
    a, b, h, A, B, H = obstacle["box"]
    if obstacle.get("disk"):
        cx, cy, dia = obstacle["disk"]
        planar = hypot(max(x-cx, cx-X, 0.), cy-y) - dia/2 - r
    else:
        planar = _combine(_interval(x, X, a, A), _interval(y, y, b, B)) - r
    return _combine(planar, _interval(z, Z, h, H))


def _limit(checks, obj, part, gap, need, box=None):
    checks.append(dict(object=obj, part=part, clearance=gap, required=need,
                       margin=gap-need, box=box))


def _judge(checks):
    best = min(checks, key=lambda c: c["margin"])
    collisions = [c for c in checks if c["margin"] < -EPS]
    return dict(**best, status="blocked" if collisions else "clear",
                hits=sorted(collisions, key=lambda c: c["margin"]))


def _wire(scene, cfg, items, x, y, z, window):
    """Round straight wire from the outside to the face, no bend or stripping allowance."""
    checks = []
    left, front, floor, right, rear, top = scene
    r, need = cfg["wire_d"]/2, cfg["gap"]
    a, b, A, B = window
    for label, d in zip(("左", "右", "下", "上"), (x-a, A-x, z-b, B-z)):
        _limit(checks, "窗"+label+"边", "导线", d-r, need)
    _limit(checks, "相邻导线", "导线", cfg["pitch"]-2*r, need)
    _limit(checks, "内壁", "导线", min(x-left, right-x, z-floor, top-z)-r, need)
    for o in items:
        a, b, h, A, B, H = o["box"]
        # A horizontal cylinder versus a vertical cylinder uses the larger
        # bounding box. This can flag a near miss; it cannot miss a contact.
        transverse = _combine(_interval(x, x, a, A), _interval(z, z, h, H)) - r
        gap = _combine(transverse, _interval(front, y, b, B))
        _limit(checks, o["ref"], "导线", gap, max(need, o["gap"]), o["box"])
    return dict(_judge(checks), point=[x, y, z], sections=[[x-r, front, z-r, x+r, y, z+r]])


def _tool(scene, cfg, items, x, y, z, returning, body):
    left, front, floor, right, rear, top = scene
    checks, sections = [], []
    need = cfg["gap"]
    # The tip starts/ends beyond the highest installed feature. The return
    # path is a vertical lift, a signed horizontal shift, then a full exit.
    outside = max([top, *(o["box"][5] for o in items)]) + max(need, 1.)
    lift = z+cfg["lift"]
    end = x+cfg["slide"]
    legs = [(x, x, z, outside, "直进")]
    if returning:
        legs = [(x, x, z, lift, "直退"), (min(x, end), max(x, end), lift, lift, "横移"),
                (end, end, lift, max(lift, outside), "退出")]
    for a, b, level, high, mark in legs:
        for name, base, length, r in (
            ("刀杆", 0., cfg["length"], cfg["shaft_d"]/2),
            ("手柄", cfg["length"], cfg["handle_l"], cfg["handle_d"]/2),
        ):
            h, H = level+base, high+base+length
            section = [a-r, y-r, h, b+r, y+r, H]
            sections.append(section)
            label = mark+" · "+name
            if not cfg["lid_open"] and name == "刀杆" and h <= top <= H:
                _limit(checks, "顶盖未拆", label, 0., need, [left, front, top, right, rear, top])
            # Only the axial tip is intended to touch the screw. The handle
            # and the shaft moving sideways must clear the terminal itself.
            if name == "手柄" or (mark in ("横移", "退出") and end != x):
                _limit(checks, "J1 本体", label,
                       capsule_gap(a, b, y, h, H, r, {"box": body}), need, body)
            # Four vertical walls end at the rim. Above it, crossing a wall
            # in plan is allowed. Model a closed front above the window.
            rim = min(a-left, right-b, y-front, rear-y) - r
            _limit(checks, "侧壁或上沿", label, _combine(rim, h-top), need)
            for o in items:
                gap = capsule_gap(a, b, y, h, H, r, o)
                _limit(checks, o["ref"], label, gap, max(need, o["gap"]), o["box"])
    return dict(_judge(checks), point=[x, y, z], sections=sections)


def strokes(cavity, cfg, port, body, items, window):
    """The two declared screw axes follow the current terminal, not fixed shell XY."""
    result = {}
    u, v, U, V = port["envelope_uz_mm"]
    cx, cy = port["front_xy_mm"]
    tool_y = cy+cfg["depth"]
    wire_z = v+cfg["wire_z"]
    if not (body[1]-EPS <= tool_y <= body[4]+EPS and v <= wire_z <= V):
        raise ValidationError("螺钉中心或进线高度不在端子包络内，请核对端面基准。")
    wires = []
    for n, sign in enumerate((-1, 1), 1):
        x = cx+sign*cfg["pitch"]/2
        if not (max(body[0], u)-EPS <= x <= min(body[3], U)+EPS):
            raise ValidationError("两工位中心超出端子宽度，请核对中心距。")
        result["wire"+str(n)] = _wire(cavity, cfg, items, x, cy, wire_z, window)
        wires.append(dict(ref=f"已接导线 {n}", box=result["wire"+str(n)]["sections"][0], gap=cfg["gap"]))
    for n in (1, 2):
        x = result["wire"+str(n)]["point"][0]
        for name in ("drive", "return"):
            result[name+str(n)] = _tool(cavity, cfg, items+wires, x, tool_y, body[5], name=="return", body)
    return result
