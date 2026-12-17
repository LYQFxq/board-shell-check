"""Single-component remedies must not silently move other components or change plate datums."""
from copy import deepcopy
from pathlib import Path
import unittest

from board_shell.core import ValidationError
from board_shell.layout_project import assess, baseline, open_plan, make_plan
from board_shell.layout_scene import manual_scene
from board_shell.module_library import read_catalog
from board_shell.design_moves import probe, explore


SAMPLES = Path(__file__).resolve().parents[1]/"samples/layout"


class MoveAdvice(unittest.TestCase):
    def setUp(self):
        self.lib = read_catalog(SAMPLES/"modules.json")
        self.scene = manual_scene([120, 76, 60])
        self.rows = [dict(id="A", part="CAM44", uv=[60, 30], face="front"),
                     dict(id="B", part="SW", uv=[102, 30], face="front", locked=True)]
        self.base = make_plan(self.scene, self.lib, self.rows)

    def test_only_selected_can_move_and_the_result_can_be_reproduced(self):
        self.rows[0]["uv"][0] = 72
        plan = make_plan(self.scene, self.lib, self.rows, baseline=baseline(self.base),
                         reuse={"hole": .3, "edge": 0}, step=1.)
        original = deepcopy(plan)
        self.assertFalse(assess(self.scene, plan)["passed"])
        study = explore(self.scene, plan, "A")
        self.assertEqual(study["axes"]["U"]["bands"], [[23., 68.]])
        self.assertFalse(study["axes"]["V"]["bands"])
        self.assertIn("B", str(study["axes"]["U"]["limits"]))
        pick = study["offers"][0]
        self.assertEqual(pick["uv"], [60., 30.])
        self.assertEqual(pick["reuse"], "ok")
        self.assertTrue(any(r["uv"]==[68.,30.] for r in study["offers"]))
        for option in study["offers"]:
            preview = probe(self.scene, plan, "A", option["uv"], option["turn"])
            self.assertTrue(preview["report"]["passed"])
            self.assertEqual(preview["plan"]["placements"][1], original["placements"][1])
            self.assertEqual(assess(self.scene, preview["plan"]), preview["report"])
        self.assertEqual(plan, original)
        with self.assertRaisesRegex(ValidationError, "锁定"):
            explore(self.scene, plan, "B")

    def test_reorientation_is_never_automatic_when_the_designer_disallows_it(self):
        self.rows[0].update(turn=180, region=[60,30,60,30])
        for permitted in (False, True):
            self.rows[0]["rotate"] = permitted
            plan = make_plan(self.scene, self.lib, self.rows, baseline=baseline(self.base),
                             reuse={"hole": .30, "edge": 0})
            options = explore(self.scene, plan, "A")["offers"]
            self.assertEqual(bool(options), permitted)
            if permitted:
                self.assertEqual(options[0]["turn"], 0)
                self.assertEqual(options[0]["reuse"], "ok")

    def test_dual_board_fan_remedy_updates_clearance_and_obstruction_proof(self):
        scene, plan = open_plan(SAMPLES/"lid.json", self.lib, SAMPLES/"dual")
        before = assess(scene, plan)
        result = explore(scene, plan, "FAN1")
        self.assertTrue(result["offers"])
        for option in result["offers"]:
            changed = probe(scene, plan, "FAN1", option["uv"], option["turn"])
            self.assertEqual(option["coverage"], changed["report"]["cooling"]["projection_pct"])
            self.assertNotEqual(before["cooling"]["vent"], changed["report"]["cooling"]["vent"])
            self.assertTrue(changed["report"]["passed"])
        self.assertGreater(len(before["issues"]), 0)
        self.assertRaisesRegex(ValidationError, "取消", explore, scene, plan, "FAN1", lambda: True)

    def test_fan_candidates_compare_obstructions_and_explicitly_keep_thermal_risk(self):
        scene, plan = open_plan(SAMPLES/"thermal.json", self.lib, SAMPLES/"dual")
        result = explore(scene, plan, "FAN1")
        self.assertIn("vent_sampled", result)
        self.assertTrue(result["offers"])
        self.assertLessEqual(len(result["offers"]), 6)
        candidate = min(result["offers"], key=lambda r: max(r["coverage"].values()))
        self.assertLess(max(candidate["coverage"].values()), .5)
        self.assertEqual(candidate["thermal"], "short")
        self.assertEqual(candidate["obstructions"], len(probe(
            scene, plan,"FAN1",candidate["uv"],candidate["turn"])["report"]["cooling"]["obstructions"]))
        self.assertGreaterEqual(result["vent_tested"], len(result["offers"]))
        self.assertLessEqual(result["vent_tested"], 128)
        self.assertTrue(all(o["thermal"]=="short" for o in result["offers"]))

    def test_vent_search_ranks_lower_shadow_before_travel_along_a_free_wall(self):
        scene = manual_scene([180,100,60])
        parts = [dict(id="F1", part="F40", face="top", uv=[90.,50.]),
                 dict(id="S", part="DSP", face="bottom", uv=[90.,50.],locked=True)]
        plan = make_plan(scene, self.lib, parts, cooling=dict(fan="F1",watts=20,rise=10,depth=42))
        result = explore(scene, plan, "F1")
        self.assertTrue(result["vent_sampled"])
        self.assertEqual(result["vent_tested"],128)
        self.assertGreater(max(result["offers"][0]["coverage"].values()),90)
        offer = next(o for o in result["offers"] if o["goal"]=="少遮挡")
        self.assertEqual(offer["coverage"], {"单机": 0.})
        self.assertGreater(offer["travel"],35.)

    def test_fixed_panel_filters_global_and_selected_options_even_off_grid(self):
        from board_shell.layout_solve import solve_plan
        self.rows[0].update(uv=[66.7,29.8],turn=180,rotate=True)
        p=make_plan(self.scene,self.lib,self.rows,step=3.5,baseline=baseline(self.base),
                    reuse=dict(hole=.3,edge=0,required=True))
        only=explore(self.scene,p,"A")
        self.assertTrue(only["offers"])
        self.assertTrue(all(item["reuse"]=="ok" for item in only["offers"]))
        self.assertFalse(only["axes"]["U"]["bands"])
        self.assertFalse(only["axes"]["V"]["bands"])
        self.assertEqual(only["offers"][0]["uv"],[60.,30.])
        self.assertEqual(only["offers"][0]["turn"],0)
        result=solve_plan(self.scene,p)
        self.assertTrue(result["options"],result["reason"])
        self.assertTrue(all(assess(self.scene,dict(p,placements=r["placements"]))["reuse"]["status"]=="ok"
                            for r in result["options"]))
        self.assertEqual(p["placements"][0]["uv"],[66.7,29.8])
        p["placements"][0]["rotate"]=False
        self.assertFalse(explore(self.scene,p,"A")["offers"])
        result=solve_plan(self.scene,p)
        self.assertFalse(result["options"])
        self.assertIn("旧壳",result["reason"])

    def test_locked_or_orphaned_features_and_thermal_choices_do_not_escape_enforcement(self):
        from board_shell.layout_solve import solve_plan
        for rows in (self.rows[:1],[self.rows[0],dict(self.rows[1],uv=[98,30])]):
            p=make_plan(self.scene,self.lib,rows,baseline=baseline(self.base),reuse=dict(hole=.3,edge=0,required=True))
            result=solve_plan(self.scene,p)
            self.assertFalse(result["options"])
            self.assertIn("旧壳",result["reason"])
        scene,raw=open_plan(SAMPLES/"thermal.json",self.lib,SAMPLES/"dual")
        chosen=solve_plan(scene,raw)["options"][0]
        fitted=dict(raw,placements=chosen["placements"])
        constrained=dict(raw,baseline=baseline(fitted),reuse=dict(hole=.3,edge=0,required=True))
        solution=solve_plan(scene,constrained)
        self.assertTrue(solution["options"],solution["reason"])
        for option in solution["options"]:
            report=assess(scene,dict(constrained,placements=option["placements"]))
            self.assertEqual(report["reuse"]["status"],"ok")
            self.assertTrue(report["passed"])
