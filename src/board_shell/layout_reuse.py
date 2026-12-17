"""Fixed-datum comparison of a proposed hole pattern against an approved panel pattern."""
from math import dist, hypot

from .core import ValidationError
from .layout import EPS, shapes
from .module_library import fields, val

DEFAULTS = {"hole": .30, "edge": 0.}
LABELS = {"ok": "几何符合", "change": "需改动", "review": "待复核", "empty": "无孔窗"}


def limits(raw):
    fields(raw, ("hole", "edge", "required"))
    if not isinstance(raw.get("required", False), bool):
        raise ValidationError("必须沿用原孔窗应为勾选项。")
    setting = dict(hole=val(raw.get("hole"), "安装孔中心限差", 0, 100),
                   edge=val(raw.get("edge"), "窗口单边预留", 0, 100))
    if raw.get("required"):
        setting["required"] = True
    return setting


def output_allowed(report):
    """Drawing release is separate from the mechanical and thermal results."""
    view = report.get("reuse")
    return bool(report["passed"] and (not view or not view["rules"].get("required")
                                      or view["status"] == "ok"))


def require_original_panel(report):
    if report.get("reuse",{}).get("rules",{}).get("required") and not output_allowed(report):
        raise ValidationError("已要求沿用旧壳，请先解决机械问题并核对所有原孔窗。可导出问题报告。")


def edge_gap(old, new):
    """Signed containment of a disk/rectangle inside the old disk/rectangle."""
    du, dv = (abs(a-b) for a, b in zip(old[:2], new[:2]))
    if len(old) == 4:
        return min((old[2]-new[2])/2-du, (old[3]-new[-1])/2-dv)
    if len(new) == 3:
        return (old[2]-new[2])/2 - hypot(du, dv)
    return old[2]/2 - hypot(du+new[2]/2, dv+new[3]/2)


def _groups(members):
    groups = {}
    for member in members:
        for label, shape in shapes(member):
            key = (member["id"], member["face"], "hole" if "/H" in label else "window")
            groups.setdefault(key, []).append((label, shape))
    return groups


def _test(kind, a, b, rules):
    shift = dist(a[:2], b[:2])
    if kind == "hole":
        reserve = rules["hole"] - shift
        if reserve < -EPS:
            return "change", reserve, "孔中心超差"
        if abs(a[2]-b[2]) > EPS:
            return "review", reserve, "孔径变化，核对紧固件"
        return "ok", reserve, "孔中心符合限差"
    reserve = edge_gap(a, b) - rules["edge"]
    if reserve < -EPS:
        return "change", reserve, "原窗覆盖不足"
    return "ok", reserve, "原窗覆盖所需轮廓"


def _pairs(old, new, kind, rules):
    # Only allow re-indexing within one mounted component, one face, one use.
    # No translation, rotation, scaling or registration is estimated here.
    ranking = []
    for _, b in new:
        choices = []
        for i, (_, a) in enumerate(old):
            outcome, margin, _ = _test(kind, a, b, rules)
            choices.append((outcome != "ok", dist(a[:2], b[:2]), -margin, i))
        ranking.append(sorted(choices))
    assigned = {}

    def match(j, visited):
        for blocked, _, _, i in ranking[j]:
            if blocked or i in visited:
                continue
            visited.add(i)
            if i not in assigned or match(assigned[i], visited):
                assigned[i] = j
                return True
        return False

    for j in range(len(new)):
        match(j, set())
    used = set(assigned.values())
    # Pair the unresolved features for diagnosis only. Never reuse a target.
    for _, _, i, j in sorted((d, m, i, j) for j, rank in enumerate(ranking) if j not in used
                              for _, d, m, i in rank if i not in assigned):
        if j not in used and i not in assigned:
            assigned[i] = j
            used.add(j)
    reverse = {j: i for i, j in assigned.items()}
    for j, item in enumerate(new):
        yield old[reverse[j]] if j in reverse else (None, None), item
    for i, item in enumerate(old):
        if i not in assigned:
            yield item, (None, None)


def compare(before, after, settings):
    rules = limits(settings)
    old, new = _groups(before), _groups(after)
    rows = []
    for key in sorted(old.keys() | new.keys()):
        part, face, kind = key
        for (label, a), (target, b) in _pairs(old.get(key, []), new.get(key, []), kind, rules):
            delta = shift = reserve = None
            if a is None:
                status, note = "change", "基准无对应孔窗"
            elif b is None:
                status, note = "review", "原孔窗闲置，核对封堵"
            else:
                delta = [b[0]-a[0], b[1]-a[1]]
                shift = hypot(*delta)
                status, reserve, note = _test(kind, a, b, rules)
            rows.append(dict(part=part, face=face, kind=kind, old=label, new=target, before=a,
                             after=b, delta=delta, shift=shift, reserve=reserve, status=status, note=note))
    bad = sum(x["status"] == "change" for x in rows)
    review = sum(x["status"] == "review" for x in rows)
    status = "change" if bad else "review" if review else "ok" if rows else "empty"
    return dict(rules=rules, rows=rows, status=status, blocking=bad, unverified=review)


def changed_features(review):
    def feature(row, key):
        return dict(face=row["face"], shape=row[key]) if row[key] else None
    return [dict(feature=r["new"] or r["old"], old=feature(r, "before"),
                 new=feature(r, "after"), delta=r["delta"]) for r in review["rows"]
            if r["before"] != r["after"]]


def impact_rows(prior, current):
    """Compare the full occupied and reserved volumes on the same current rules."""
    def indexed(report):
        return {part["id"]:(part, tight) for part, tight in zip(report["members"], report["closest"], strict=True)}
    old, new = indexed(prior), indexed(current)
    rows = []
    for key in sorted(old.keys() | new.keys()):
        a, before = old.get(key, ({}, None))
        b, after = new.get(key, ({}, None))
        body = a.get("box") != b.get("box")
        service = a.get("service", []) != b.get("service", [])
        notes = []
        if not a or not b:
            notes.append("新增元件" if not a else "移除元件")
        if body:
            notes.append("实体占位变化")
        if service:
            notes.append("接线预留变化")
        if before != after:
            notes.append("最紧约束变化")
        if notes:
            rows.append(dict(part=key, body_changed=body, service_changed=service,
                             previous=before, current=after, note="、".join(notes)))
    return rows


def impact_cells(row):
    def show(x):
        if not x:
            return ("—", "—", "—")
        who = (x["board"]+" " if x["board"] else "")+x["against"]
        return (x["feature"]+" / "+who, f'{x["actual"]:.3f}', f'{x["reserve"]:.3f}')
    return (row["part"], row["note"], *show(row["previous"]), *show(row["current"]))


IMPACT_HEADER = "元件 变化 原约束 原实距mm 原余量mm 现约束 现实距mm 现余量mm"

SERVICE_HEADER = "元件 状态 安装面 区域 X小_mm Y小_mm Z小_mm X大_mm Y大_mm Z大_mm"


def changed_services(report):
    """Report entire before/after sets. Local S numbers do not imply a match."""
    changed = {r["part"] for r in report.get("impact", ()) if r["service_changed"]}
    return [r for r in report.get("revisions", ()) if r["id"] in changed]


def service_cells(report):
    from .layout import FACES
    for item in changed_services(report):
        for field, label in (("old", "改前"), ("new", "当前")):
            part = item[field]
            if part:
                for n, box in enumerate(part["service"], 1):
                    yield (item["id"], label, FACES[part["face"]], f"S{n}", *box)


class FixedPanel:
    """Constrain each independent instance before pruning the search beam."""
    def __init__(self, scene, plan):
        from .layout import member
        from .module_library import catalog
        self.rules = limits(plan["reuse"])
        snapshot = plan["baseline"]
        library = catalog(snapshot["parts"])
        self.old = {r["id"]:member(scene,library[r["part"]],r) for r in snapshot["placements"]}

    def missing(self, rows):
        ids = {r["id"] for r in rows}
        if not any(m["holes"] or m["cuts"] for m in self.old.values()):
            return "旧壳基准没有孔窗，请先核对旧工程或解除沿用要求。"
        for key, m in self.old.items():
            if key not in ids and (m["holes"] or m["cuts"]):
                return f"旧壳 {key} 孔窗没有对应件。请恢复编号或核对闲置孔窗。"
        return ""

    def accepts(self, m):
        old = self.old.get(m["id"])
        if not old or old["face"] != m["face"]:
            return not (m["holes"] or m["cuts"] or old and (old["holes"] or old["cuts"]))
        if any(len(old[k]) != len(m[k]) for k in ("holes","cuts")):
            return False
        # Cheap necessary conditions only. Final acceptance still uses one-to-one matching.
        if m["holes"] and not any(dist(s[:2],m["holes"][0][:2]) <= self.rules["hole"] + EPS
                                  for s in old["holes"]):
            return False
        if m["cuts"] and not any(edge_gap(s,m["cuts"][0]) >= self.rules["edge"] - EPS
                                 for s in old["cuts"]):
            return False
        return compare([old], [m], self.rules)["status"] in ("ok","empty")

    def datums(self, row):
        old = self.old.get(row["id"])
        if old and old["face"] == row["face"]:
            # These are specific, already registered centres, never inferred fits.
            for turn in ((0,90,180,270) if row["rotate"] else (row["turn"],)):
                yield dict(row, uv=old["uv"], turn=turn)
