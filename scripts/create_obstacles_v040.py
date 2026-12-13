"""Create the five declared digital obstacle samples without editing EDA or imported geometry."""
from copy import deepcopy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "samples/control-enclosure"
CASES = (
    ("pillar", "局部 · 壳内圆柱穿板", 0, 12),
    ("rib", "局部 · 加强筋碰到 C4", 26, 32),
    ("rib-tight", "局部 · 加强筋净距不足", 28.3, 32),
    ("rib-clear", "局部 · 加强筋避让后", 29, 32),
    ("rib-unknown", "局部 · U1 占位未知", 29, 32),
)
SOURCE = {"kind": "assembly_spec", "title": "原创数字样件 · 局部占位设计 A",
          "notes": "用于验证算法的显式设计输入，未作厂家尺寸或实物测量承诺。XY 默认以原生封装原点为中心。"}


def shape(ref):
    if ref in ("C4", "D1", "D2"):
        return {"shape": "circle", "radius_mm": 5 if ref == "C4" else 2.7}
    size = {"J1": [10.16, 9.2], "J2": [11, 8], "U1": [7, 7]}.get(ref, [2.2, 1.4])
    return {"shape": "rect", "size_xy_mm": size}


def build():
    baseline = json.loads((FOLDER/"assembly-normal.json").read_text("utf-8-sig"))
    manifest = ROOT / "samples/cases.json"
    original = manifest.read_bytes()
    doc = json.loads(original.decode("utf-8-sig"))
    template = next(item for item in doc["cases"] if item["id"] == "stl-right-v-notch")
    ids = {"local-" + name for name, *_ in CASES}
    doc["cases"] = [item for item in doc["cases"] if item["id"] not in ids]
    for ref, profile in baseline["component_profiles"].items():
        profile["xy_envelope"] = {**shape(ref), "center_xy_mm": [0, 0], "source": SOURCE}
    for name, label, low, high in CASES:
        data = deepcopy(baseline)
        if name == "rib-unknown":
            del data["component_profiles"]["U1"]["xy_envelope"]
        xy = ({"shape": "circle", "radius_mm": 3, "id": "P1"} if name == "pillar" else
              {"shape": "rect", "size_xy_mm": [4, 16], "id": "RIB1"})
        data["obstacles"] = [{**xy, "kind": "solid", "center_xy_mm": [78.5, 60],
                              "z_range_mm": [low, high], "required_clearance_mm": 1, "source": SOURCE}]
        target = FOLDER / ("assembly-" + name + ".json")
        encoded = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        if target.exists() and target.read_bytes() != encoded:
            raise ValueError(f"{target.name} 已有本地修改，请核对后处理。")
        if not target.exists():
            target.write_bytes(encoded)
        doc["cases"].append({**template, "id": "local-" + name, "name": label,
                             "stl":"samples/stl-original/normal-binary.stl",
                             "assembly":target.relative_to(ROOT).as_posix()})
    text = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    if b"\r\n" in original:
        text = text.replace("\n", "\r\n")
    manifest.write_bytes(text.encode("utf-8"))


if __name__ == "__main__":
    build()
