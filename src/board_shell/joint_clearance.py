"""Most constraining declared local pair. All ranges are in the shell frame."""
from __future__ import annotations


def joint_state(row,basis):
    if basis in ("missing","conflict") and row["status"]=="pass":
        return "incomplete"
    return row["status"]


def _rank(row):
    # Actual overlaps outrank insufficient clearance, pending data, and the smallest free margin.
    level = {"interference":0,"keepout":0,"clearance":1,"unknown":2}.get(row["kind"],3)
    return (level,-row.get("z_overlap_mm",0),
            row.get("clearance_mm",0)-row["required_clearance_mm"],row["obstacle_id"],row["target_id"])


def critical(boards,key,basis):
    if basis!="modelled" or key not in boards:
        return None
    def check(k):
        return boards.get(k,{}).get("assembly",{}).get("obstacle_check",{})
    spec = check(key)
    if not spec.get("rows"):
        return None
    row = min(spec["rows"],key=_rank)
    target = next(t for t in spec["targets"] if t["id"]==row["target_id"])
    obstacle = next(ob for ob in spec["obstacles"] if ob["id"]==row["obstacle_id"])
    same = any(r["target_id"]==row["target_id"] and r["obstacle_id"]==row["obstacle_id"] and
               r["kind"]==row["kind"] and r["status"]==row["status"]
               for r in check("A" if key=="B" else "B").get("rows",()))
    metric = {"ref":row["ref"],"obstacle_id":row["obstacle_id"],"message":row["message"],
              "status":row["status"],"kind":row["kind"],"same_class_both":same,
              "required_mm":row["required_clearance_mm"],"clearance_mm":row.get("clearance_mm"),
              "xy_overlap":row.get("xy_overlap"),"z_overlap_mm":row.get("z_overlap_mm"),
              "upper_limit":None}
    if (row.get("xy_overlap") and obstacle["kind"]=="solid" and target.get("type")=="component"
            and target.get("z_range_mm") and obstacle.get("z_range_mm")):
        bottom,top = obstacle["z_range_mm"]
        start,end = target["z_range_mm"]
        # This one-dimensional alternative only applies to an overhead solid above a top part.
        if bottom>=start and top>=end:
            limit = end+row["required_clearance_mm"]
            metric["upper_limit"] = {"top_mm":end,"base_mm":bottom,"required_base_mm":limit,
                                     "excess_mm":bottom-limit}
    return {"row":row,"target":target,"obstacle":obstacle,"metric":metric}


def measure_text(metric,fmt):
    gap = metric["clearance_mm"]
    z = metric["z_overlap_mm"]
    if gap is None:
        return metric["message"]
    if metric["xy_overlap"] and z and z>1e-8:
        return f'{metric["message"]}　Z 重叠 {fmt(z)} mm'
    return f'净距 {fmt(gap)} mm　要求 {fmt(metric["required_mm"])} mm'


def limit_text(metric,fmt):
    limit = metric["upper_limit"]
    if not limit:
        return "仅按已声明的局部包络判定。请复核相邻空间。"
    delta = limit["excess_mm"]
    tail = f'还需提高 {fmt(-delta)} mm' if delta < -1e-8 else f'裕量 {fmt(max(0,delta))} mm'
    return (f'保持 {fmt(metric["required_mm"])} mm 净距　障碍底面 Z ≥ {fmt(limit["required_base_mm"])} mm'
            f'　当前 {fmt(limit["base_mm"])} mm　{tail}')
