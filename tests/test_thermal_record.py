"""Offline measurements belong to one specific physical plan only."""
from pathlib import Path
import json
import re
import tempfile
import unittest

from board_shell.retro_board import sample
from board_shell.retro_export import publish, replay
from board_shell.retrofit import study


COVER=Path(__file__).resolve().parents[1]/"samples"/"curved"/"dome.stl"


class ThermalReport(unittest.TestCase):
    def published(self, key="cool", **kwargs):
        work=tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        dest=Path(work.name)/"measure"
        if key=="cool":
            opts=dict(drop=3.,hot="U2",sink_size=(18.,12.,14.),power=8.,rise=12.,flow=2.4,allow=False)
        else:
            opts=dict(hot="T1",pad=(2,10,30,.1)) if key=="contact" else {}
        result=study(COVER,sample(key),**{**opts,**kwargs})
        return publish(result,COVER,dest)

    def test_thermal_report_binds_empty_readings_to_exact_case_and_replays(self):
        path=self.published()
        text=path.read_text(encoding="utf8")
        self.assertIn('id="fit-log"',text)
        self.assertIn("最小净距",text)
        self.assertIn("出风温度",text)
        self.assertIn("待填",text)
        self.assertIn("保存记录",text)
        self.assertIn("读入记录",text)
        self.assertEqual(text.count('data-reading='),9)
        self.assertNotIn(' value="2.4"',text)
        self.assertNotRegex(text,r'(?i)\b(?:localStorage|XMLHttpRequest|sendBeacon|fetch)\s*[(.]')
        self.assertEqual(replay(COVER,path.parent).report["physical"],"pending")
        data=json.loads((path.parent/"retrofit.json").read_bytes())
        self.assertEqual(data["physical"],"pending")


    def test_contact_readings_use_pad_normal_thickness_and_surface_not_air_rise(self):
        src=self.published("contact").read_text(encoding="utf8")
        self.assertIn("压合厚度",src)
        self.assertIn("法向",src)
        self.assertIn("表面温度上限",src)
        self.assertNotIn("出风温度",src)
        self.assertNotIn("温升使用单路空气能量平衡估算",src)
        self.assertRegex(src,r'"kind":"contact"')

    def test_blocked_collision_does_not_offer_a_reading_sheet(self):
        for path in (self.published(sink_size=[18,12,22]),self.published("contact",pad=[2,10,30,.26]),
                     self.published("bump",frame=True,drop=3.)):
            self.assertNotIn("fit-log",path.read_text(encoding="utf-8"))

    def test_plan_fingerprint_is_stable_but_separates_changed_air_inputs(self):
        def key(**opts):
            text=self.published(**opts).read_text(encoding="utf8")
            value=re.search(r'<script type="application/json" id="log-context">(.*?)</script>',text)
            self.assertIsNotNone(value)
            data=json.loads(value[1])
            self.assertEqual(data["rise"],12)
            self.assertEqual(data["columns"],["clearance_mm","inlet_C","outlet_C"])
            return data["plan"]
        id1=key()
        self.assertRegex(id1,"^[0-9a-f]{64}$")
        self.assertEqual(id1,key())
        self.assertNotEqual(id1,key(flow=1.))
