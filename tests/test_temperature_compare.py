"""The six observations are synthetic. No hardware temperatures are asserted."""
from dataclasses import replace
import unittest

from board_shell.core import ValidationError
from board_shell.temperature_compare import Protocol, Reading, compare_rises


def readings():
    # A = 18,20,19 K. B = 13,14,12 K. Ambient and absolute temperatures vary.
    return tuple(Reading(label[0], label[1], condition="回放负载", power="18",
                         ambient=str(room), surface=str(value), stable="是",
                         point="上盖中心", minutes="40", attitude="水平", unit="样机-1")
                 for label, room, value in (("A1", 23, 41), ("A2", 24, 44), ("A3", 23, 42),
                                             ("B1", 24, 37), ("B2", 24, 38), ("B3", 25, 37)))


def conditions(**kw):
    return replace(Protocol("HS-1234567890ABCDEF", sealed=True, ambient_band="2",
                            accuracy="0.5", confirmed=True, sample=True), **kw)


class PairedTemperatures(unittest.TestCase):
    def test_sheet_roundtrip_keeps_identity_raw_fields_and_demo_status_and_rechecks_conditions(self):
        from board_shell.temperature_compare import sheet_bytes, read_sheet, blank_rows
        from board_shell.trial_pack import template
        plan = conditions()
        rows = tuple(replace(r, spacer="6.0", point="金属盖, 中心") for r in readings())
        csv = sheet_bytes(plan, rows)
        self.assertTrue(csv.startswith(b"\xef\xbb\xbf"))
        returned, cells = read_sheet(csv, plan)
        self.assertEqual(returned, replace(plan, confirmed=False))
        self.assertEqual(cells, rows)
        prior, blanks = read_sheet(template(plan.identity), plan)
        self.assertEqual(blanks, blank_rows())
        self.assertFalse(prior.confirmed)
        self.assertEqual(compare_rises(prior, blanks)["status"], "pending")
        self.assertEqual(read_sheet(template("HS-0123456789abde"))[0].identity, "HS-0123456789abde")
        with self.assertRaises(ValidationError):
            read_sheet(csv, replace(plan, identity="HS-0222222222222222"))
        for broken in (csv[:70], csv+b"\na,b,c", b"x"*65537, csv.replace(b",A,2,", b",A,1,"),
                       csv.replace(b"HS-1", b"HS-4", 1), csv.replace(b",18,", b",NaN,", 1)):
            with self.subTest(size=len(broken)), self.assertRaises(ValidationError):
                read_sheet(broken)
        for prefix in ("=", "+", "-", "@", "\t"):
            with self.subTest(prefix=prefix), self.assertRaises(ValidationError):
                sheet_bytes(plan, (replace(rows[0], condition=prefix+"unsafe"),) + rows[1:])

    def test_csv_numeric_formatting_can_change_without_detaching_from_plan(self):
        from board_shell.temperature_compare import sheet_bytes, read_sheet
        plan = conditions(sealed=False, air_limit="10.0", design_w="18.00")
        sheet = sheet_bytes(replace(plan, design_w="18", air_limit="10"), readings())
        actual, _ = read_sheet(sheet, plan)
        self.assertFalse(actual.confirmed)
        self.assertTrue(actual.sample)
        for changed in (dict(design_w="18.000001"), dict(air_limit=""), dict(sealed=True)):
            with self.subTest(changed=changed), self.assertRaises(ValidationError):
                read_sheet(sheet, replace(plan, **changed))

    def test_air_uses_inlet_not_room_and_never_masks_a_failed_surface_comparison(self):
        fan = conditions(sealed=False, air_limit="10", design_w="18.00")
        rows = tuple(replace(row, inlet="27", outlet=value)
                     for row, value in zip(readings(), ("39","40","38","35","38","34")))
        result = compare_rises(fan, rows)
        self.assertEqual(result["air"]["differences_k"], [-4, -2, -4])
        self.assertEqual(result["air"]["above_limit"], ["A1", "A2", "A3", "B2"])
        self.assertEqual(result["air"]["verdict"], "uncertain")
        self.assertEqual(result["surface"]["verdict"], "lower")
        self.assertIsNone(compare_rises(conditions(), rows)["air"])
        wrong = compare_rises(fan, rows[:-1] + (replace(rows[-1], outlet="26"),))
        self.assertEqual(wrong["status"], "partial")
        self.assertIsNone(wrong["air"])
        self.assertEqual(wrong["surface"]["verdict"], "lower")
        self.assertIn("B3", str(wrong["reasons"]))
        empty = compare_rises(fan, tuple(replace(x, surface="", point="") for x in rows))
        self.assertEqual(empty["status"], "compared")
        self.assertIsNone(empty["surface"])
        self.assertEqual(empty["air"]["values_k"], [12,13,11,8,11,7])
        different = compare_rises(replace(fan, design_w="36"), rows)
        self.assertIn("功率", str(different["warnings"]))
        self.assertEqual(different["air"]["above_limit"], [])
        self.assertEqual(different["air"]["limit_k"], None)

    def test_no_invented_certainty_for_an_unrated_meter_or_mixed_pairs(self):
        rows = readings()
        unbounded = compare_rises(conditions(accuracy=""), rows)
        self.assertEqual(unbounded["surface"]["verdict"], "readings")
        mixed = compare_rises(conditions(), rows[:-1] + (replace(rows[-1], surface="45"),))
        self.assertLess(mixed["surface"]["mean_delta_k"], 0)
        self.assertEqual(mixed["surface"]["verdict"], "mixed")
        same = tuple(replace(row, surface=row.ambient) for row in rows)
        self.assertEqual(compare_rises(conditions(), same)["surface"]["mean_a_k"], 0)

    def test_withhold_mean_on_missing_unstable_or_unmatched_conditions(self):
        rows = readings()
        for field, value in (("point", "下盖"), ("minutes", "39"), ("unit", "样机-2"),
                             ("condition", "待机"), ("power", "17.9"), ("attitude", "倒置"),
                             ("stable", "否"), ("ambient", "25.01"), ("closed", "否")):
            with self.subTest(field=field):
                changed = rows[:-1] + (replace(rows[-1], **{field: value}),)
                result = compare_rises(conditions(), changed)
                self.assertEqual(result["status"], "recheck")
                self.assertFalse(result["surface"])
                self.assertIn("B3", str(result["reasons"]))
        for field in ("point", "ambient", "surface", "power", "stable", "attitude", "unit", "minutes"):
            changed = rows[:-1] + (replace(rows[-1], **{field: ""}),)
            with self.subTest(missing=field):
                result = compare_rises(conditions(), changed)
                self.assertEqual(result["status"], "pending")
                self.assertIsNone(result["surface"])
        for option in ({"confirmed":False}, {"ambient_band":""}):
            self.assertEqual(compare_rises(conditions(**option), rows)["status"], "pending")
        with self.assertRaises(ValidationError):
            compare_rises(conditions(), rows[:-1]+rows[:1])
        for patch in (dict(ambient="NaN"), dict(minutes="0"), dict(ambient="-274"),
                      dict(surface="1e309"), dict(power=True), dict(stable="ok")):
            with self.subTest(patch=patch), self.assertRaises(ValidationError):
                compare_rises(conditions(), (replace(rows[0], **patch),) + rows[1:])

    def test_sealed_enclosure_compares_surface_rise_pair_by_pair_at_the_same_site(self):
        r = compare_rises(conditions(), tuple(reversed(readings())))
        self.assertEqual(r["status"], "compared")
        self.assertTrue(r["sample"])
        self.assertFalse(r["production_ready"])
        self.assertIsNone(r["air"])
        s = r["surface"]
        self.assertEqual(s["differences_k"], [-5, -6, -7])
        self.assertEqual((s["mean_a_k"], s["mean_b_k"], s["mean_delta_k"]), (19, 13, -6))
        self.assertEqual((s["peak_a_k"], s["peak_b_k"]), (20, 14))
        self.assertEqual(s["verdict"], "lower")
        self.assertEqual(s["error_bound_k"], 2)
