"""One input check for the guided run, shared by Tk and the worker."""
from pathlib import Path
import re

from .core import ValidationError
from .module_library import val
from .spacer_compare import parameters


def profile_hint(project):
    """Suggest a unique, same-stem local companion only. Do not read or select it."""
    path = Path(project)
    choices = [path.with_suffix(ext) for ext in (".obj", ".zip", ".csv", ".json")]
    found = [p for p in choices if p.is_file() and not p.is_symlink()]
    return found[0] if len(found) == 1 else None


def inspect_inputs(q):
    values, inventory = q["values"], q["inventory"]
    issues = []
    kind, path = q.get("source") or ("", None)
    if not path:
        issues.append("选择 PCB 工程或板模型")
    if not q.get("cover"):
        issues.append("选择原壳毫米 STL")
    if kind in ("project","model","board") and path and path == q.get("cover"):
        issues.append("板和原壳不能使用同一文件")
    if values.get("contact") or values.get("frame"):
        issues.append("支架和贴壳模式请用单次试装")
    def check(v, label, *limits):
        if v is None or not str(v).strip():
            issues.append("请填写"+label)
            return None
        try:
            return val(v, label, *limits)
        except ValidationError as exc:
            issues.append(str(exc))
    check(inventory.get("floor_z"), "底盖最高点 Z")
    check(values.get("power"), "总发热 W", .01, 100000.)
    check(values.get("rise"), "允许温升 K", .1, 150.)
    flow = values.get("flow")
    if flow not in ("", None):
        check(flow, "有效风量 m³/h", 0, 1e6)
    edits = str(inventory.get("max_edits", "")).strip()
    if not edits.isdecimal() or len(edits)>5 or int(edits)>10000:
        issues.append("改动上限请填 0 至 10000 的整数")
    elif int(edits) and not values.get("allow",False):
        issues.append("已锁定原壳，改动上限请填 0")
    sizes = inventory.get("spacers","").strip()
    stock = re.split(r"[\s,，、;；]+",sizes) if sizes else []
    if not 1 <= len(stock) <= 12:
        issues.append("请填写 1 至 12 档隔套高度")
    else:
        for h in stock:
            if check(h, "隔套高度", .3, 10.) is None:
                break
    sink = [values.get(k,"") for k in ("sw","sd","sh")]
    if any(sink):
        if not values.get("hot"):
            issues.append("指定散热片时请填热源位号")
        if not all(sink):
            issues.append("散热片长、宽、总高请填齐或一并清空")
        else:
            for h, label in zip(sink, ("散热片长", "散热片宽", "散热片总高")):
                check(h,label,.1,1000.)
    if issues:
        return issues, None
    try:
        params = parameters(spacers=stock, floor_z=inventory["floor_z"], max_edits=int(edits),
                            power=values["power"], rise=values["rise"],
                            flow=None if flow in ("",None) else flow)
    except ValidationError as exc:
        return [str(exc)], None
    return [], params


def obstacles(report):
    """Return all measured blockers together. Preserve the partial map."""
    board = report["board"]
    issues = []
    if board.get("blank") or len(board["items"])<2:
        issues.append("只有板框，请提供同版装配模型或器件尺寸")
    if board["missing"]:
        refs = "、".join(board["missing"][:6])
        issues.append(f"缺 {len(board['missing'])} 个器件包络（{refs}），请核对尺寸表")
    if report["conflicts"]:
        issues.append("器件包络相交，请核对长宽高和坐标")
    if not report["mounts"]["aligned"]:
        issues.append("请确认安装孔、柱距和板位，可用自动对孔")
    hot = report["options"]["hot"]
    if hot and hot not in {item["ref"] for item in board["items"][1:]}:
        issues.append(f"找不到热源 {hot}，请核对位号")
    return issues
