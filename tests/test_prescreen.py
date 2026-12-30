"""Decision examples at the user-facing mechanical precheck boundary."""
import unittest

from board_shell.core import ValidationError


def dimensions(**changes):
    return dict(dict(inner="25.3", thickness="1.6", stack="17.8", leg="2.6",
                     head="1.6", margin="0.5", error="0.2", stock="4 5 6"), **changes)


class Caliper(unittest.TestCase):
    def test_screens_both_sides_of_existing_stock(self):
        from board_shell.prescreen import size_options
        value = size_options(dimensions())
        self.assertEqual((value.low, value.high), (4.9, 5.2))
        self.assertEqual(value.chosen.height, 5)
        self.assertEqual((value.chosen.top, value.chosen.bottom), (.7, .6))
        self.assertEqual(value.chosen.capacity, 18)
        self.assertEqual([r.reason for r in value.rows], ["下方不足", "可试装", "上方不足"])

    def test_reverse_and_measure_again(self):
        from board_shell.prescreen import size_options
        value = size_options(dimensions(stack=""))
        self.assertIsNone(value.high)
        self.assertIsNone(value.chosen.top)
        self.assertEqual(value.chosen.reason, "待核总高")
        self.assertEqual((value.chosen.height, value.chosen.capacity), (5, 18))
        self.assertIsNone(size_options(dimensions(stack="", stock="1 2 4")).chosen)
        over = size_options(dimensions(stack="18.2"))
        self.assertGreater(over.low, over.high)
        self.assertIsNone(over.chosen)
        stock = size_options(dimensions(head="1.2", stack="18.2"))
        self.assertEqual((stock.low, stock.high, stock.chosen), (4.5, 4.8, None))
        self.assertEqual(size_options(dimensions(stack="18.2", head="1.2", stock="4 4.6 5")).chosen.height, 4.6)

    def test_limits_are_inclusive_to_a_micron_and_incomplete_dimensions_do_not_recommend(self):
        from board_shell.prescreen import size_options
        self.assertEqual(size_options(dimensions(stock="5.200，4.9、4.9")).chosen.height, 4.9)
        self.assertIsNone(size_options(dimensions(stock="4.899 5.201")).chosen)
        self.assertIsNone(size_options(dimensions(stack="18.101", stock="4.9")).chosen)
        for bad in (dict(head=""), dict(leg="nan"), dict(error="-1"), dict(thickness=0),
                    dict(inner=None), dict(margin="0.0009"), dict(stack="-1"),
                    dict(stock="1，2，"), dict(stock="0"), dict(stock="5x4"),
                    dict(stock="5 " * 21), dict(stack="1e50"), dict(leg=True)):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                size_options(dimensions(**bad))


class RearSpace(unittest.TestCase):
    def test_screw_uses_mask_edge_not_drill_center_and_skips_virtual_zero_clearance(self):
        from board_shell.rear_map import Plate, Opening, probe
        board = Plate("示例", ((0,0), (0,56), (66,56), (66,0)),
                      ((5,5,2.7), (61,5,2.7)),
                      (Opening("JP2.2",49.27,36,.9508),
                       Opening("J2.1",52.19,35,.0508,.85,.85)))
        q = probe(board,49,32,5.7,.25,.20)
        self.assertEqual(q.nearest,"JP2.2")
        self.assertAlmostEqual(q.gap, -.0417, places=4)
        self.assertEqual(q.limit,5.21)
        self.assertFalse(q.clear)
        self.assertEqual(q.touching,1)
        moved = probe(board,49,31.75,5.7,.25,.2)
        self.assertEqual(moved.nearest,"J2.1")
        self.assertEqual(round(moved.gap,3),.201)
        self.assertTrue(moved.clear)
        self.assertFalse(probe(board,5,5,4,0,.2).clear)
        self.assertFalse(probe(board,0,28,4,0,.2).clear)

    def test_shift_is_checked_against_all_features_on_the_same_board(self):
        from board_shell.rear_map import Plate, Opening, shifts, probe
        p = Plate("样件", ((0,0),(66,0),(66,56),(0,56)), (),
                  (Opening("JP2.2",49.27,36,.9508),Opening("J2.1",52.19,35,.0508,.85,.85)))
        alternatives = shifts(p,49,34,5.7,.25,.2)
        self.assertEqual(alternatives["下"],2.25)
        occupied = [(49,31.75,5.7)]
        self.assertFalse(probe(p,49,31.75,5.7,.25,.2,others=occupied).clear)
        self.assertNotIn("下",shifts(p,49,34,5.7,.25,.2,others=occupied))
        self.assertEqual(shifts(p,20,20,5.7,.25,.2), {})

    def test_native_holes_are_not_silently_promoted_or_reported_as_mask(self):
        from board_shell.rear_map import from_native
        ids=dict(x=14, y=10, diameter=1.2, origin="footprint", source_kind="pad",
                 metallized=True, component_ref="C4", pad_number="1",local_id="p",net="VCC",name="C4.1")
        native={"outline":[[0,0],[30,0],[30,25],[0,25]], "default_selected_hole_ids":["A"],
                "components":[{"ref":"C4","pins":[{"local_id":"p","rear_bound":[1.9,0,0]}]}],
                "holes":[dict(ids,id="A",name="H1",origin="standalone",component_ref=None,net="",metallized=False,x=3),
                         dict(ids,id="c"),dict(ids,id="f",source_kind="fill",metallized=False,name="J2.定位",x=17)]}
        b=from_native(native)
        self.assertEqual(b.holes,((3,10,1.2),))
        self.assertEqual([m.ref for m in b.marks],["C4.1","J2.定位"])
        self.assertFalse(b.complete)
        self.assertEqual(b.marks[0].r,1.9)
        self.assertTrue(any("开窗" in s for s in b.notes))

    def test_cli_accepts_rear_envelope_switch_without_changing_old_calls(self):
        from board_shell.eda import read_project
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as folder:
            with self.assertRaises((ValidationError,FileNotFoundError)):
                read_project("bad",Path(folder)/"未选择"/"missing.eprj3", work_dir=Path(folder)/"out",
                             read_single=True,rear_envelopes=True)

class Purchase(unittest.TestCase):
    def test_bare_sink_stock_includes_chip_pad_and_fixed_base(self):
        from board_shell.prescreen import pair_options
        p=pair_options(dimensions(stack="",base="3.5",sinks="14.6 14.5 14.0 12 14.5"))
        self.assertEqual(p.limit,14.5)
        self.assertEqual(p.by_height,{4:(),5:(14.5,14,12),6:(12,)})
        self.assertEqual((p.max_head,p.min_inner),(1.7,None))
        p=pair_options(dimensions(base="3.5",sinks="15 14"))
        self.assertEqual((p.max_head,p.min_inner),(1.7,25.1))
        self.assertEqual(p.by_height[5],(14,))
        self.assertEqual(pair_options(dimensions()).limit,None)
        for bad in (dict(sinks=14),dict(base="1.2",sinks="0 15"),
                    dict(stack="2",base="2.1"),dict(base="-1"),dict(sinks="1.5x2",base=1)):
            with self.assertRaises(ValidationError):
                pair_options(dimensions(**bad))

    def test_preserve_specific_height_as_the_hardware_on_hand(self):
        from board_shell.prescreen import pair_options
        p=pair_options(dimensions(stack="15.8",base="3"),installed="6")
        self.assertEqual((p.chosen.height,p.limit,p.max_head),(6,14,2.7))
        with self.assertRaises(ValidationError):
            pair_options(dimensions(),installed="7")
        with self.assertRaises(ValidationError):
            pair_options(dimensions(),installed="4")

    def test_geometry_bounds_are_not_stock_or_a_thermal_result(self):
        from board_shell.prescreen import pair_options
        p=pair_options(dimensions(stack="18.2",base="3.5",sinks="14.5 14.6"))
        self.assertIsNone(p.chosen)
        self.assertEqual((p.max_head,p.min_inner,p.limit),(1.5,25.4,14.5))
        self.assertEqual(p.by_height[5],(14.5,))


class Fixture(unittest.TestCase):
    def test_demo_pin_move_and_mixed_rear_positions(self):
        from board_shell.rear_map import example, Fixture, evaluate, move_choices
        b=example("B")
        spots=(Fixture("S1",17,34,5.7), Fixture("S2",49,34,5.7))
        a=evaluate(example("A"),spots,.25,.2)
        self.assertTrue(all(q.clear for q in a))
        p=evaluate(b,spots,.25,.2)
        self.assertTrue(p[0].clear)
        self.assertFalse(p[1].clear)
        self.assertEqual(move_choices(b,spots,1,.25,.2)["下"],2.25)
        pair=(*spots,Fixture("S3",49,31.75,5.7))
        self.assertNotIn("下",move_choices(b,pair,1,.25,.2))
        self.assertIn("S3",evaluate(b,pair,.25,.2)[1].nearest)
        self.assertFalse(evaluate(b,(Fixture("S2",10,12,4,True),),.25,.2)[0].usable)

    def test_model_bottom_is_an_envelope_not_gerber(self):
        from board_shell.rear_map import from_board
        from board_shell.retro_board import sample
        p=from_board(sample("bump"))
        self.assertFalse(p.complete)
        self.assertTrue(any(i.kind=="板背器件" for i in p.marks))
        self.assertEqual(len(p.holes),4)


class Indexed(unittest.TestCase):
    def test_dense_acceleration_preserves_exact_min_and_unresolved_holes(self):
        from board_shell.rear_map import Plate,Opening,probe
        from dataclasses import replace
        import random
        rng=random.Random(510)
        pts=tuple(Opening(str(i),rng.uniform(-2,100),rng.uniform(-3,73),
                          rng.random()*2,rng.random()*4,rng.random()*.7,
                          "开窗" if i%11 else "待核孔") for i in range(1800))
        p=Plate("密集板",((0,0),(100,0),(100,74),(0,74)),(),pts)
        self.assertTrue(p.index)
        for i in range(40):
            x,y,d=rng.uniform(-20,110),rng.uniform(-10,80),rng.uniform(.2,10)
            a=probe(p,x,y,d,.17,.3)
            b=replace(p)
            b.__dict__["index"]=None
            self.assertEqual(a,probe(b,x,y,d,.17,.3))
    def test_missing_or_invalid_coordinates_do_not_bypass_limits(self):
        from board_shell.prescreen import um
        for bad in ("50000.001","-50000.001"):
            with self.assertRaises(ValidationError):
                um(bad,"X",signed=True)


    def test_dense_layer_uses_correct_position_kind_and_window(self):
        from board_shell.rear_map import Plate,Opening
        from board_shell.precheck_layer import tile
        p=Plate("像素核验",((0,0),(100,0),(100,74),(0,74)),(),(
            Opening("M",10,15,.5),Opening("U",12,17,.3,.9,.4),
            Opening("?",11,20,.2,kind="待核孔"),Opening("H",12,13,1.,kind="孔口")))
        pixels=tile(p,10,(75,-225,100,150))
        self.assertEqual(len(pixels),150*101)
        for x,y,color in ((10,15,1),(12,17,1),(11,20,2),(12,13,0),(10,16,0),(13,17,1),(13,18,0)):
            self.assertEqual(pixels[(225-y*10)*101+1+(x*10-75)],color)


class Stacks(unittest.TestCase):
    def test_at_most_one_optional_washer_after_an_installed_base(self):
        from board_shell.prescreen import pair_options,size_label
        p=pair_options(dimensions(stack="18.2",head="1.2",washers="0.3 0.6"))
        self.assertEqual(p.chosen.height,4.6)
        self.assertEqual(size_label(p.chosen),"4.6 = 4 + 0.6")
        self.assertEqual([v.height for v in p.options.rows],[4,4.3,4.6,5,5.3,5.6,6,6.3,6.6])
        self.assertFalse(pair_options(dimensions(stack="18.2",head="1.2",washers=".3")).chosen)

    def test_prefer_a_single_part_and_limit_inventory(self):
        from board_shell.prescreen import pair_options,size_label
        p=pair_options(dimensions(washers="1 2 1"))
        self.assertEqual(size_label(p.chosen),"5")
        self.assertEqual(size_label(p.options.rows[-1]),"8 = 6 + 2")
        for bad in ("-0.1","0","0.1234","0.6x2"):
            with self.assertRaises(ValidationError):
                pair_options(dimensions(washers=bad))
        with self.assertRaises(ValidationError):
            pair_options(dimensions(stock="5000",washers="1"))
