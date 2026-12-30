"""Offline engineering exercise, manual records and deterministic packet replay."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
from secrets import token_hex

from .assembly_choices import GOALS
from .core import ValidationError
from .field_check import demo_case, demo_lid_case, demo_readings, read_case
from .field_pack import export_path, export_temperatures, replay
from .input_guard import check_destination
from .prescreen import um
from .temperature_compare import Protocol, blank_rows, read_sheet


def new_protocol(sealed=False):
    return Protocol("HS-" + token_hex(8).upper(), sealed=sealed)


def load_bounded(path, limit):
    with Path(path).open("rb") as stream:
        return stream.read(limit+1)


def _run(args):
    if args.mode == "check":
        return replay(args.folder), 0
    if args.mode == "path":
        if args.demo:
            case = demo_case(args.goal or "margin")[0]
        elif args.goal:
            raise ValidationError("仅 --demo 装板练习可使用 --goal。")
        elif args.lid_demo:
            case = demo_lid_case()
        else:
            check_destination(args.output, (args.input,))
            case = read_case(load_bounded(args.input, 256000))
        amount = um(args.adopt, "缩短量", positive=True)/1000 if args.adopt is not None else None
        r = export_path(case, args.output, adopt=amount)
        state = r["after"] if amount is not None else r["before"]
        return r, {"blocked":3, "pending":4, "clear":0}[state["status"]]
    if args.sheet:
        if args.sealed:
            raise ValidationError("从表内读取壳体类型，旧表请先在桌面补充测量条件。")
        check_destination(args.output, (args.sheet,))
        protocol, rows = read_sheet(load_bounded(args.sheet, 65536))
        protocol = replace(protocol, confirmed=args.confirm)
    elif args.confirm:
        raise ValidationError("仅核对自己导入的记录后才可用 --confirm。")
    elif args.demo:
        protocol, rows = demo_readings(demo_case(sealed=args.sealed)[1])
    else:
        protocol, rows = new_protocol(args.sealed), blank_rows()
    r = export_temperatures(protocol, rows, args.output)
    return r, 0 if r["status"] == "compared" else 4


def main(argv):
    parser = argparse.ArgumentParser(prog="field", allow_abbrev=False, description="装入与合盖、改造前后温升")
    modes = parser.add_subparsers(required=True, dest="mode")
    path = modes.add_parser("path", allow_abbrev=False, help="沿 −Z 检查装入和合盖")
    inputs = path.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--demo", action="store_true")
    inputs.add_argument("--lid-demo", action="store_true", help="合盖时折边擦过接口的独立练习")
    inputs.add_argument("--input", type=Path, help="装入输入 JSON")
    path.add_argument("--goal", choices=GOALS, help="演示档位，默认留余量")
    path.add_argument("--adopt", help="按允许端面另存试改和参考图，值为缩短毫米数")
    path.add_argument("--output", type=Path, required=True, help="全新目录")
    heat = modes.add_parser("heat", allow_abbrev=False, help="核对 A、B 各三轮读数")
    inputs = heat.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--demo", action="store_true")
    inputs.add_argument("--blank", action="store_true")
    inputs.add_argument("--sheet", type=Path, help="合榫六行 CSV，导入后重新确认")
    heat.add_argument("--sealed", action="store_true", help="新建密闭盒空表或演示")
    heat.add_argument("--confirm", action="store_true", help="本人已核对同板同壳、同负载和同测法，且各轮独立")
    heat.add_argument("--output", type=Path, required=True, help="全新目录")
    check = modes.add_parser("check", allow_abbrev=False, help="复算并核对输出，不表示装配或测温合格")
    check.add_argument("folder", type=Path)
    args = parser.parse_args(argv)
    try:
        result, code = _run(args)
    except (ValueError, OSError, RuntimeError) as e:
        parser.error(str(e))
    print(json.dumps(result, allow_nan=False, ensure_ascii=False, indent=2))
    return code
