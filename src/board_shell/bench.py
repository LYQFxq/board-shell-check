"""A read-only work order over the same A/B evidence as the placement editor."""
from dataclasses import dataclass
from hashlib import sha256
from math import ceil
from pathlib import Path

from .bench_geometry import brace, parameters, strokes, EPS, _judge, _limit
from .core import ValidationError
from .design_review import review_items
from .layout_project import assert_current, assess
from .layout import separation
from .module_library import vec, val
from .tray import coupon_bytes, read_tray
from .service_project import fingerprint
from .shared import design_changes
from .trial_link import _load


@dataclass
class Basis:
    scene: dict
    plan: dict | None
    meta: dict
    members: list
    changes: dict
    stamp: str
    mechanical: bool
    issues: list

    def verify(self):
        assert_current(self.scene)
        if self.stamp != fingerprint([self.scene, self.plan, self.members, self.meta, self.changes,
                                      self.mechanical, self.issues]):
            raise ValidationError("当前工程或装配条件已改变，请重新打开装配复核。")


def prepare(scene, plan=None):
    if scene.get("kind") != "dual":
        raise ValidationError("请先关联已复核的 A/B 共壳资料，或打开双板设计工程。")
    assert_current(scene)
    root = Path(scene.proof.path).parent
    try:
        def load(name):
            return _load(root/name, scene["sources"][name])[0]
        meta = load("review.json")
        coupon = coupon_bytes(read_tray(scene.proof.path)[0])[0]
        if sha256(coupon).hexdigest() != meta["files"]["front-coupon.stl"]:
            raise ValidationError("前窗试件与本次壳体不一致，请重新生成共壳资料。")
        docs = [load(f"after-{k}/检查结果.json") for k in "AB"]
        changes = design_changes(*(d["pcb"] for d in docs), "J1")
        if not changes["supported"] or fingerprint(changes) != fingerprint(meta["changes"]):
            raise ValidationError("两版变更清单与板上元件、孔位不一致，请重新导出共壳资料。")
        original = vec(meta["source_shell"]["window"], 4, "原窗")
        revised = meta["revised_shell"]["window"]
        if (meta["limits"]["original"] != original or meta["selected"]["window"] != revised
                or len(changes["changed"]) != 1 or meta["limits"]["ref"] != "J1"
                or {**meta["source_shell"], "window": revised} != meta["revised_shell"]):
            raise ValidationError("仅支持同一机壳、单前窗 J1 的 A/B 对照。")
        for key, doc in zip("AB", docs):
            port = scene.proof.reference.boards[key]["port"]
            source = meta["limits"]["boards"][key]["port"]
            if (port["envelope_uz_mm"] != source["envelope_uz_mm"]
                    or source["opening_uz_mm"] != original or port["ref"] != "J1"
                    or port["required_clearance_mm"] != meta["limits"]["required_mm"]
                    or doc["config"]["assembly"]["walls"][0]["outward_xy"] != [0, -1]
                    or not doc["result"]["assembly"]["obstacle_check"]["targets"]):
                raise ValidationError("端子投影、方向或板上占位资料不一致，请重读两版。")
            if len([o for o in scene["fixed"] if o["board"] == key and o["ref"] == "J1"]) != 1:
                raise ValidationError("缺少唯一的 J1 本体包络。")
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        raise ValidationError("双板复核资料不足，无法建立装配工单。") from exc
    result = assess(scene, plan) if plan else {"members": [], "passed": True}
    members = result["members"]
    issues = [dict(level=i.level, kind=i.kind, title=i.title, part=i.part, basis=i.basis, action=i.action)
              for i in review_items(scene, plan, result) if i.level in ("需改","待核")] if plan else []
    stamp = fingerprint([scene, plan, members, meta, changes, result["passed"], issues])
    assert_current(scene)
    return Basis(scene, plan, meta, members, changes, stamp, result["passed"], issues)


def _projection(bounds, window):
    x, y, X, Y = bounds
    a, b, A, B = window
    return dict(left=x-a, right=A-X, bottom=y-b, top=B-Y)


def _items(base, board, cfg):
    other = [o for o in base.scene["fixed"] if o["board"] in ("", board) and o["ref"] != "J1-ACCESS"]
    body = next(o for o in other if o["ref"] == "J1")
    extra, installed = [], []
    for m in base.members:
        for i, box in enumerate([m["box"], *m["service"]]):
            label = m["id"] + (f"/预留{i}" if i else "")
            part = dict(ref="排布/"+label, box=box, gap=base.plan["rules"]["gap"])
            installed.append(part)
            if not (cfg["lid_open"] and m["face"] == "top"):
                extra.append(part)
    items = other+extra
    static = None
    if cfg["rib"]:
        rib = brace(cfg, base.scene["box"])
        checks = []
        # A fixed crossbar must still fit when the lid is put back.
        for o in [*other, *installed]:
            b = o["box"]
            d = separation(rib, b, o.get("disk"), o.get("outline_mm"))[0]
            _limit(checks, o["ref"], "附加横筋", d, max(o["gap"], cfg["gap"]), b)
        static = _judge(checks)
        items.append(dict(ref="附加横筋", box=rib, gap=cfg["gap"]))
    return body["box"], [o for o in items if o is not body], static


def evaluate(base, raw):
    base.verify()
    return _compute(base, raw)


def _compute(base, raw):
    box, meta = base.scene["box"], base.meta
    cfg = parameters(raw, box)
    old, new = meta["source_shell"]["window"], meta["revised_shell"]["window"]
    required = val(meta["limits"]["required_mm"], "前窗要求", 0)
    boards = {}
    for k in "AB":
        port = base.scene.proof.reference.boards[k]["port"]
        body, items, static = _items(base, k, cfg)
        face = port["envelope_uz_mm"]
        if not (box[1] <= port["front_xy_mm"][1] <= box[4] and body[5] < box[5]):
            raise ValidationError("仅支持位于前壁以内、上方可定义操作轴的端子。")
        steps = strokes(box, cfg, port, body, items, new)
        blocked = [n for n, s in steps.items() if s["status"] == "blocked"]
        if static and static["status"] == "blocked":
            blocked.append("rib")
        boards[k] = dict(body=body, face=face, original=_projection(face, old),
                         revised=_projection(face, new), steps=steps, static=static, blocked=blocked)
    any_block = any(row["blocked"] for row in boards.values())
    status = "blocked" if any_block else "pending" if not cfg["confirmed"] else "clear"
    return dict(schema="board-shell/operations-1", units="mm", basis=base.stamp, settings=cfg,
                boards=boards, window=new, original=old, required=required, cavity=box,
                mechanical=base.mechanical, has_plan=base.plan is not None, status=status, changes=base.changes,
                issues=base.issues,
                trial_sha256=meta["files"]["front-coupon.stl"],
                rib=brace(cfg, box) if cfg["rib"] else None,
                removed=[m["id"] for m in base.members if m["face"] == "top" and cfg["lid_open"]])


def alternative(base, raw):
    """Only offer a single-variable change after checking both boards again."""
    r = evaluate(base, raw)
    c = r["settings"]
    if r["status"] != "blocked" or not r["mechanical"] or not c["lid_open"]:
        return None
    hits = [hit for board in r["boards"].values() for row in board["steps"].values()
            for hit in row["hits"]]
    if not hits or any(h["object"] != "附加横筋" for h in hits):
        return None
    options = []
    if all(h["part"].startswith(("横移", "退出")) for h in hits):
        options.append(("lift", r["cavity"][5]+c["gap"]-min(b["body"][5] for b in r["boards"].values())))
    end = max(s[3] for b in r["boards"].values() for row in b["steps"].values()
              for s in row["sections"] if s[2] < r["rib"][5]+c["gap"] and s[5] > r["rib"][2]-c["gap"])
    options.append(("rib_x", end+c["gap"]))
    for field, value in options:
        value = ceil((value-EPS)*100)/100
        try:
            alt = _compute(base, dict(c, **{field: value}, confirmed=False))
        except ValidationError:
            continue
        if alt["status"] != "blocked":
            return dict(key=field, value=value, delta=value-c[field],
                        minimum=min(step["margin"] for b in alt["boards"].values()
                                    for step in b["steps"].values()))
    return None
