"""Cross-check withdrawn control receipts without starting Tk, EDA or a desktop."""
from collections import Counter
from math import isclose


def _check(truth, message):
    if not truth:
        raise ValueError("控件与原生 EDA 联动复核未通过。"+message)


def near(value, ideal, tolerance=1e-8):
    return type(value) in (float, int) and isclose(value, ideal, rel_tol=0, abs_tol=tolerance)


def validate_flow(data, source, runner_sha, sample_ids, *, writer_version="0.4.0"):
    """Historical delivery keeps 0.4.0. Current cross-check pins its own writer."""
    _check(data.get("version") == writer_version and data.get("schema") == "board-shell-native-controls/1"
           and data.get("mode") == "withdrawn-native-controls" and data.get("passed") is True
           and data.get("completed") is True and data.get("visible_window_acceptance") is False
           and data.get("callback_errors") == 0 and data.get("samples_unchanged") is True,
           "缺少完整运行记录，或混淆了可见窗口与控件验证。")
    _check(source and data.get("application_source_files") == source and data.get("test_sha256") == runner_sha,
           "应用或测试脚本已经改变。")
    _check(data.get("native_reads") == {"list":27, "geometry":56}, "工程清单或几何读取次数不符。")
    cases = data.get("cases", [])
    by_id = {c["case"]: c for c in cases}
    _check(len(cases) == len(sample_ids) == 27 and set(by_id) == sample_ids, "预设重复或缺失。")
    ok = {"baseline", "control-normal", "control-rotated90", "stl-normal-binary",
          "stl-normal-ascii", "local-rib-clear"}
    incomplete = {"control-missing-height", "stl-coarse", "stl-h3-nonround-manual",
                  "stl-boundary-plus0p3", "stl-missing-height", "local-rib-unknown"}
    for key, entry in by_id.items():
        state = "pass" if key in ok else "incomplete" if key in incomplete else "fail"
        _check(entry.get("status") == state and entry.get("report_recomputed") is True and
               entry.get("pairs") == (3 if key == "stl-h3-nonround-manual" else 4), key)
    _check(data.get("counts") == Counter(c["status"] for c in cases) ==
           {"pass":6, "fail":15, "incomplete":6}, "汇总与各预设结果不一致。")
    h3, rib = by_id["h3-offset"], by_id["local-rib"]
    comparison = h3.get("comparison", {})
    _check(h3.get("first_target") == "hole" and near(h3.get("x_mm"), 2, .001) and
           comparison.get("target") == "H3" and comparison.get("change") == "新增不通过" and
           by_id["stl-right-v-notch"].get("first_target") == "outline" and
           rib.get("first_target") == "obstacle" and near(rib.get("overlap_mm"), 1.8),
           "偏孔、凹口或加强筋未关联实际问题。")
    variants = data.get("variants", [])
    _check(len(variants) == 2, "缺少两次尺寸复查。")
    for item, (name, gap, change, delta, status) in zip(variants, (
        ("variant-28.3", .5, "仍缺净距", .5, "fail"), ("variant-29", 1.2, "已消除", .7, "pass"))):
        diff = item.get("comparison", {})
        _check(item.get("case") == name and item.get("status") == status and near(item.get("gap_mm"), gap)
               and item.get("preview_matches_native_recheck") is True and item.get("report_recomputed") is True
               and diff.get("target") == "C4" and diff.get("change") == change and near(diff.get("delta_mm"), delta),
               name + " 的试算、实读或差异判断未对上。")


def preset_ids(manifest):
    return {"baseline", "h3-offset", "overrun", *(c["id"] for c in manifest["cases"])}
