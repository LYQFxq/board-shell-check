"""Desktop entry point. Python 3.12+, no application runtime dependencies."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))


def main():
    parser = argparse.ArgumentParser(description="钣金协同工作台 · 板壳校核")
    parser.add_argument("--version", action="store_true")
    parser.add_argument("--project", type=Path, help="原生 .eprj3 文件")
    mechanical = parser.add_mutually_exclusive_group()
    mechanical.add_argument("--dxf", type=Path)
    mechanical.add_argument("--stl", type=Path, help="机械侧STL网格；只读取明确的孔位截面")
    parser.add_argument("--stl-units", choices=("mm", "cm", "m", "inch"), help="明确声明STL源单位")
    parser.add_argument("--section-axis", choices=("x", "y", "z"), help="明确选取截面法向")
    parser.add_argument("--section-mm", type=float, help="沿源模型所选轴的截面位置，换算后毫米")
    parser.add_argument("--max-chord-error-mm", type=float, default=.02, help="截面圆孔近似裕量上限，默认0.02 mm")
    parser.add_argument("--pcb", help="明确指定 PCB UUID")
    parser.add_argument("--config", type=Path, help="显式配准与配对 JSON")
    parser.add_argument("--assembly", type=Path, help="高度、侧板与接口装配参数 JSON")
    parser.add_argument("--output", type=Path, help="检查报告目录")
    parser.add_argument("--cli", default="E:/电脑软件/lceda-pro/lceda-pro.exe")
    parser.add_argument("--workspace", type=Path, help="运行数据目录；默认软件旁 .runtime")
    parser.add_argument("--ui-acceptance-output", type=Path, help="可见的自动 GUI 原生重读验收；写入全新证据目录，不使用桌面输入")
    args = parser.parse_args()
    if args.ui_acceptance_output and (args.project or args.dxf or args.stl or args.version):
        parser.error("--ui-acceptance-output 须独立运行 GUI，不能与命令行检查或版本查询混用。")
    # Frozen Windows applications may ignore PYTHONIOENCODING and inherit GBK.
    # The CLI contract is UTF-8 JSON, including sourced part symbols such as Ø.
    if args.project or args.version or args.stl:
        for stream in (sys.stdout, sys.stderr):
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="strict")
    from board_shell import __version__
    if args.version:
        print(__version__)
        return
    stl_panel = None
    stl_options = None
    if args.stl:
        if not args.stl_units or not args.section_axis or args.section_mm is None:
            parser.error("STL须明确指定 --stl-units、--section-axis 和 --section-mm；不能猜单位或截面。")
        from board_shell.stl import read_stl, slice_stl
        mesh = read_stl(args.stl, args.stl_units)
        stl_panel = slice_stl(mesh, args.section_axis, args.section_mm, args.max_chord_error_mm)
        stl_options = {"mode": "stl", "units": args.stl_units, "axis": args.section_axis,
                       "level_mm": args.section_mm, "max_chord_error_mm": args.max_chord_error_mm}
        if not args.project:
            inspection = {"software": "板壳校核 " + __version__, "status": "read-not-checked",
                          "scope": "仅为声明单位下的STL网格截面读取，不是PCB装配或完整三维干涉结论。",
                          "mechanical_input": stl_options, "panel": stl_panel}
            if args.output:
                args.output.mkdir(parents=True, exist_ok=True)
                (args.output / "STL截面读取.json").write_text(json.dumps(inspection, ensure_ascii=False, indent=2, allow_nan=False), "utf-8")
            print(json.dumps(inspection, ensure_ascii=False, indent=2, allow_nan=False))
            return
    app_root = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else ROOT
    runtime = args.workspace or (app_root / ".runtime")
    if args.project:
        from board_shell.eda import read_project
        pcb = read_project(args.cli, args.project, pcb_id=args.pcb, work_dir=runtime)
        if not args.dxf and stl_panel is None:
            print(json.dumps(pcb, ensure_ascii=False, indent=2))
            return
        if not args.pcb or not args.config or not args.output:
            parser.error("执行检查须同时指定 --pcb、--dxf或--stl、--config、--output")
        from board_shell.core import read_dxf, check_geometry
        from board_shell.report import export_report
        panel = stl_panel if stl_panel is not None else read_dxf(args.dxf)
        config = json.loads(args.config.read_text("utf-8-sig"))
        sources = {"project": str(args.project)}
        if stl_panel is not None:
            config["mechanical_input"] = stl_options
            sources["mechanical_stl"] = str(args.stl)
        else:
            sources["dxf"] = str(args.dxf)
        if args.assembly:
            from board_shell.assembly import load_assembly_file
            config["assembly"] = load_assembly_file(args.assembly)
            sources["assembly"] = str(args.assembly)
        result = check_geometry(pcb, panel, config)
        report = export_report(args.output, pcb, panel, config, result, sources)
        print(json.dumps({"result": result, "report": report}, ensure_ascii=False, indent=2))
        return
    from board_shell.display import enable_system_dpi_awareness
    from board_shell.window_icons import set_app_user_model_id
    set_app_user_model_id()
    enable_system_dpi_awareness()
    import tkinter as tk
    from board_shell.ui import App
    root = tk.Tk()
    app = App(root, app_root)
    if args.ui_acceptance_output:
        from board_shell.ui_acceptance import AcceptanceDriver
        app.exe_var.set(args.cli)
        # Keep the driver alive for callbacks, without replacing any App reader.
        app.acceptance_driver = AcceptanceDriver(app, args.ui_acceptance_output)
        app.acceptance_driver.start()
    root.mainloop()


if __name__ == "__main__":
    main()
