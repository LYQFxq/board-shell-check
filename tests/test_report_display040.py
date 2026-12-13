"""Review the same findings as F8, with navigable anchors and no active report content."""
from html.parser import HTMLParser
import json
from pathlib import Path
import tempfile
import unittest

from test_obstacles import geometry, ROOT
from board_shell.core import check_geometry, read_dxf
from board_shell.report import export_report
from board_shell.review import issues


class Document(HTMLParser):
    def __init__(self, raw):
        super().__init__()
        self.ids, self.links, self.summary, self.pending = [], [], [], []
        self.blocked = []
        self.raw = raw
        self.feed(raw)

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if "id" in attr:
            self.ids.append(attr["id"])
        if "href" in attr:
            self.links.append(attr["href"])
        if tag in ("script", "iframe", "object", "img") or any(k.startswith("on") for k in attr):
            self.blocked.append(tag)
        if "data-finding" in attr:
            self.summary.append(attr["data-finding"])

    @property
    def header(self):
        return self.raw.split("</header>")[0]


class ReportDisplay(unittest.TestCase):
    def setUp(self):
        pcb, config, model = geometry()
        panel = read_dxf(ROOT/"samples/control-enclosure/mounting-normal.dxf")
        pcb["holes"] = [{"id":h["layer"], "name":h["layer"], "x":h["x"]-20, "y":h["y"]-20,
                         "diameter":h["diameter"]} for h in panel["holes"]]
        config.update(area_id=panel["areas"][0]["id"], tolerance_mm=.3,
                      pairs={h["layer"]:h["id"] for h in panel["holes"]}, assembly=model)
        self.pcb, self.config, self.model, self.panel = pcb, config, model, panel

    def render(self):
        check = check_geometry(self.pcb, self.panel, self.config)
        with tempfile.TemporaryDirectory() as folder:
            paths = export_report(folder, self.pcb, self.panel, self.config, check)
            doc = Document(Path(paths["html"]).read_text("utf-8"))
            raw = json.loads(Path(paths["json"]).read_text("utf-8"))
        self.assertEqual(raw["result"], check)
        self.assertFalse(doc.blocked)
        self.assertEqual(len(doc.ids), len(set(doc.ids)))
        self.assertIn("#holes",doc.links)
        self.assertTrue(all(k.startswith("#") and k[1:] in doc.ids for k in doc.links))
        self.assertEqual(doc.summary, [f'{r["locate"][0]}-{r["locate"][1]}' for r in issues(check)])
        return doc

    def test_known_local_collision_cannot_disappear_behind_incomplete_overall_result(self):
        del self.model["component_profiles"]["J1"]["xy_envelope"]
        doc=self.render()
        for word in ("已知问题 2", "待补充 1", "P1 × C4", "Z 重叠 2.400 mm", "P1 × PCB","J1"):
            self.assertIn(word,doc.header)
        self.assertLess(doc.header.index("P1 × C4"),doc.header.index("P1 × J1"))
        self.assertIn("#local-obstacles",doc.links)

    def test_tight_gap_includes_limit_and_shortfall_not_a_collision(self):
        self.model["obstacles"][0]["z_range_mm"]=[28.3,32]
        doc=self.render()
        self.assertIn("净距 0.500 mm",doc.header)
        self.assertIn("要求 1.000 mm",doc.header)
        self.assertIn("还差 0.500 mm",doc.header)
        self.assertNotIn("Z 重叠",doc.header)

    def test_clear_variant_names_the_closest_local_pair(self):
        self.model["obstacles"][0]["z_range_mm"]=[29,32]
        doc=self.render()
        self.assertIn("P1 × C4",doc.header)
        self.assertIn("净距 1.200 mm",doc.header)
        self.assertIn("本次检查范围",doc.header)
        self.assertFalse(doc.summary)

    def test_mixed_height_port_and_hole_are_in_ui_navigation_order(self):
        self.model["stack"]["lid_inner_z_mm"]=22
        self.pcb["components"][0]["rotation"]=90
        next(r for r in self.pcb["holes"] if r["name"]=="H3")["x"]+=2
        doc=self.render()
        self.assertTrue(doc.summary[0].startswith("hole-"))
        self.assertIn("ΔX +2.0000",doc.header)
        self.assertIn("C4",doc.header)
        self.assertIn("5.800 mm",doc.header)
        self.assertIn("J1",doc.header)
        self.assertIn("#heights",doc.links)
        self.assertIn("#ports",doc.links)

    def test_scope_matches_ui_even_when_an_unchecked_port_or_local_area_is_present(self):
        from board_shell.review import scope_summary
        from board_shell.ui_acceptance import verify_scope_text
        for key in ("obstacles","assembly"):
            if key=="obstacles":
                del self.model[key]
            else:
                del self.config[key]
            result=check_geometry(self.pcb,self.panel,self.config)
            verify_scope_text(scope_summary(result),result)
            self.assertIn(scope_summary(result),self.render().header)

    def test_2d_scope_cannot_be_read_as_a_full_assembly_pass(self):
        self.config.pop("assembly")
        doc=self.render()
        self.assertIn("仅二维",doc.header)
        self.assertIn("未检查高度、接口与局部障碍",doc.header)
        self.assertNotIn("#ports",doc.links)
        self.assertNotIn("#local-obstacles",doc.links)

    def test_report_cannot_open_a_link_or_show_active_markup_from_names(self):
        self.config.pop("assembly")
        self.pcb["holes"][0].update(name='<script>bad</script>"', x=71)
        doc=self.render()
        self.assertIn("&lt;script&gt;bad&lt;/script&gt;",doc.header)

    def test_narrow_screen_and_print_keep_every_column_and_numerical_parameter(self):
        doc=self.render()
        self.assertIn('name="viewport"',doc.raw)
        self.assertEqual(doc.raw.count('class="scroll-table"'),doc.raw.count("<table>"))
        self.assertIn('tabindex="0"',doc.raw)
        self.assertIn('@media print',doc.raw)
        self.assertIn('overflow-x:auto',doc.raw)
        self.assertIn("#settings",doc.links)
        self.assertIn("#source-files",doc.links)

    def test_stack_missing_does_not_imply_local_clearance_has_been_tested(self):
        del self.model["stack"]["lid_inner_z_mm"]
        doc=self.render()
        self.assertIn("待补充",doc.header)
        self.assertIn("堆叠",doc.header)
        self.assertNotIn("#local-obstacles",doc.links)

    def test_outline_counterexample_uses_coordinates_without_inventing_depth(self):
        self.pcb["outline"]=[[0,0],[85,0],[85,60],[0,60],[0,0]]
        doc=self.render()
        self.assertIn("板框 B1",doc.header)
        self.assertIn("mm",doc.header)
        self.assertIn("#outline",doc.links)
        self.assertNotIn("穿入深度",doc.header)
        self.assertIn('data-mark="B1"',doc.raw)

    def test_height_ranges_come_from_measured_objects_and_incomplete_rows_have_no_bar(self):
        doc=self.render()
        self.assertIn('data-local-pair="P1 × PCB"',doc.raw)
        self.assertIn('data-layer="target" data-z="8.000000,9.600000"',doc.raw)
        self.assertIn('data-layer="obstacle" data-z="0.000000,12.000000"',doc.raw)
        self.assertIn('data-z-overlap="1.600000"',doc.raw)
        del self.model["component_profiles"]["J1"]["xy_envelope"]
        self.assertNotIn('data-local-pair="P1 × J1"',self.render().raw)

    def test_gap_does_not_color_an_empty_space_as_overlap(self):
        self.model["obstacles"][0]["z_range_mm"]=[28.3,32]
        text=self.render().raw
        self.assertIn('data-local-pair="P1 × C4"',text)
        self.assertIn('data-layer="target" data-z="9.600000,27.800000"',text)
        self.assertNotIn('data-z-overlap="',text)

    def test_notch_highlights_only_the_measured_part_of_an_edge(self):
        from board_shell.report_view import outline_overlay
        raw=outline_overlay({"outline_violations":[{"kind":"outside_edge","segment_index":2,
                    "segment":[[100,80],[100,20]],"outside_t":[.35,.65],"sample_point":[100,50]}]})
        self.assertIn('data-mark="B1"',raw)
        self.assertIn('M 100.00000 -59.00000 L 100.00000 -41.00000',raw)
        self.assertNotIn('-80.00000',raw)
        self.assertNotIn('-20.00000',raw)


if __name__=="__main__":
    unittest.main()
