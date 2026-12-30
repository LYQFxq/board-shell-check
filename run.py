"""Desktop entry point. Python 3.12+, no application runtime dependencies."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))


def desktop_args(argv):
    if len(argv)==1 and not argv[0].startswith("-") and Path(argv[0]).suffix.lower()==".bscproj":
        return ["--design-project",argv[0]]
    return argv


def main():
    from board_shell import APP_NAME, DESKTOP_BUILD
    from board_shell.windows_update import command, redirect
    frozen=getattr(sys,"frozen",False)
    base=Path(sys.executable).resolve().parent if frozen else ROOT
    if frozen:
        rc=redirect(base,DESKTOP_BUILD,sys.argv[1:])
        if rc is not None:
            return rc
    if sys.argv[1:2] == ["update"]:
        return command(sys.argv[2:],base,DESKTOP_BUILD)
    if sys.argv[1:2] == ["mcp"]:
        from board_shell.mcp_server import serve
        from board_shell.mcp_tools import Files
        p = argparse.ArgumentParser(prog="mcp", description="只读预检，使用标准输入输出")
        p.add_argument("--records", type=Path, help="独立的预检记录目录")
        options = p.parse_args(sys.argv[2:])
        if sys.stdin is None or sys.stdout is None:
            p.error("请使用 BoardShellCLI.exe mcp 启动。")
        files = Files(base / "samples" / "hesun-mcp", options.records or base / "我的预检")
        return serve(files, sys.stdin.buffer, sys.stdout.buffer)
    if sys.argv[1:2] in (["plan"], ["field"]):
        if sys.argv[1] == "field":
            from board_shell.field_cli import main as subcommand
        else:
            from board_shell.plan_cli import main as subcommand
        for stream in (sys.stdout, sys.stderr):
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="strict")
        return subcommand(sys.argv[2:])
    if sys.argv[1:2] == ["adapt"]:
        from board_shell.retro_cli import main as adapt
        return adapt(sys.argv[2:],Path(sys.executable).resolve().parent if getattr(sys,"frozen",False) else ROOT)
    if sys.argv[1:2] == ["bench"]:
        from board_shell.bench_cli import main as bench
        for stream in (sys.stdout, sys.stderr):
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="strict")
        return bench(sys.argv[2:], Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else ROOT)
    if sys.argv[1:2] == ["service"]:
        from board_shell.service_cli import main as service
        for stream in (sys.stdout,sys.stderr):
            if stream is not None and hasattr(stream,"reconfigure"):
                stream.reconfigure(encoding="utf-8",errors="strict")
        return service(sys.argv[2:])
    if sys.argv[1:2] == ["curve"]:
        from board_shell.curve_cli import main as curve
        for stream in (sys.stdout, sys.stderr):
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="strict")
        return curve(sys.argv[2:])
    if sys.argv[1:2] == ["layout"]:
        from board_shell.layout_cli import main as layout
        for stream in (sys.stdout, sys.stderr):
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="strict")
        return layout(sys.argv[2:],Path(sys.executable).resolve().parent if getattr(sys,"frozen",False) else ROOT)
    if sys.argv[1:2] == ["trial"]:
        from board_shell.trial_cli import main as trials
        for stream in (sys.stdout, sys.stderr):
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="strict")
        return trials(sys.argv[2:])
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--version", action="store_true")
    design=parser.add_mutually_exclusive_group()
    design.add_argument("--design-ui",action="store_true",help="直接打开空白设计工程")
    design.add_argument("--design-project",type=Path,help="打开可编辑的 .bscproj，也可把工程直接拖到程序上")
    design.add_argument("--design-copy",type=Path,help="以未命名副本打开 .bscproj，不覆盖原件")
    design.add_argument("--design-self-test",type=Path,metavar="DIR",help="离线运行原生设计工程自检，写入新目录")
    parser.add_argument("--service-ui",action="store_true",help="联动验证与试件变更")
    parser.add_argument("--contact-ui",action="store_true",help="打开贴壳导热试装")
    parser.add_argument("--tolerance-ui",action="store_true",help="打开锁定原壳的隔套公差样例")
    parser.add_argument("--spacer-ui",action="store_true",help="打开嘉立创 B 版，比较隔套和底盖间隙")
    parser.add_argument("--cooling-ui",action="store_true",help="打开外壳与散热片试装")
    parser.add_argument("--frame-ui",action="store_true",help="打开免改壳支架试装")
    parser.add_argument("--adapt-ui",action="store_true",help="用既有毫米 STL 自动避让并试打")
    parser.add_argument("--shell-ui",action="store_true",help="从 PCB 生成 U 形底壳，内置离线样板")
    parser.add_argument("--bench-ui",action="store_true",help="直接查看双板装配复核样件")
    parser.add_argument("--service-self-test",type=Path,metavar="DIR",help="离线联动界面自检，指定新输出目录")
    parser.add_argument("--curve-ui",action="store_true",help="曲面试装与分件")
    parser.add_argument("--irregular-ui",action="store_true",help="直接打开斜肩壳和异形板干涉案例")
    parser.add_argument("--trial-stl",type=Path,help="直接在局部试打中读取单件毫米 STL")
    parser.add_argument("--curve-stl",type=Path,help="通过曲面试装读取指定的毫米 STL")
    parser.add_argument("--layout-ui", action="store_true",help="直接打开元件排布与元件库")
    parser.add_argument("--thermal-ui", action="store_true",help="直接打开双版散热案例")
    parser.add_argument("--trial-ui", action="store_true", help="直接打开局部试打。命令行请用 trial --help")
    group = parser.add_argument_group("两版板共用壳体")
    group.add_argument("--cohousing", type=Path, help="共壳联调案例 JSON，须指定新的 --output 目录")
    group.add_argument("--change", help="案例内的改版键，默认 offset，可用 rotate 跑反例")
    group.add_argument("--window-lock", choices=("free","left","center","translate","fixed"))
    group.add_argument("--reserve-mm", type=float, help="每侧额外设计预留")
    group.add_argument("--max-window-mm", type=float, help="允许的最大窗口宽度")
    group.add_argument("--cohousing-ui", action="store_true", help="直接打开共壳设计工作区")
    parser.add_argument("--project", type=Path, help="原生 .eprj3 文件")
    mechanical = parser.add_mutually_exclusive_group()
    mechanical.add_argument("--dxf", type=Path)
    mechanical.add_argument("--stl", type=Path, help="机械侧STL网格；只读取明确的孔位截面")
    parser.add_argument("--stl-units", choices=("mm", "cm", "m", "inch"), help="明确声明STL源单位")
    parser.add_argument("--section-axis", choices=("x", "y", "z"), help="明确选取截面法向")
    parser.add_argument("--section-mm", type=float, help="沿源模型所选轴的截面位置，换算后毫米")
    parser.add_argument("--max-chord-error-mm", type=float, help="截面圆孔近似裕量上限，默认0.02 mm")
    parser.add_argument("--pcb", help="明确指定 PCB UUID")
    parser.add_argument("--config", type=Path, help="显式配准与配对 JSON")
    parser.add_argument("--assembly", type=Path, help="高度、侧板与接口装配参数 JSON")
    parser.add_argument("--output", type=Path, help="检查报告目录")
    parser.add_argument("--cli",help="本地嘉立创 EDA 专业版可执行文件")
    parser.add_argument("--workspace", type=Path, help="运行数据目录；默认软件旁 .runtime")
    parser.add_argument("--ui-acceptance-output", type=Path, help="可见的自动 GUI 原生重读验收；写入全新证据目录，不使用桌面输入")
    argv=desktop_args(sys.argv[1:])
    args = parser.parse_args(argv)
    if (args.cooling_ui or args.frame_ui or args.contact_ui or args.tolerance_ui or args.spacer_ui) and len(argv)!=1:
        parser.error("请单独使用 --cooling-ui、--contact-ui、--tolerance-ui、--spacer-ui 或 --frame-ui。")
    if args.adapt_ui and argv!=["--adapt-ui"]:
        parser.error("请单独使用 --adapt-ui。")
    if args.shell_ui and argv != ["--shell-ui"]:
        parser.error("请单独使用 --shell-ui。")
    if args.design_ui or args.design_project or args.design_copy or args.design_self_test:
        if len(argv)!=(1 if args.design_ui else 2) or not argv[0].startswith("--design-"):
            parser.error("请单独启动设计工程或设计自检。")
        if args.design_self_test:
            from board_shell.design_acceptance import launch
            base=Path(sys.executable).resolve().parent if getattr(sys,"frozen",False) else ROOT
            if args.design_self_test.exists():
                parser.error("输出目录已存在，请使用新的自检目录。")
            try:
                return launch(args.design_self_test,base)
            except (OSError,ValueError,RuntimeError) as exc:
                parser.error(str(exc))
    if args.service_self_test:
        if len(sys.argv)!=3 or sys.argv[1]!="--service-self-test":
            parser.error("请单独使用 --service-self-test 新目录。")
        from board_shell.service_acceptance import launch
        base=Path(sys.executable).resolve().parent if getattr(sys,"frozen",False) else ROOT
        if args.service_self_test.exists():
            parser.error("输出目录已存在。请选择新位置。")
        try:
            return launch(args.service_self_test,base)
        except (OSError,ValueError,RuntimeError) as exc:
            parser.error(str(exc))
    if args.bench_ui and len(sys.argv)!=2:
        parser.error("请单独使用 --bench-ui。")
    if args.service_ui and len(sys.argv)!=2:
        parser.error("请单独使用 --service-ui。")
    if ((args.curve_ui or args.irregular_ui) and len(sys.argv)!=2) or (args.curve_stl and (len(sys.argv)!=3 or sys.argv[1]!="--curve-stl")):
        parser.error("请单独使用 --irregular-ui、--curve-ui 或 --curve-stl 毫米文件路径。")
    if (args.layout_ui or args.thermal_ui) and len(sys.argv) != 2:
        parser.error("--layout-ui 和 --thermal-ui 请分别单独启动。")
    if (args.trial_ui and len(sys.argv)!=2) or (args.trial_stl and (len(sys.argv)!=3 or sys.argv[1]!="--trial-stl")):
        parser.error("请单独使用 --trial-ui 或 --trial-stl 毫米文件路径。")
    if not args.cli and (args.project or args.cohousing or args.ui_acceptance_output):
        args.cli = "E:/电脑软件/lceda-pro/lceda-pro.exe"
    change_options = (args.change, args.window_lock, args.reserve_mm, args.max_window_mm)
    if not args.cohousing and any(v is not None for v in change_options):
        parser.error("共壳求解参数必须与 --cohousing 案例一起使用。")
    if args.cohousing or args.cohousing_ui:
        if (args.cohousing and args.cohousing_ui) or any((args.ui_acceptance_output,args.project,
                args.dxf,args.stl,args.pcb,args.version,args.stl_units,args.section_axis,args.assembly,
                args.config,args.section_mm is not None,args.max_chord_error_mm is not None)):
            parser.error("共壳案例不能与单板工作流混用。")
        if bool(args.cohousing) != bool(args.output):
            parser.error("--cohousing 必须指定 --output 新目录，交互界面请直接使用 --cohousing-ui。")
    if args.ui_acceptance_output and any((args.project, args.dxf, args.stl, args.version, args.pcb,
                                          args.config, args.assembly, args.output, args.stl_units,
                                          args.section_axis, args.section_mm is not None,
                                          args.max_chord_error_mm is not None)):
        parser.error("--ui-acceptance-output 须独立运行 GUI，不能与命令行检查或版本查询混用。")
    # Frozen Windows applications may ignore PYTHONIOENCODING and inherit GBK.
    # The CLI contract is UTF-8 JSON, including sourced part symbols such as Ø.
    if not args.ui_acceptance_output:
        for stream in (sys.stdout, sys.stderr):
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="strict")
    if args.version:
        print(DESKTOP_BUILD)
        return
    try:
        execute(args, parser)
    except (ValueError, OSError, RuntimeError, TimeoutError) as exc:
        if not (args.project or args.stl or args.dxf or args.cohousing):
            raise
        parser.error(str(exc))


def save_section(directory, source, inspection):
    """Publish a standalone inspection without overwriting another file."""
    import os
    import tempfile
    from board_shell.input_guard import check_destination

    name = "STL截面读取.json"
    check_destination(directory, (source,), (name,))
    payload = json.dumps(inspection, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
    if hashlib.sha256(source.read_bytes()).hexdigest() != inspection["panel"]["source_sha256"]:
        raise ValueError("截面读取期间 STL 已改变，请保存后重新读取。")
    directory.mkdir(parents=True, exist_ok=True)
    target = directory/name
    if os.path.lexists(target):
        if (not target.is_symlink() and target.is_file()
                and target.stat().st_size == len(payload) and target.read_bytes() == payload):
            return
        raise ValueError("目录中已有不同的 STL截面读取.json。已保留原文件，请指定新的 --output 目录。")
    stream = tempfile.NamedTemporaryFile(dir=directory, prefix=".stl-section-", delete=False)
    pending = Path(stream.name)
    try:
        with stream:
            stream.write(payload)
        # Windows rename refuses an existing target. Use a no-replace link
        # on POSIX so two simultaneous exports cannot replace one another.
        if os.name == "nt":
            pending.rename(target)
        else:
            os.link(pending, target)
    except FileExistsError:
        raise ValueError("输出目录已有同名文件。已保留原文件，请指定新的 --output 目录。") from None
    finally:
        pending.unlink(missing_ok=True)


def execute(args, parser):
    from board_shell import __version__
    from board_shell.input_guard import check_destination, read_object
    from board_shell.report_delivery import REPORT_NAMES
    if args.cohousing:
        from board_shell.cohousing import load_study, capture, analyse
        from board_shell.shared_export import publish
        import os
        if os.path.lexists(args.output):
            parser.error("共壳报告必须使用全新目录。原文件保持不动。")
        study = load_study(args.cohousing, args.change or "offset")
        check_destination(args.output, study.sources())
        app_dir = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else ROOT
        from board_shell.windows_update import home_for
        workspace = args.workspace or (home_for(app_dir) / ".runtime" / "cohousing")
        if workspace.resolve().is_relative_to(args.output.resolve()):
            parser.error("临时目录不能放在本次输出目录中。")
        pair = capture(study, args.cli, workspace)
        result = analyse(pair, lock=args.window_lock or "free", reserve=args.reserve_mm,
                         max_width=args.max_window_mm)
        summary = publish(pair,result,args.output)
        print(json.dumps({key:summary[key] for key in ("status","lock","reasons","selected","review")},
                         ensure_ascii=False,allow_nan=False,indent=2))
        return
    if not args.project and (args.dxf or args.pcb or args.config or args.assembly or (args.output and not args.stl)):
        parser.error("二维或装配检查需要 --project 原生工程。仅检查网格时只使用 --stl 与截面参数。")
    if not args.stl and (args.stl_units or args.section_axis or args.section_mm is not None
                         or args.max_chord_error_mm is not None):
        parser.error("提供截面参数时需同时指定 --stl 。")
    checking = bool(args.project and (args.dxf or args.stl))
    if args.project and not checking and (args.config or args.assembly or args.output):
        parser.error("执行检查须指定 --dxf 或 --stl 机械输入。")
    if checking:
        if not args.pcb or not args.config or not args.output:
            parser.error("执行检查须同时指定 --pcb、--dxf 或 --stl、--config、--output 。")
        check_destination(args.output, (args.project, args.dxf, args.stl, args.config, args.assembly),
                          REPORT_NAMES.values())
        raw = args.config.read_bytes()
        config = read_object(raw, "配对参数")
        if not isinstance(config.get("mechanical_input", {}), dict):
            parser.error("mechanical_input 必须是机械输入参数对象。")
        if config.get("assembly") is not None and not args.assembly:
            parser.error("请用 --assembly 明确指定本次装配文件。不能把上次报告内的装配快照当作新读取的尺寸。")
        if args.dxf and config.get("mechanical_input", {}).get("mode", "dxf") != "dxf":
            parser.error("当前机械输入为 DXF，配置却引用了其他模式。请重新确认截面或配对。")
    stl_panel = None
    stl_options = None
    if args.stl:
        if not args.stl_units or not args.section_axis or args.section_mm is None:
            parser.error("STL须明确指定 --stl-units、--section-axis 和 --section-mm；不能猜单位或截面。")
        from board_shell.stl import read_stl, slice_stl
        if args.max_chord_error_mm is None:
            args.max_chord_error_mm = .02
        mesh = read_stl(args.stl, args.stl_units)
        stl_panel = slice_stl(mesh, args.section_axis, args.section_mm, args.max_chord_error_mm)
        stl_options = {"mode": "stl", "units": args.stl_units, "axis": args.section_axis,
                       "level_mm": args.section_mm, "max_chord_error_mm": args.max_chord_error_mm}
        if not args.project:
            inspection = {"software": "板壳校核 " + __version__, "status": "read-not-checked",
                          "scope": "仅为声明单位下的STL网格截面读取，不是PCB装配或完整三维干涉结论。",
                          "mechanical_input": stl_options, "panel": stl_panel}
            if args.output:
                save_section(args.output, args.stl, inspection)
            print(json.dumps(inspection, ensure_ascii=False, indent=2, allow_nan=False))
            return
        saved = config.get("mechanical_input", {})
        for key, value in {**stl_options, "source_sha256": stl_panel["source_sha256"]}.items():
            if key in saved and (isinstance(saved[key], bool) or saved[key] != value):
                parser.error(f"STL 输入与配对配置的 {key} 不一致，请核对单位、截面和孔位配对。")
        config["mechanical_input"] = stl_options
    app_root = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else ROOT
    from board_shell.windows_update import home_for
    runtime = args.workspace or (home_for(app_root) / ".runtime")
    if args.project:
        from board_shell.eda import read_project
        pcb = read_project(args.cli, args.project, pcb_id=args.pcb, work_dir=runtime)
        if not args.dxf and stl_panel is None:
            print(json.dumps(pcb, ensure_ascii=False, indent=2))
            return
        from board_shell.core import read_dxf, check_geometry
        from board_shell.report import export_report
        panel = stl_panel if stl_panel is not None else read_dxf(args.dxf)
        sources = {"project": str(args.project)}
        if stl_panel is not None:
            sources["mechanical_stl"] = str(args.stl)
        else:
            sources["dxf"] = str(args.dxf)
        if args.assembly:
            from board_shell.assembly import load_assembly_file
            config["assembly"] = load_assembly_file(args.assembly)
            sources["assembly"] = str(args.assembly)
        result = check_geometry(pcb, panel, config)
        from board_shell.eda import project_matches_snapshot
        from board_shell.assembly import assembly_matches_snapshot
        if (args.config.read_bytes() != raw or not project_matches_snapshot(args.project, pcb)
                or hashlib.sha256((args.stl or args.dxf).read_bytes()).hexdigest() != panel["source_sha256"]
                or (args.assembly and not assembly_matches_snapshot(args.assembly, config["assembly"]))):
            parser.error("读取期间工程或机械输入、配对及其关联文件发生变化，请确认保存后重新检查。")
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
    app = App(root, app_root, eda_cli=args.cli)
    if not args.ui_acceptance_output:
        from board_shell.ui_landing import show_home
        show_home(app)
    if getattr(sys,"frozen",False) and not any("self-test" in s or "acceptance" in s for s in sys.argv[1:]):
        from board_shell.ui_updates import controller
        updater=controller(app)
        root.after(3500,lambda:updater.start(background=True))
    if args.adapt_ui or args.cooling_ui or args.frame_ui or args.contact_ui or args.tolerance_ui or args.spacer_ui:
        from board_shell.ui_retrofit import open_retro
        key=("tolerance" if args.tolerance_ui else "jlc-b" if args.spacer_ui else "cool" if args.cooling_ui else "contact" if args.contact_ui
             else "bump" if args.frame_ui else None)
        root.after_idle(lambda:open_retro(app,key))
    if args.shell_ui:
        from board_shell.ui_u_shell import open_shell
        root.after_idle(lambda:open_shell(app))
    if args.design_ui or args.design_project or args.design_copy:
        from board_shell.ui_layout import start_design
        root.after_idle(lambda:start_design(app,args.design_project or args.design_copy,as_copy=bool(args.design_copy)))
    if args.layout_ui or args.thermal_ui:
        from board_shell.ui_layout import open_layout
        root.after_idle(lambda:open_layout(app,sample="thermal" if args.thermal_ui else "lid"))
    if args.trial_ui or args.trial_stl:
        from board_shell.ui_print import open_print
        root.after_idle(lambda:open_print(app,mm_path=args.trial_stl))
    if args.bench_ui:
        from board_shell.ui_bench import open_bench
        root.after_idle(lambda:open_bench(app))
    if args.service_ui:
        from board_shell.ui_service import open_service
        root.after_idle(lambda:open_service(app))
    if args.curve_ui or args.curve_stl or args.irregular_ui:
        from board_shell.ui_curve import open_curve
        root.after_idle(lambda:open_curve(app,args.curve_stl,example="visor-hit" if args.irregular_ui else None))
    if args.cohousing_ui:
        from board_shell.ui_cohousing import open_study
        app.joint_runtime = args.workspace or runtime / "cohousing"
        root.after_idle(lambda:open_study(app))
    if args.ui_acceptance_output:
        from board_shell.ui_acceptance import AcceptanceDriver
        # Keep the driver alive for callbacks, without replacing any App reader.
        app.acceptance_driver = AcceptanceDriver(app, args.ui_acceptance_output)
        app.acceptance_driver.start()
    app.mainloop()


if __name__ == "__main__":
    from multiprocessing import freeze_support
    freeze_support()
    raise SystemExit(main())
