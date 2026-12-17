"""An enclosure clip is a world datum even when the host has symmetric bolt holes."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from board_shell.core import ValidationError
from board_shell.layout import manual_scene
from board_shell.layout_project import make_plan, assess
from board_shell.design_project import save_project, open_project
from board_shell.layout_export import write_bundle
from board_shell.layout_solve import solve_plan

CLIP = dict(xyz=[96, 50, 3.5], local=[36, 0, 3.5], face="bottom", turn=0)


def cable_example():
    scene = manual_scene([120, 100, 32])
    lens = dict(id="CAM", name="测试安装片", kind="camera", size=[44,26,7],
                source="走线试验 · 圆线保守包络。离线复核",
                holes=[[-18,-9,2.8],[18,-9,2.8],[-18,9,2.8],[18,9,2.8]],
                cuts=[[3,0,12]], service=[[21,-1,2.5,37,1,4.5]])
    pose = dict(id="LENS", part="CAM", uv=[60,50], face="bottom", turn=0, locked=True)
    return scene, lens, pose


class FixedClip(unittest.TestCase):
    def test_earlier_wire_exports_cannot_turn_the_clip_with_the_camera(self):
        scene,lens,pose=cable_example()
        prior=make_plan(scene,{"CAM":lens},[pose])
        self.assertTrue(assess(scene,prior)["passed"])
        for update in (dict(turn=180),dict(uv=[59,50]),dict(face="top"),dict(locked=False),dict(rotate=True)):
            wrong=deepcopy(prior)
            wrong["placements"][0].update(update)
            with self.subTest(update=update),self.assertRaisesRegex(ValidationError,"线夹"):
                assess(scene,wrong)
        with tempfile.TemporaryDirectory() as root:
            target=Path(root)/"invalid"
            with self.assertRaisesRegex(ValidationError,"线夹"):
                write_bundle(scene,wrong,target)
            self.assertFalse(target.exists())

    def test_local_and_shell_datums_are_checked_and_travel_with_the_saved_project(self):
        scene,lens,pose=cable_example()
        lens.update(source="来自实测安装片的手动演练",fixed_clip=deepcopy(CLIP))
        plan=make_plan(scene,{"CAM":lens},[pose])
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"demo.bscproj"
            save_project(path,scene,plan)
            with open_project(path) as doc:
                self.assertEqual(doc.plan["parts"]["parts"][0]["fixed_clip"],CLIP)
                self.assertEqual(doc.plan,plan)
                check=assess(doc.scene,doc.plan)
                self.assertTrue(check["passed"])
                found=solve_plan(doc.scene,doc.plan)
                self.assertFalse(found["options"])
                self.assertIn("已锁定",found["reason"])
                plug=dict(id="AUX",kind="other",source="试验",name="活动件",size=[12,6,3])
                two=make_plan(doc.scene,{"CAM":lens,"AUX":plug},[pose,
                              dict(id="PWR",part="AUX",uv=[20,20],face="top")])
                free=solve_plan(doc.scene,two)
                self.assertTrue(free["options"])
                self.assertTrue(all(k["placements"][0]==plan["placements"][0] for k in free["options"]))
        for change in [dict(local=[12,0,3.5]),dict(xyz=[96,51,3.5]),dict(turn=360),dict(face="front")]:
            with self.subTest(change=change),self.assertRaises(ValidationError):
                make_plan(scene,{"CAM":dict(lens,fixed_clip=dict(CLIP,**change))},[pose])
        with self.assertRaises(ValidationError):
            make_plan(scene,{"CAM":dict(lens,service=[])},[pose])

    def test_clip_trace_must_end_at_the_fixture_and_remain_in_every_service_box(self):
        scene,lens,pose=cable_example()
        good=[[82,50,3.5],CLIP["xyz"]]
        for trace in [[[82,50,3.5]],[[82,60,3.5],CLIP["xyz"]],[[82,50,3.5],[95,50,3.5]],"x"]:
            with self.assertRaises(ValidationError):
                make_plan(scene,{"CAM":dict(lens,fixed_clip=dict(CLIP,trace=trace))},[pose])
        plan=make_plan(scene,{"CAM":dict(lens,fixed_clip=dict(CLIP,trace=good))},[pose])
        self.assertEqual(plan["parts"]["parts"][0]["fixed_clip"]["trace"],good)

    def test_unbound_component_space_still_moves_with_the_component(self):
        scene,lens,pose=cable_example()
        lens["source"]="普通活动预留"
        plan=make_plan(scene,{"CAM":lens},[dict(pose,turn=180,locked=False)])
        self.assertEqual(assess(scene,plan)["members"][0]["service"][-1],[23,49,2.5,39,51,4.5])


class ClipControls(unittest.TestCase):
    from test_layout_ui import LayoutControls as _CamControls
    setUp = _CamControls.setUp
    wait = _CamControls.wait

    def test_dependent_fields_and_warnings_follow_selection_not_previous_clip(self):
        from board_shell.ui_layout import open_layout
        scene,lens,pose=cable_example()
        plug=dict(id="AUX",kind="other",source="试验",name="活动件",size=[12,6,3])
        plan=make_plan(scene,{"CAM":lens,"AUX":plug},[pose,
                       dict(id="PWR",part="AUX",uv=[20,20],face="top")])
        w=open_layout(self.app,sample="empty")
        self.wait(w)
        w.load(scene,plan,"试验")
        w.select_member("LENS")
        self.assertIn("线夹",w.details.get())
        self.assertIn("线夹",w.advice.get())
        self.assertNotIn("取消锁定",w.advice.get())
        keys=("u","v","face","turn","locked","rotate")
        self.assertTrue(all(w.inputs[k].instate(["disabled"]) for k in keys))
        self.assertTrue(w.edit_project_part.instate(["disabled"]))
        w.select_member("PWR")
        self.assertTrue(all(w.inputs[k].instate(["!disabled"]) for k in keys))
        self.assertTrue(w.edit_project_part.instate(["!disabled"]))
        self.assertNotIn("线夹",w.advice.get())
        w.select_member("LENS")
        prompts=[]
        w.confirm=lambda question:prompts.append(question) or False
        w.remove()
        self.assertTrue(any("线夹" in question for question in prompts))
        self.assertEqual(w.plan,plan)
        w.confirm=lambda question:True
        w.remove()
        self.assertNotIn("CAM",w.parts)
        w.undo()
        self.assertEqual(w.plan,plan)
