"""One read-only pair, one measured tray, one decision shared by the GUI and CLI."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
from pathlib import Path

from .assembly import load_assembly_file, assembly_matches_snapshot, _opening_bounds, _is_wall_outline
from .core import ValidationError, check_geometry, _rectangle, _number
from .eda import project_matches_snapshot, project_fingerprint, read_project
from .input_guard import read_object, check_destination
from .shared import LOCKS, design_changes, solve_windows
from .tray import Tray, read_tray, GRID_EPS

MOUNT_ORDER = ("front_left","front_right","rear_left","rear_right")


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@dataclass(frozen=True)
class Study:
    source: Path
    source_hash: str
    variant: str
    projects: tuple
    ids: tuple
    shell: Path
    assembly: Path
    registration: dict
    mounts: tuple
    reserve: float
    edge: float

    def sources(self):
        return (self.source,self.shell,self.assembly,*self.projects)


@dataclass(frozen=True)
class Pair:
    study: Study
    boards: dict
    tray: Tray
    panel: dict
    model: dict

    def verify(self):
        if (digest(self.study.source) != self.study.source_hash or
            digest(self.study.shell) != self.panel["source_sha256"] or
            not assembly_matches_snapshot(self.study.assembly,self.model)):
            raise ValidationError("案例、壳体、装配参数或前窗 DXF 已改变，请重新读取。")
        for label, path in zip(("A","B"),self.study.projects):
            if not project_matches_snapshot(path,self.boards[label]):
                raise ValidationError(f"{label} 版工程或关联文件已变化，请保存并重新读取两版。")


def load_study(path, variant="offset"):
    source = Path(path).resolve()
    if source.suffix.lower()!=".json" or source.stat().st_size > 1024*1024:
        raise ValidationError("请选择本地共壳案例 JSON。")
    raw = source.read_bytes()
    data = read_object(raw, "共壳参数")
    if data.get("schema")!="board-shell-cohousing/1" or data.get("units")!="mm":
        raise ValidationError("共壳参数需要 board-shell-cohousing/1 和明确的 mm 单位。")

    def local(value,suffix):
        if not isinstance(value,str) or not value or Path(value).anchor or ":" in value or value.startswith(("//","\\")):
            raise ValidationError("请用案例目录或其上一级中的本地相对路径。")
        p = (source.parent/value).resolve()
        if not p.is_relative_to(source.parent.parent) or p.suffix.lower()!=suffix or not p.is_file():
            raise ValidationError(f"共壳案例缺少对应 {suffix} 文件，或路径超出样件目录。")
        return p

    try:
        inputs = (data["reference"],data["variants"][variant])
        files = tuple(local(obj["project"],".eprj3") for obj in inputs)
        ids = tuple(obj["pcb"] for obj in inputs)
        mounts = tuple(data["mounts"][key] for key in MOUNT_ORDER)
        if (len(set(mounts))!=4 or any(not isinstance(i,str) or not i.strip() for i in ids+mounts)
                or files[0].samefile(files[1])):
            raise ValidationError("请提供两份独立的原生工程、明确的 PCB 号与四个互异的安装孔标识。")
        reg = {k:_number(data["registration"][k],k) for k in
               ("origin_x","origin_y","rotation_deg","tolerance_mm","edge_tolerance_mm")}
        if reg["rotation_deg"] != 0 or min(reg["tolerance_mm"],reg["edge_tolerance_mm"])<0:
            raise ValidationError("两板须锁定相同轴向与基准，容差必须为非负数。")
        return Study(source,hashlib.sha256(raw).hexdigest(),variant,files,ids,local(data["tray"],".stl"),
                     local(inputs[1].get("assembly",data["assembly"]),".json"),
                     reg,mounts,_number(data["reserve_mm"],"附加余量"),
                     _number(data["edge_min_mm"],"最小留边"))
    except (KeyError,TypeError,IndexError) as exc:
        raise ValidationError("共壳案例缺少项目、配对、基准或所选改版参数。") from exc


def check_alignment(tray,model):
    """Do not quietly replace a conflicting side drawing with the mesh or vice versa."""
    if (len(model["walls"])!=1 or len(model.get("ports",[]))!=1 or
            not isinstance(model.get("stack"),dict)):
        raise ValidationError("需要一面前壁、一个矩形接口和装配堆叠。")
    wall,port = model["walls"][0],model["ports"][0]
    cut,_,error = _opening_bounds(wall,port.get("opening_layer"))
    outlines = [_rectangle(a["points"])[1] for a in wall["openings"] if _is_wall_outline(a["layer"])]
    if error or len(outlines)!=1 or len(wall["openings"])!=2:
        raise ValidationError(error or "前窗 DXF 需提供独立的前壁与单一开口。")
    stack = model["stack"]
    actual = [*cut[1],*outlines[0],*wall["anchor_xy_mm"],stack["base_z_mm"],stack["lid_inner_z_mm"]]
    expected = [*tray.window,tray.inside[0],0,tray.inside[2],tray.height,
                0,tray.inside[1],0,tray.height]
    if len(actual)!=len(expected) or any(abs(_number(u,"壁面尺寸")-v) > GRID_EPS for u,v in zip(actual,expected)):
        raise ValidationError("前窗 DXF、安装面、盖内高与壳体 STL 不一致。请核对原点、单位及版本。")


def bind_pair(study, a, b):
    """Bind two captured native boards to the same frame. Not an input file reader."""
    tray,panel = read_tray(study.shell)
    model = load_assembly_file(study.assembly)
    try:
        check_alignment(tray,model)
    except (KeyError,TypeError,IndexError) as exc:
        raise ValidationError("装配参数缺少前窗、板面或高度字段。") from exc
    for pcb,expected in zip((a,b),study.ids):
        if pcb.get("pcb_id") != expected or set(pcb.get("default_selected_hole_ids",[])) != set(study.mounts):
            raise ValidationError("板号或四个独立安装孔的身份与案例不符，不能沿用配对。")
        mounted = [h for h in pcb["holes"] if h["id"] in study.mounts]
        if len(mounted)!=4 or any(h.get("origin")!="standalone" or h.get("metallized") is not False for h in mounted):
            raise ValidationError("定位孔须为四个独立的非金属化圆孔。")
    return Pair(study,{"A":a,"B":b},tray,panel,model)


def capture(study,cli,workspace,progress=None):
    progress = progress or (lambda _:None)
    check_destination(workspace,study.sources())
    if study.projects[0].samefile(study.projects[1]):
        raise ValidationError("请选择不同的 A 版和 B 版工程。")
    before = [project_fingerprint(path) for path in study.projects]
    shell_hash = digest(study.shell)
    assembly = load_assembly_file(study.assembly)
    boards = []
    for label,path,board_id in zip(("A","B"),study.projects,study.ids):
        board = read_project(cli,path,board_id,workspace,lambda s:progress(f"{label} 版 · {s}"))
        boards.append(board)
        if board["source_sha256"] != before[len(boards)-1]:
            raise ValidationError(f"读取期间 {label} 版源文件有变化。请重新读取。")
    progress("复核内腔、定位孔和前壁截面…")
    pair = bind_pair(study,*boards)
    if digest(study.shell)!=shell_hash or pair.model["source_files"]!=assembly["source_files"]:
        raise ValidationError("读取期间壳体或装配尺寸发生变化。")
    pair.verify()
    return pair


def revised_model(model,window,required):
    new = deepcopy(model)
    port = new["ports"][0]
    port["required_clearance_mm"] = required
    opening = next(o for o in new["walls"][0]["openings"]
                   if o["layer"].casefold()==port["opening_layer"].casefold())
    x,z,X,Z = window
    opening["points"] = [[x,z],[X,z],[X,Z],[x,Z]]
    # Only a fresh re-read of the new DXF may give this proposal a source hash.
    for key in ("source_files","source_name"):
        new.pop(key,None)
    return new


def registration(study,panel):
    pairs = dict(zip(study.mounts,[h["id"] for h in panel["holes"]],strict=True))
    meta = panel["mesh_metadata"]
    return {**study.registration,"area_id":panel["areas"][0]["id"],
            "selected_hole_ids":list(study.mounts),"pairs":pairs,
            "mechanical_input":{"mode":"stl","axis":"z","units":"mm","level_mm":meta["level_mm"],
                                "max_chord_error_mm":.02,"source_sha256":panel["source_sha256"]}}


def evaluate(pair,panel,assembly):
    config = dict(registration(pair.study,panel),assembly=assembly)
    return {key:check_geometry(pcb,panel,config) for key,pcb in pair.boards.items()}


def _height_zones(result,registration):
    a = result["assembly"]
    s = a["stack"]
    top = s["pcb_top_z_mm"]
    lid = s["lid_inner_z_mm"]-top-s["required_top_clearance_mm"]
    zones = []
    for obj in a.get("obstacle_check",{}).get("obstacles",[]):
        if obj["kind"]!="solid" or obj["xy"]["shape"]!="polygon" or obj["z_range_mm"][0]<top:
            continue
        level = obj["z_range_mm"][0]-obj["required_clearance_mm"]-top
        local = [[u-registration["origin_x"],v-registration["origin_y"]] for u,v in obj["xy"]["points"]]
        zones.append({"id":obj["id"],"board_xy":local,"max_height_mm":round(min(level,lid),8)})
    return {"nominal_lid_limit_mm":round(lid,8),"board_top_mm":top,"zones":zones,
            "scope":"只在元件投影与指定上方实心障碍相交时使用该处高度限值，邻近边缘仍须按空间净距复核。"}


def _reasons(after):
    issues = []
    for label,r in after.items():
        if r["passed"]:
            continue
        items = [str(h["name"])+" 孔位异常" for h in r["rows"] if not h["passed"]]
        if not r["outline_passed"]:
            items.append("板框越界")
        a = r["assembly"]
        for item in a["height_rows"]+a["port_rows"]:
            if not item["passed"]:
                items.append(item.get("ref","装配")+" · "+item["message"])
        for item in a.get("obstacle_check",{}).get("rows",[]):
            if not item["passed"]:
                items.append(f"{item.get('obstacle_id','?')} × {item.get('ref','?')} · {item['message']}")
        issues.extend(f"{label} 版 · {text}" for text in (items or ["堆叠或资料不满足要求。"]))
    return issues


def analyse(pair, *,lock="free",reserve=None,max_width=None):
    if lock not in LOCKS:
        raise ValidationError("请明确选择一种开口锁定方式。")
    a,b = pair.boards["A"],pair.boards["B"]
    s = pair.study
    limits = solve_windows(a,b,s.registration,pair.model,reserve=s.reserve if reserve is None else reserve,
                           edge=s.edge,max_width=max_width)
    changes = design_changes(a,b,limits["ref"])
    original = revised_model(pair.model,limits["original"],limits["required_mm"])
    before = evaluate(pair,pair.panel,original)
    selected = limits["solutions"][lock]
    issues = changes["issues"]+selected["reasons"]
    basis = "modelled"
    if "obstacles" not in pair.model and pair.model.get("confirmed_no_local_obstacles") is True:
        basis = "confirmed-none"
    elif pair.model.get("obstacles") and pair.model.get("confirmed_no_local_obstacles") is True:
        basis = "conflict"
        issues.append("局部障碍清单与无障碍确认冲突，请核对装配文件。")
    elif not pair.model.get("obstacles"):
        basis = "missing"
        issues.append("缺少局部障碍数据。请提供加强筋等几何，或明确核查并声明没有局部障碍。")
    after = {}
    if not issues:
        candidate = revised_model(pair.model,selected["window"],limits["required_mm"])
        after = evaluate(pair,pair.panel,candidate)
        issues.extend(_reasons(after))
    return {"status":"blocked" if issues else "pass","lock":lock,"limits":limits,"selected":selected,
            "reasons":issues,"changes":changes,"before":before,"after":after,
            "local_basis":basis,"heights":_height_zones(before["A"],s.registration)}
