"""Rebuild the new original upright tray from the control board family's declared dimensions."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from board_shell.tray import Tray, read_tray, stl_bytes


def reference():
    dims = json.loads((ROOT/"samples/control-enclosure/mechanical-dimensions.json").read_text("utf-8"))
    b,w,s = dims["bottom"],dims["walls"],dims["standoffs"]
    return Tray(tuple(b["outer_xy_mm"]), tuple(w["inner_xy_mm"]),b["thickness_mm"], w["thickness_mm"],
                w["height_mm"],tuple(dims["front_service_opening"]["rect_uz_mm"]),
                tuple(tuple(s["global_holes"][key]) for key in ("H1","H2","H4","H3")),
                s["mounting_hole_diameter_mm"])


if __name__ == "__main__":
    tray = reference()
    target = ROOT/"samples/cohousing/front-tray.stl"
    target.parent.mkdir(exist_ok=True)
    data = stl_bytes(tray)
    if not target.exists():
        target.write_bytes(data)
    if target.read_bytes()!=data or read_tray(target)[0] != tray:
        raise SystemExit("Reference tray differs from the declared geometry. Kept the original.")
    print(target.name, len(data),"bytes; dimensions, mesh boundary and topology verified")
