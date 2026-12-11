"""Create an original V-notch mesh fixture; design inputs are not acceptance."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
from create_stl_samples import plate_triangles, write_stl

ROOT = Path(__file__).resolve().parents[1]
FILENAME = "right-v-notch-binary.stl"
EXPECTED = {
    "schema": "original-notch-independent-expectations/1",
    "status": "design-expectations-not-acceptance",
    "units": "mm", "outer_bbox_xy_mm": [18, 18, 102, 82], "z_range_mm": [-3, 0],
    "section": {"axis": "z", "level_mm": -1.5, "max_chord_error_mm": .02},
    "deformation": "x_new=x-8*max(0,(x-85)/17)*max(0,1-abs(y-50)/12); y,z unchanged",
    "right_edge_apex_mm": [94, 50], "right_notch_y_range_mm": [38, 62],
    "pcb_datum_mm": [20, 20], "pcb_size_mm": [80, 60],
    "independent_counterexample_point_mm": [100, 50],
    "nominal_pcb_right_edge_outside_y_interval_mm": [41, 59],
    "horizontal_intrusion_at_y50_mm": 6,
    "expected_hole_centers": {"H1": [25, 25], "H2": [95, 25], "H3": [95, 75], "H4": [25, 75]},
    "explicit_pairs": {"H1": "S1", "H2": "S2", "H3": "S4", "H4": "S3"},
    "expected_mesh": {"triangles": 1792, "connected_surface_shells": 1, "section_circles": 4,
                      "all_circle_quality": "fine"},
    "expected_result": {"four_selected_holes": "pass", "outline_passed": False, "status": "fail",
                        "four_bbox_overruns_mm": 0, "real_polygon_outline_violations_nonempty": True},
    "scope": "Original digital mesh. The 6 mm X-direction design difference is not a generic penetration-depth calculation or physical/full-3D acceptance."
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def notch_triangles():
    def deform(vertex):
        x, y, z = vertex
        return x - 8 * max(0., (x - 85) / 17) * max(0., 1 - abs(y - 50) / 12), y, z
    return [tuple(deform(v) for v in triangle) for triangle in plate_triangles()]


def create(output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    targets = [output / name for name in (FILENAME, "right-v-notch-expected.json", "right-v-notch-spec.json")]
    if any(p.exists() for p in targets):
        raise ValueError("Refuse to overwrite original notch inputs; choose another output directory")
    targets[1].write_text(json.dumps(EXPECTED, ensure_ascii=False, indent=2) + "\n", "utf-8")
    triangles = notch_triangles()
    write_stl(targets[0], triangles)
    expected_sha = "fc95640914b9a1f33242f3ebef7518eb797dbf36759d26d963ff024d3b39943b"
    if sha(targets[0]) != expected_sha:
        raise ValueError("Regenerated geometry differs from the independently trialled original fixture")
    spec = {"schema": "board-shell-notch-design-input/1", "generated_input_not_acceptance": True,
            "generator": "scripts/create_notch_sample_v032.py", "units": "mm",
            "geometry_sha256": sha(targets[0]), "triangles": len(triangles),
            "section": EXPECTED["section"], "expected_file": targets[1].name,
            "expected_sha256": sha(targets[1]), "explicit_pairs": EXPECTED["explicit_pairs"]}
    targets[2].write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", "utf-8")
    return spec


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "samples/stl-original")
    print(json.dumps(create(parser.parse_args().output), ensure_ascii=False, indent=2))
