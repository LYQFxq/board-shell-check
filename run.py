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
    parser.add_argument("--dxf", type=Path)
    parser.add_argument("--pcb", help="明确指定 PCB UUID")
    parser.add_argument("--config", type=Path, help="显式配准与配对 JSON")
    parser.add_argument("--assembly", type=Path, help="高度、侧板与接口装配参数 JSON")
    parser.add_argument("--output", type=Path, help="检查报告目录")
    parser.add_argument("--cli", default="E:/电脑软件/lceda-pro/lceda-pro.exe")
    parser.add_argument("--workspace", type=Path, help="运行数据目录；默认软件旁 .runtime")
    args = parser.parse_args()
    # Frozen Windows applications may ignore PYTHONIOENCODING and inherit GBK.
    # The CLI contract is UTF-8 JSON, including sourced part symbols such as Ø.
    if args.project or args.version:
        for stream in (sys.stdout, sys.stderr):
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="strict")
    from board_shell import __version__
    if args.version:
        print(__version__)
        return
    app_root = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else ROOT
    runtime = args.workspace or (app_root / ".runtime")
    if args.project:
        from board_shell.eda import read_project
        pcb = read_project(args.cli, args.project, pcb_id=args.pcb, work_dir=runtime)
        if not args.dxf:
            print(json.dumps(pcb, ensure_ascii=False, indent=2))
            return
        if not args.pcb or not args.config or not args.output:
            parser.error("执行检查须同时指定 --pcb、--dxf、--config、--output")
        from board_shell.core import read_dxf, check_geometry
        from board_shell.report import export_report
        panel = read_dxf(args.dxf)
        config = json.loads(args.config.read_text("utf-8-sig"))
        sources = {"project": str(args.project), "dxf": str(args.dxf)}
        if args.assembly:
            from board_shell.assembly import load_assembly_file
            config["assembly"] = load_assembly_file(args.assembly)
            sources["assembly"] = str(args.assembly)
        result = check_geometry(pcb, panel, config)
        report = export_report(args.output, pcb, panel, config, result, sources)
        print(json.dumps({"result": result, "report": report}, ensure_ascii=False, indent=2))
        return
    import tkinter as tk
    from board_shell.ui import App
    root = tk.Tk()
    App(root, app_root)
    root.mainloop()


if __name__ == "__main__":
    main()
