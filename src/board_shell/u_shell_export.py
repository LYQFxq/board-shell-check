"""Read back exported U shells against the selected PCB, then publish as a set."""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import math

from . import __version__
from .core import ValidationError, check_geometry, read_dxf, transform_point
from .eda import COMPONENT_PAD_NOTICE, project_matches_snapshot
from .input_guard import check_destination
from .stl import read_stl, slice_stl
from .tray import _binary
from .u_shell import candidates, plan, surface

# Original sample paths and offline extracts are both explicit and local.
SAMPLES = {
    "四孔样板": ("baseline", "baseline/四孔测试.eprj3"),
    "H3 改孔": ("h3-offset", "h3-offset/四孔测试.eprj3"),
    "控制板": ("control", "control-board-family/normal/ControlInterface5V.eprj3"),
}
_DIGESTS = {
    "四孔样板": "fbe6d6431181e3e94f252901433efa67749c2b0e33c7a7b6d100ed643c33c4fa",
    "H3 改孔": "fb6735f254d37956a1f691372dce94e55994edbb62a813a6a57c355671cdb5bc",
    "控制板": "f0e26c5382cf874aeb837be5491894376d81380fae178cc609804aec60a083db",
}


def source_notice(pcb):
    # Keep CLI compatibility, session and other warnings. This workspace
    # filters out electrical holes even when the generic reader lists them.
    total = len(pcb["holes"])
    usable = len(candidates(pcb))
    summary = f"{total} 个圆孔中有 {usable} 个独立、无网络的非金属化孔可选。"
    extra = [s for s in pcb.get("warnings", []) if s != COMPONENT_PAD_NOTICE]
    return " ".join([summary, *extra])


def sample(root, key):
    file = Path(root) / "samples" / "u-shell" / (SAMPLES[key][0]+".json")
    raw = file.read_bytes()
    if sha256(raw.replace(b"\r\n", b"\n")).hexdigest() != _DIGESTS[key]:
        raise ValidationError("内置样板记录已变化，请重新解压软件或直接读取工程。")
    return json.loads(raw)


def ensure_current(project, pcb):
    if project is not None and not project_matches_snapshot(project, pcb):
        raise ValidationError("工程或关联文件已变动，已停止导出。请重新读取 PCB。")


def drawing(shell, guide=False):
    """ASCII AC1015 millimetres. No lines outside the separate fold guide."""
    lines = []
    def add(*values):
        lines.extend(f"{v:.9f}" if isinstance(v, float) else str(v) for v in values)
    add(0,"SECTION",2,"HEADER",9,"$ACADVER",1,"AC1015",9,"$INSUNITS",70,4,
        9,"$MEASUREMENT",70,1,9,"$HANDSEED",5,"300",
        9,"$EXTMIN",10,0,20,0,30,0,9,"$EXTMAX",10,shell.flat[0],20,shell.flat[1],30,0,
        0,"ENDSEC",0,"SECTION",2,"TABLES")
    add(0,"TABLE",2,"LTYPE",5,"10",330,"0",100,"AcDbSymbolTable",70,1,
        0,"LTYPE",5,"11",330,"10",100,"AcDbSymbolTableRecord",100,"AcDbLinetypeTableRecord",
        2,"CONTINUOUS",70,0,3,"Solid line",72,65,73,0,40,0,0,"ENDTAB")
    layers = [("0",7), ("CUT",7)]
    if guide:
        layers.append(("BEND_UP",4))
    add(0,"TABLE",2,"LAYER",5,"20",330,"0",100,"AcDbSymbolTable",70,len(layers))
    for i,(name, color) in enumerate(layers):
        add(0,"LAYER",5,str(21+i),330,"20",100,"AcDbSymbolTableRecord",100,"AcDbLayerTableRecord",
            2,name,70,0,62,color,6,"CONTINUOUS")
    add(0,"ENDTAB",0,"ENDSEC",0,"SECTION",2,"ENTITIES")
    add(0,"LWPOLYLINE",5,100,100,"AcDbEntity",8,"CUT",100,"AcDbPolyline",90,4,70,1)
    width, depth = shell.flat
    for x,y in ((0,0), (width,0), (width,depth), (0,depth)):
        add(10,x,20,y)
    for i,h in enumerate(shell.holes):
        add(0,"CIRCLE",5,101+i,100,"AcDbEntity",8,"CUT",100,"AcDbCircle",
            10,h.x+shell.shift,20,h.y,30,0,40,h.diameter/2)
    if guide:
        for i,x in enumerate(shell.folds):
            add(0,"LINE",5,201+i,100,"AcDbEntity",8,"BEND_UP",100,"AcDbLine",
                10,x,20,0,30,0,11,x,21,depth,31,0)
    add(0,"ENDSEC",0,"EOF")
    return ("\r\n".join(lines)+"\r\n").encode("ascii")


def _compare(pcb, shell, panel, flat):
    # Expected centres come directly from PCB + fixed translation/rotation.
    # No best-fit registration or re-centring using the observed holes.
    config = shell.placement(flat)
    expected = {h["id"]: h for h in pcb["holes"]}
    if len(panel["areas"]) != 1 or len(panel["holes"]) != len(shell.holes):
        raise ValidationError("回读轮廓或圆孔数量不一致，未导出。")
    pairs = {}
    for h in shell.holes:
        original = expected[h.ident]
        target = transform_point((original["x"], original["y"]), config)
        match = [p for p in panel["holes"] if math.dist(target, (p["x"], p["y"])) < .001]
        if len(match) != 1 or abs(original["diameter"] - match[0]["diameter"]) > .001:
            raise ValidationError(f"{h.label} 回读孔心或直径与 PCB 不符。")
        pairs[h.ident] = match[0]["id"]
    config.update(area_id=panel["areas"][0]["id"], pairs=pairs, selected_hole_ids=list(pairs),
                  tolerance_mm=.02, edge_tolerance_mm=.0001)
    if not flat:
        config["mechanical_input"] = dict(mode="stl", units="mm", axis="z",
            level_mm=panel["mesh_metadata"]["level_mm"], max_chord_error_mm=.02,
            source_sha256=panel["source_sha256"])
    result = check_geometry(pcb, panel, config)
    if not result["passed"] or result["status"] != "pass":
        raise ValidationError("回读后板框或孔位未通过几何复核，本次不交付文件。")
    return dict(placement=config, max_delta_mm=result["max_deviation_mm"],
                rows=result["rows"], outline_passed=result["outline_passed"])


def verify(directory, shell, pcb):
    path = Path(directory)
    flat = read_dxf(path / "flat.dxf")
    w,d = shell.flat
    expected = [(0,0), (w,0), (w,d), (0,d)]
    if (len(flat["areas"]) != 1 or flat["warnings"]
            or any(math.dist(p,q) > .00001 for p,q in zip(flat["areas"][0]["points"],expected))
            or any(p["layer"] != "CUT" for p in flat["holes"]+flat["areas"])):
        raise ValidationError("展开 DXF 外框或图层与计划不符。")
    if (path/"fold-guide.dxf").read_bytes() != drawing(shell, True):
        raise ValidationError("折弯示意文件不一致。")
    mesh = read_stl(path / "tray.stl", "mm")
    box = mesh["bounds_mm"]
    if math.dist(box["min"], (0,0,0)) > .0002 or math.dist(box["max"],shell.outside) > .0002:
        raise ValidationError("回读 STL 外形尺寸不符。")
    # Never cut through a bend vertex, including for non-default radii.
    thickness = shell.settings.thickness
    heights = {p[2] for tri in mesh["triangles_mm"] for p in tri}
    level = max((thickness*f for f in (.5,.4,.6,.3,.7)),
                key=lambda z: min(abs(value-z) for value in heights))
    section = slice_stl(mesh, "z", level)
    return {"flat":_compare(pcb, shell, flat, True),
            "formed":_compare(pcb, shell, section, False),
            "topology":mesh["quality"], "section_z_mm":level,
            "triangle_count":len(mesh["triangles_mm"])}


def export(parent, pcb, shell, *, project=None, demo=None):
    """Require a verified sample or current saved native input. Never replace a run."""
    if (project is None) == (demo is None):
        raise ValidationError("请指定唯一的试算来源。")
    if demo is not None and demo not in SAMPLES:
        raise ValidationError("未识别的离线样板。")
    if shell != plan(pcb, [h.ident for h in shell.holes], shell.settings):
        raise ValidationError("当前孔位或尺寸已变化，请重新生成。")
    ensure_current(project, pcb)
    parent = Path(parent).resolve()
    target = parent / datetime.now().strftime("U形底壳-%Y%m%d-%H%M%S-%f")
    check_destination(target, [project])
    parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=parent, prefix=".u-shell-") as staging:
        folder = Path(staging) / "result"
        folder.mkdir()
        (folder/"tray.stl").write_bytes(_binary(surface(shell)))
        (folder/"flat.dxf").write_bytes(drawing(shell))
        (folder/"fold-guide.dxf").write_bytes(drawing(shell, True))
        checks = verify(folder, shell, pcb)
        report = dict(schema="board-shell-u/1", version=__version__, units="mm",
            source={"demo":demo, "scope_notice":source_notice(pcb), **{key: pcb.get(key) for key in
                ("source_name","pcb_id","source_sha256","eda_version","component_count","warnings")}},
            settings=asdict(shell.settings), board_mm=[shell.width,shell.depth],
            outside_mm=shell.outside, flat_mm=shell.flat, bend_x_mm=shell.folds,
            allowance_mm=shell.allowance, leg_mm=shell.leg,
            holes=[dict(id=h.ident, name=h.label, diameter_mm=h.diameter,
                        formed_xy_mm=[h.x,h.y], flat_xy_mm=[h.x+shell.shift,h.y]) for h in shell.holes],
            checks=checks, scope="selected-pad geometry only; not manufacturing approval")
        from .u_shell_report import render
        (folder/"尺寸复核.html").write_text(render(report), encoding="utf-8")
        report["files"] = {f.name:sha256(f.read_bytes()).hexdigest() for f in folder.iterdir()}
        (folder/"dimensions.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        ensure_current(project, pcb)
        folder.rename(target)
    return target, report
