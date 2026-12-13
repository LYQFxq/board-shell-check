"""Cross-checks for disagreements across side views, package sizes and revisions."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from test_assembly import ROOT, fixture
from test_report_delivery import fixture as geometry_fixture
from board_shell.assembly import check_assembly, load_assembly_file
from board_shell.core import ValidationError, check_geometry
from board_shell.report import export_report
from board_shell.review import compare_results, issues, load_reference


def assembly_inputs():
    components, _, model = fixture()
    pcb, panel, cfg, _ = geometry_fixture()
    pcb.update(components=components["components"], component_count=2, coverage={"status":"complete"})
    cfg.update(assembly=model, origin_x=20, origin_y=20)
    return pcb, panel, cfg


def compared(pcb, panel, cfg, edit):
    before = {"pcb":deepcopy(pcb), "panel":deepcopy(panel), "result":check_geometry(pcb, panel, cfg)}
    edit()
    return compare_results(before, pcb, panel, check_geometry(pcb, panel, cfg))


class AssemblyInterlockTests(unittest.TestCase):
    def test_a_port_above_the_declared_package_or_below_the_board_requires_review(self):
        pcb, config, model = fixture()
        model["component_profiles"]["J1"]["max_height_mm"] = 1
        model["component_profiles"]["C4"]["max_height_mm"] = 2
        model["stack"]["lid_inner_z_mm"] = 15
        for z in ([0, 13.8], [-.5, 1]):
            model["ports"][0]["z_limits_mm"] = z
            result = check_assembly(pcb, config, model)
            with self.subTest(z=z):
                self.assertFalse(result["passed"])
                self.assertEqual(result["status"], "incomplete")
                self.assertIn("port_height_mismatch", result["port_rows"][0]["missing"])
                self.assertIn("J1", result["port_rows"][0]["message"])
                self.assertFalse(next(r for r in result["height_rows"] if r["ref"]=="J1")["passed"])

    def test_side_outline_cannot_turn_an_offset_opening_into_a_pass(self):
        pcb, cfg, _ = fixture()
        m = load_assembly_file(ROOT/"samples/control-enclosure/assembly-bad-opening.json")
        pcb["components"][0]["footprint_id"] = m["component_profiles"]["J1"]["footprint_id"]
        wall = m["walls"][0]
        outer = next(x for x in wall["openings"] if x["layer"]=="WALL_OUTLINE")
        for layer, only in (("WALL_OUTLINE", True), ("custom",False)):
            copy = deepcopy(outer)
            copy["layer"] = layer
            wall["openings"] = [copy] + ([] if only else [dict(copy, id="inner", layer="real",
                       points=[[30,10],[35,10],[35,15],[30,15]])])
            m["ports"][0]["opening_layer"] = layer
            row = check_assembly(pcb, cfg, m)["port_rows"][0]
            with self.subTest(layer=layer):
                self.assertEqual(row["status"], "incomplete")
                self.assertIn("opening_is_outline", row["missing"])

    def test_an_opening_crossing_the_plate_edge_needs_review(self):
        pcb, cfg, m = fixture()
        m["walls"][0]["openings"].append({"id":"edge","layer":"WALL_OUTLINE",
                                        "points":[[0,0],[45,0],[45,30],[0,30]]})
        row = check_assembly(pcb,cfg,m)["port_rows"][0]
        self.assertEqual(row["status"], "incomplete")
        self.assertIn("opening_outside_wall", row["missing"])


class RevisionTrustTests(unittest.TestCase):
    def test_malformed_incomplete_port_records_can_still_be_navigated(self):
        for kind in ("ports", "component", "early_stack"):
            pcb, panel, cfg = assembly_inputs()
            model = cfg["assembly"]
            if kind=="ports":
                model["ports"] = 32
            elif kind=="component":
                model["ports"][0]["component_ref"] = ["J1"]
            else:
                model["ports"] = [{"id":[], "component_ref":[]}]
                model["stack"].pop("pcb_thickness_mm")
            with self.subTest(kind=kind):
                checked = check_geometry(pcb,panel,cfg)
                self.assertEqual(checked["status"],"incomplete")
                self.assertTrue(any(row["status"]=="incomplete" for row in issues(checked)))

    def test_legacy_reference_with_bad_default_list_or_missing_stl_basis_is_rejected(self):
        original = ROOT/"tests/fixtures/v031-normal/native-normal.json"
        self.assertTrue(load_reference(original)["result"]["passed"])
        source = json.loads(original.read_text("utf-8-sig"))
        for key in ("defaults", "mesh_metadata", "quality", "basis", "axis"):
            bad = deepcopy(source)
            if key == "defaults":
                bad["pcb"]["default_selected_hole_ids"] = [{}]
            elif key == "mesh_metadata":
                bad["panel"].pop(key)
            else:
                bad["panel"]["mesh_metadata"].pop(key)
            with self.subTest(field=key), tempfile.TemporaryDirectory() as temp:
                file = Path(temp)/"damaged.json"
                file.write_text(json.dumps(bad),"utf-8")
                with self.assertRaises(ValidationError):
                    load_reference(file)

    def test_report_keeps_legal_hole_ids_that_look_like_metadata(self):
        pcb, plate, cfg, _ = geometry_fixture()
        for hole, key in zip(pcb["holes"], ["path","triangles","raw_bytes","work_path"]):
            cfg["pairs"][key] = cfg["pairs"].pop(hole["id"])
            hole["id"] = key
        result = check_geometry(pcb,plate,cfg)
        with tempfile.TemporaryDirectory() as temp:
            report = export_report(temp,pcb,plate,cfg,result)
            stored = json.loads(Path(report["json"]).read_text("utf-8"))
            self.assertEqual(stored["config"]["pairs"],cfg["pairs"])
            self.assertEqual(load_reference(report["json"])["result"],result)

    def test_stack_too_high_and_then_corrected_is_an_actual_failure_and_resolution(self):
        pcb, panel, cfg = assembly_inputs()
        stack = cfg["assembly"]["stack"]
        for lid, change in ((7.5,"新增不通过"), (32,"已消除")):
            view = compared(pcb,panel,cfg,lambda:stack.update(lid_inner_z_mm=lid))
            row = next(r for r in view["rows"] if r["locate"]==("stack",0))
            self.assertEqual(row["change"],change)
            self.assertAlmostEqual(row["after"]["value"],lid-9.6)
            if lid<9.6:
                faults = issues(check_geometry(pcb,panel,cfg))
                self.assertTrue(any("板顶" in r["note"] for r in faults if r["locate"]==("stack",0)))

    def test_identity_changes_do_not_count_as_corrections(self):
        for kind in ("component", "layer", "wall", "ref", "obstacle"):
            pcb,panel,cfg = assembly_inputs()
            m = cfg["assembly"]
            port = m["ports"][0]
            m["component_profiles"]["C4"]["max_height_mm"] = 32
            if kind=="obstacle":
                from test_obstacles import geometry
                m.update(obstacles=geometry()[2]["obstacles"])
                m["component_profiles"]["C4"].update(xy_envelope=geometry()[2]["component_profiles"]["C4"]["xy_envelope"])
            def change():
                if kind in ("component","obstacle"):
                    pcb["components"][1]["id"] = "changed"
                    m["component_profiles"]["C4"]["max_height_mm"] = 2
                    if kind=="obstacle":
                        m["obstacles"][0]["z_range_mm"] = [25,29]
                elif kind=="layer":
                    port["opening_layer"] = m["walls"][0]["openings"][0]["layer"] = "NEW"
                elif kind=="wall":
                    port["wall_id"] = m["walls"][0]["id"] = "other"
                else:
                    port["component_ref"] = "C4"
            view = compared(pcb,panel,cfg,change)
            with self.subTest(kind=kind):
                self.assertGreaterEqual(view["counts"]["changed_scope"], 2 if kind=="obstacle" else 1)
                # Raising P1 also genuinely clears the unchanged PCB. Only C4 was replaced.
                resolved = [r["label"] for r in view["rows"] if r["change"]=="已消除"]
                self.assertEqual(resolved, ["P1 × PCB · 净距"] if kind=="obstacle" else [])
                self.assertEqual(view["counts"]["resolved"], len(resolved))
