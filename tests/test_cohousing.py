"""Design-contract tests use saved reads. Fresh EDA reads are a separate regression."""
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from board_shell.assembly import load_assembly_file
from board_shell.shared import solve_windows

REG = {"origin_x": 20, "origin_y": 20, "rotation_deg": 0}
ASSEMBLY = ROOT / "samples/control-enclosure/assembly-rib-clear.json"


def boards():
    return [json.loads((ROOT / "evidence/v0.2-native-regression" / folder /
                        "检查结果.json").read_text("utf-8-sig"))["pcb"] for folder in (
                            "01-normal", "08-native-j1-offset", "07-native-j1-rotation")]


class ConstraintTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b, self.rot = boards()
        self.model = load_assembly_file(ASSEMBLY)

    def test_interface_limits_and_common_window_come_from_the_same_pair(self):
        before = copy.deepcopy([self.a, self.b, self.model])
        result = solve_windows(self.a, self.b, REG, self.model, reserve=.2)
        self.assertEqual(result["solutions"]["free"]["window"], [34.26, 7.6, 48.82, 25.4])
        self.assertEqual(result["boards"]["B"]["anchor_x_range"], [18.74, 21.34])
        self.assertAlmostEqual(result["boards"]["B"]["return_dx"], -1.70, places=5)
        self.assertEqual(before, [self.a, self.b, self.model])


    def test_locks_preserve_geometry_and_distinguish_near_limit(self):
        result = solve_windows(self.a, self.b, REG, self.model, reserve=.2)
        plans = result["solutions"]
        for lock, expected in (("free", 14.56), ("left", 15.86), ("center", 17.56)):
            self.assertTrue(plans[lock]["feasible"])
            self.assertEqual(plans[lock]["width_mm"], expected)
        self.assertEqual(plans["center"]["window"], [31.26, 7.6, 48.82, 25.4])
        self.assertEqual(plans["left"]["window"][0], 32.96)
        self.assertFalse(plans["translate"]["feasible"])
        self.assertFalse(plans["fixed"]["feasible"])
        limit = solve_windows(self.a, self.b, REG, self.model, max_width=17.55)
        self.assertFalse(limit["solutions"]["center"]["feasible"])
        self.assertTrue(limit["solutions"]["left"]["feasible"])
        move = solve_windows(self.a, self.b, REG, self.model, reserve=0)["solutions"]["translate"]
        self.assertTrue(move["feasible"])
        self.assertEqual(move["window"], [34.46, 7.6, 48.62, 25.4])

    def test_rotated_and_recessed_port_cannot_be_fixed_by_any_horizontal_opening(self):
        result = solve_windows(self.a, self.rot, REG, self.model)
        self.assertFalse(any(p["feasible"] for p in result["solutions"].values()))
        self.assertIsNone(result["boards"]["B"]["anchor_x_range"])
        self.assertEqual(set(result["boards"]["B"]["blockers"]), {"orientation", "recess"})
        self.assertAlmostEqual(result["boards"]["B"]["port"]["recess_mm"], 14, places=4)


    def test_eco_follows_pins_not_component_array_order(self):
        from board_shell.shared import design_changes
        self.b["components"].reverse()
        self.b["holes"].reverse()
        eco = design_changes(self.a, self.b, "J1")
        self.assertTrue(eco["supported"])
        self.assertEqual([c["ref"] for c in eco["changed"]], ["J1"])
        self.assertAlmostEqual(eco["changed"][0]["dx_mm"], 2.99999908, places=7)
        self.assertEqual(eco["changed"][0]["moved_pins"], ["1", "2"])
        self.assertEqual(eco["unchanged_parts"], 12)
        self.assertEqual(eco["mounts_kept"], 4)
        self.assertTrue(eco["pins_preserved"])
        self.assertTrue(eco["outline_kept"])
        self.assertEqual(design_changes(self.a, self.rot, "J1")["changed"][0]["angle_deg"], 90)

    def test_changed_hole_identity_footprint_or_net_does_not_inherit_approval(self):
        from board_shell.shared import design_changes
        def part(b):
            return next(c for c in b["components"] if c["ref"]=="J1")
        for fn in [lambda b:part(b).update(footprint_id="NEW"),
                   lambda b:part(b)["pins"][0].update(net="REWORK"),
                   lambda b:b["holes"][0].update(x=7.0),
                   lambda b:b["components"][0].update(x=77),
                   lambda b:b["outline"][1].__setitem__(0,1),
                   lambda b:part(b).update(id="other"),
                   lambda b:b["components"].pop(0)]:
            bad=copy.deepcopy(self.b)
            fn(bad)
            diff=design_changes(self.a,bad,"J1")
            self.assertFalse(diff["supported"])
            self.assertTrue(diff["issues"])


    def test_two_copies_or_pins_moving_without_the_footprint_do_not_count_as_revisions(self):
        import copy
        from board_shell.shared import design_changes
        self.assertFalse(design_changes(self.a,self.a,"J1")["supported"])
        for collection in ("pins","holes"):
            altered=copy.deepcopy(self.b)
            if collection=="pins":
                point=next(x for x in altered["components"] if x["ref"]=="J1")["pins"][0]
            else:
                point=next(x for x in altered["holes"] if x.get("component_ref")=="J1")
            point["x"]+=.12
            change=design_changes(self.a,altered,"J1")
            self.assertFalse(change["supported"])
            self.assertIn("随动"," ".join(change["issues"]))
        stuck=copy.deepcopy(self.b)
        stuck["holes"]=copy.deepcopy(self.a["holes"])
        self.assertFalse(design_changes(self.a,stuck,"J1")["supported"])
        self.assertTrue(design_changes(self.a,self.rot,"J1")["supported"])


    def test_center_fixed_can_contract_and_unsafe_heights_offer_no_xy_only_fix(self):
        b=copy.deepcopy(self.a)
        j1=next(c for c in b["components"] if c["ref"]=="J1")
        j1["x"]+=.05
        candidate=solve_windows(self.a,b,REG,self.model,max_width=13)["solutions"]["center"]
        self.assertTrue(candidate["feasible"])
        self.assertEqual(candidate["center_shift_mm"],0)
        self.assertEqual(candidate["width_mm"],11.68)
        self.model["stack"]["standoff_mm"]=9.5
        result=solve_windows(self.a,self.b,REG,self.model)
        for board in result["boards"].values():
            self.assertIn("height",board["blockers"])
            for key in ("return_dx","return_dy","anchor_x_range","anchor_y_range"):
                self.assertIsNone(board[key])

    def test_display_cannot_turn_a_micro_interference_into_zero(self):
        from board_shell.shared_view import number
        self.assertNotIn(number(-.000001,5),("-0","0"))
        self.assertEqual(number(.0,3),"0")
