"""Write a new local design variant with only its declared dependent DXFs."""
from copy import deepcopy
from datetime import datetime
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .assembly import load_assembly_file
from .core import ValidationError, _number
from .input_guard import check_destination, read_object
from .obstacles import normalize_obstacle

STACK_FIELDS = {"base_z_mm":"底板基准 Z", "standoff_mm":"支柱高度", "pcb_thickness_mm":"PCB 厚度",
                "lid_inner_z_mm":"盖板内面 Z", "required_top_clearance_mm":"顶面要求净距",
                "required_bottom_clearance_mm":"底面要求净距"}


def _verified_bytes(path, expected):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValidationError("输入已变化。请重新选择装配参数后编辑。")
    return data


def apply_dimensions(snapshot, updates, obstacle=None, index=None):
    """Independent draft with exactly the same dimensional checks before preview or save."""
    data = deepcopy(snapshot)
    # A draft must never inherit a loadable source-file identity.
    data.pop("source_files",None)
    data.pop("source_name",None)
    obstacle = deepcopy(obstacle)
    stack = data.get("stack")
    if not isinstance(stack, dict) or any(key not in STACK_FIELDS for key in updates):
        raise ValidationError("请检查装配堆叠参数。")
    for key, label in STACK_FIELDS.items():
        value = _number(updates.get(key, stack.get(key)), label)
        if key in ("standoff_mm", "pcb_thickness_mm") and value <= 0:
            raise ValidationError(label + "必须大于零。")
        if key.startswith("required_") and value < 0:
            raise ValidationError(label + "不能为负数。")
        stack[key] = value
    if stack["lid_inner_z_mm"] <= stack["base_z_mm"]:
        raise ValidationError("盖板内面须高于底板基准。")
    if obstacle is not None:
        normalize_obstacle(obstacle)
        items = data.setdefault("obstacles", [])
        if not isinstance(items, list):
            raise ValidationError("障碍列表无效，请修正装配文件。")
        if index is None:
            items.append(obstacle)
        elif type(index) is int and 0 <= index < len(items):
            items[index] = obstacle
        else:
            raise ValidationError("所选障碍不属于本次装配。")
        ids = [normalize_obstacle(s)["id"].casefold() for s in items]
        if len(set(ids)) != len(ids):
            raise ValidationError("障碍编号已存在。请选择修改已有对象，或改用唯一编号。")
    return data


def save_variant(parent, source, snapshot, updates, obstacle=None, index=None, *, project=None):
    """Author a trial. Never edit in place or trust a path in the caller's snapshot."""
    check_destination(parent, [project, source])
    source, parent = Path(source).resolve(), Path(parent).resolve()
    fresh = load_assembly_file(source)
    if fresh != snapshot:
        raise ValidationError("装配参数或侧板已改变。请重新载入后编辑。")
    hashes = fresh["source_files"]
    data = read_object(_verified_bytes(source, hashes[source.name]), "装配尺寸")
    data = apply_dimensions(data, updates, obstacle, index)
    stack = data["stack"]
    data["variant_basis"] = {"input_json_sha256":hashes[source.name], "kind":"assembly_spec",
                             "title":"本地试算输入，未作实物测量", "stack_changes_mm":{
                                 key: stack[key] for key in STACK_FIELDS if stack[key] != fresh["stack"].get(key)}}
    # Only a declared side-panel file with matching bytes can enter the new directory.
    sides = {}
    for wall in data["walls"]:
        side = (source.parent/wall["openings_dxf"]).resolve()
        if side.suffix.lower() != ".dxf" or not side.is_relative_to(source.parent):
            raise ValidationError("侧板只接受装配目录中的普通 DXF 文件。")
        key = side.relative_to(source.parent).as_posix()
        if key not in hashes:
            raise ValidationError("侧板引用变化，请重新读取。")
        if key not in sides:
            sides[key] = (f"side-{len(sides)+1:02}.dxf", _verified_bytes(side, hashes[key]))
        wall["openings_dxf"] = sides[key][0]
        wall.pop("openings", None)
    for key in ("source_name","source_files"):
        data.pop(key, None)
    payload = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    parent.mkdir(exist_ok=True, parents=True)
    target = parent / ("板壳试算_" + datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid4().hex[:8])
    with TemporaryDirectory(dir=parent, prefix=".boardshell-") as scratch:
        staged = Path(scratch)/"trial"
        staged.mkdir()
        for filename, content in sides.values():
            (staged/filename).write_bytes(content)
        path = staged / "assembly-variant.json"
        path.write_text(payload, encoding="utf-8")
        load_assembly_file(path)
        staged.rename(target)
    return target/path.name
