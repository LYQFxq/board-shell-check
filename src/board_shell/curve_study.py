"""A shared, re-verifiable design study for the GUI, CLI, and trial hand-off."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import hashlib
import json
import os
import tempfile

from .core import ValidationError
from .curve_fit import fit
from . import footprint
from . import __version__
from .input_guard import read_object, check_destination
from .layout_scene import review_scene, target
from .module_library import fields, val, vec, block, caption
from .parts import select_part
from .trial_link import verify


@dataclass(frozen=True)
class Study:
    path: Path
    mesh: dict
    report: dict
    proof: object = None
    _stamp: bytes = field(init=False,repr=False)

    def _digest(self):
        return hashlib.sha256(json.dumps(self.report,sort_keys=True,allow_nan=False,
                                         separators=(",",":")).encode()).digest()

    def __post_init__(self):
        object.__setattr__(self,"_stamp",self._digest())

    def verify(self):
        if self._stamp != self._digest() or self.report["source_sha256"] != self.mesh["source_sha256"]:
            raise ValidationError("试装结果或板框已经变化，请重新检查后再联动。")
        if not self.path.is_file() or hashlib.sha256(self.path.read_bytes()).hexdigest() != self.mesh["source_sha256"]:
            raise ValidationError("壳体文件已变化，请刷新分件并重新检查。")
        if self.proof is not None:
            verify(self.proof)


def reviewed_targets(folder):
    """Use verified native-board targets, never carry the old enclosure into the new one."""
    root = Path(folder)
    if root.name.casefold() == "review.json" and root.is_file():
        root = root.parent
    scene = review_scene(root)
    items = []
    for key in ("A","B"):
        name = f"after-{key}/检查结果.json"
        raw = (root/name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != scene["sources"][name]:
            raise ValidationError("两版来源在复核中变化，请重读。")
        data = read_object(raw,"板壳复核")
        entries = data["result"]["assembly"]["obstacle_check"]["targets"]
        if len(entries) != 1+len(data["pcb"]["components"]):
            raise ValidationError(f"{key} 版 PCB 或元件包络不完整。")
        for entry in entries:
            record = target(entry, key, False)
            item = dict(board=key, ref=record["ref"], box=record["box"])
            if record.get("outline_mm"):
                item["outline_mm"] = record["outline_mm"]
            items.append(item)
    return items, scene


def analyse(path, units, *, part=None, expected_sha=None, items=(), review=None, gap=.3,
            shift=(0.,0.,0.), index=None):
    path = Path(path).resolve()
    if index is not None:
        if (index.path.resolve() != path or index.units != units or
                expected_sha is not None and index.sha != expected_sha):
            raise ValidationError("分件依据已变化，请重新载入 STL。")
        mesh = index.choose(part)
    else:
        mesh = select_part(path, units, part, expected_sha)
    items=manual_items(items)
    gap = val(gap, "每面预留", 0., 100.)
    shift = vec(shift,3,"平移")
    specs = []
    proof = None
    refs = {}
    effective = gap
    if review is not None:
        specs, scene = reviewed_targets(review)
        proof, refs = scene.proof, scene["sources"]
        effective = max(gap,scene["gap_floor"])
    specs.extend(items)
    shifted = []
    for s in specs:
        item = dict(s,box=[a+b for a,b in zip(block(s.get("box")),shift*2)])
        if "outline_mm" in s:
            item["outline_mm"] = [[x+shift[0],y+shift[1]] for x,y in s["outline_mm"]]
        shifted.append(item)
    doc = fit(mesh, shifted, effective)
    doc.update(version=__version__,review_hashes=refs, requested_mm=gap, shift_mm=shift,
               manual=[dict(s,box=block(s["box"])) for s in items],
               registration="explicit-xyz-translation", source_mode="review" if review is not None else "manual")
    if proof:
        doc["warnings"].append("已复算两版电路板与器件包络，不继承旧外壳的筋、柱或插拔通道。预留取输入与原复核要求中较大值。")
    study = Study(path, mesh, doc, proof)
    study.verify()
    return study


def _read(path, label):
    path = Path(path)
    if path.stat().st_size > 4*1024**2:
        raise ValidationError(label+"超过 4 MB。")
    return read_object(path.read_bytes(),label)


def manual_items(items):
    if not isinstance(items,(list,tuple)) or len(items)>150:
        raise ValidationError("手动包络应为最多 150 项的数组。")
    clean=[]
    seen=set()
    for i,item in enumerate(items,1):
        fields(item,("ref","box","board","outline_mm"))
        ref=caption(item.get("ref"),f"第 {i} 行位号")
        board=item.get("board","")
        if "|" in ref or board not in ("A","B","") or (board,ref) in seen:
            raise ValidationError(f"第 {i} 行版次仅限 A、B 或空，位号不得重复或含 | 。")
        seen.add((board,ref))
        box=block(item.get("box"),f"第 {i} 行包络")
        if min(b-a for a,b in zip(box,box[3:])) < .0001:
            raise ValidationError(f"第 {i} 行包络厚度不能小于 0.0001 mm。")
        clean.append(dict(ref=ref,board=board,box=box))
        if "outline_mm" in item:
            clean[-1]["outline_mm"] = footprint.outline(dict(item,ref=ref),box)
    return clean


def read_boxes(path):
    doc = _read(path,"包络清单")
    fields(doc,("schema","units","items"))
    if doc.get("schema") != "board-shell/boxes-1" or doc.get("units") != "mm" or not isinstance(doc.get("items"),list):
        raise ValidationError("请使用毫米包络清单。格式见 samples/curved/palm.json。")
    if not doc["items"]:
        raise ValidationError("清单里没有包络，原有输入已保留。")
    return manual_items(doc["items"])


def replay(path, record, review=None):
    doc = _read(record,"曲面试装记录")
    if doc.get("schema") != "board-shell/curve-fit-1":
        raise ValidationError("请选择曲面试装导出的 curve.json。")
    if doc.get("source_mode") == "review" and review is None:
        raise ValidationError("该记录还需要原共壳报告 review.json，请一并指定。")
    try:
        study = analyse(path,doc["declared_units"], part=doc["part"],expected_sha=doc["source_sha256"],
                        items=doc["manual"],review=review,gap=doc["requested_mm"],shift=doc["shift_mm"])
    except (IndexError, KeyError, TypeError) as exc:
        raise ValidationError("重算参数不完整。") from exc
    from .replay_guard import same_geometry
    if not same_geometry(study.report,doc):
        raise ValidationError("重新计算与原记录不一致，未沿用原结论。请复核版本、源文件和参数。")
    return study


def save(study, destination):
    from .curve_view import offline
    study.verify()
    target = Path(destination).absolute()
    check_destination(target,[study.path])
    if os.path.lexists(target):
        raise ValidationError("请选择全新目录，已有报告不会被替换。")
    files = dict(json="curve.json",html="曲面试装.html")
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".curve-",dir=target.parent) as tmp:
        stage = Path(tmp)/"export"
        stage.mkdir()
        (stage/files["json"]).write_text(json.dumps(study.report,ensure_ascii=False,indent=2,allow_nan=False),"utf-8")
        (stage/files["html"]).write_text(offline(study),"utf-8")
        study.verify()
        if os.path.lexists(target):
            raise ValidationError("目标已存在，请选新目录。")
        stage.rename(target)
    return {key:target/name for key,name in files.items()}
