"""Offline fixtures on withdrawn Tk controls. This is never live GUI acceptance.

Reads native PCB fields from saved JSON as *test data only*. The application
re-parses the mechanical files. No native EDA process or visible window.
"""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import tkinter as tk
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from board_shell import __version__
from board_shell.ui import App
from board_shell.ui_acceptance import verify_scope_text
from board_shell.review import compare_results, load_reference


def require(condition,message):
    if not condition:
        raise AssertionError(message)


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def run_case(app, folder, record):
    root = app.root
    label = record["case"]
    old = folder/label/"检查结果.json"
    data = read(old)
    pcb, cfg = data["pcb"], data["config"]
    app.project_path=ROOT/"samples"/record["project"]
    app._on_project_list(pcb)
    if app._selected_pcb_id()!=pcb["pcb_id"]:
        selected=next(b for b in app.pcbs if b["id"]==pcb["pcb_id"])
        app.pcb_var.set(app._pcb_title(selected))
    app._clear_assembly()
    mechanical=ROOT/"samples"/record["mechanical"]
    if record["assembly"]:
        app._on_stl(app._read_stl_input(mechanical,cfg["mechanical_input"]))
        require(app._set_assembly(ROOT/"samples"/record["assembly"]),"assembly fixture")
    else:
        app._set_panel(mechanical)
    app._on_geometry(pcb,app._make_config())
    require(app.result is None and app.dirty and not root.winfo_ismapped(),"proposal cannot be calculated")
    pairs={v:k for k,v in app.pair_choices.items()}
    area={v:k for k,v in app.area_options.items()}
    with app._programmatic_inputs():
        app.origin_x.set(str(cfg.get("origin_x",0)))
        app.origin_y.set(str(cfg.get("origin_y",0)))
        app.rotation.set(str(int(cfg.get("rotation_deg",0))))
        app.tolerance.set(str(cfg["tolerance_mm"]))
        app.edge_tolerance.set(str(cfg.get("edge_tolerance_mm",.01)))
        app.area_var.set(area[cfg["area_id"]])
        for k,var in app.hole_selected_vars.items():
            var.set(k in cfg["pairs"])
            app.pair_vars[k].set(pairs[cfg["pairs"][k]] if var.get() else "未配对")
    app._hole_selection_changed()
    app._on_geometry(pcb,app._make_config())
    root.update()
    require(app.result is not None and not app.dirty and not app.busy,label+" did not recalculate")
    expect=data["result"]
    require({k:v for k,v in expect.items() if k!="config"}==
            {k:v for k,v in app.result.items() if k!="config"},label+" calculation mismatch")
    require(app.config["pairs"]==cfg["pairs"] and len(app.table.get_children())==len(cfg["pairs"]),"pair list")
    verify_scope_text(app.scope_var.get(),app.result)
    require(app._sources_current(pcb,app.config),label+" sample identity mismatch")
    require(app.review_tab.load(old) and app.review_tab.reference and not app.review_tab.items and
            "变化 0 项" in app.review_tab.summary.get(),label+" reference review "+app.review_tab.summary.get())
    observed=[]
    for expected in app.problems:
        app.next_issue_button.invoke()
        root.update()
        kind, i = expected["locate"]
        tab={"hole":app.hole_tab,"outline":app.hole_tab,"height":app.assembly_tab,"port":app.assembly_tab,
             "stack":app.assembly_tab,"model":app.model_tab,"obstacle":app.obstacle_view.tab}[kind]
        require(app.tabs.select()==str(tab),label+" wrong tab "+kind)
        if kind=="hole":
            require(app.selected_hole==i,label+" wrong hole")
        if kind=="outline":
            require(app.selected_outline_violation==i,label+" wrong outline")
        if kind in ("height","port","obstacle"):
            table={"height":app.height_table,"port":app.port_table,"obstacle":app.obstacle_view.table}[kind]
            require(table.selection()==(str(i),),label+" wrong row "+kind)
        if kind=="obstacle":
            require(app.obstacle_view.active[2]==app.result["assembly"]["obstacle_check"]["rows"][i],
                    label+" drawing and row disagree")
        observed.append([kind,i])
    require(bool(observed)==(expect["status"]!="pass"),label+" missing risk navigation")
    pairs_to_compare={"18-dxf-h3":("17-dxf-normal","新增不通过"),
                      "14-rib-tight":("13-rib","仍缺净距"),"15-rib-clear":("14-rib-tight","已消除")}
    change=None
    if label in pairs_to_compare:
        base,claim=pairs_to_compare[label]
        before=folder/base/"检查结果.json"
        require(app.review_tab.load(before),"missing reference")
        real=compare_results(load_reference(before),pcb,app.panel,app.result)
        row=real["rows"][0]
        require(row["change"]==claim and app.review_tab.items["0"]==row,label+" wrong change")
        app.review_tab.table.selection_set("0")
        root.update()
        app.review_tab.locate_button.invoke()
        root.update()
        if row["locate"][0]=="obstacle":
            require(app.obstacle_view.active[2]["ref"]=="C4","changed row C4")
        else:
            require(app.result["rows"][app.selected_hole]["name"]=="H3","changed row H3")
        change={"baseline":base,"label":row["label"],"verdict":claim,"delta_mm":row["delta_mm"]}
    brief={"case":label,"status":expect["status"],"scope":app.scope_var.get(),"focus_targets":observed,
           "changed_row":change,"fixture_sha256":hashlib.sha256(old.read_bytes()).hexdigest()}
    app.origin_x.set("13.123")
    root.update()
    require(app.dirty and not app.result and not app.problems and app.export_button.instate(["disabled"])
            and not app.review_tab.table.get_children() and not app.obstacle_view.active,label+" stale result")
    app.review_tab.restore_button.invoke()
    require(app.dirty and app.result is None and app._make_config()["pairs"]==cfg["pairs"]
            and float(app.origin_x.get())==cfg.get("origin_x",0),label+" restored stale or wrong pairing")
    require(not root.winfo_ismapped(),"window unexpectedly mapped")
    return brief


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",type=Path,default=ROOT/"evidence/v0.4.0-native-regression")
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    native=read(args.input/"regression-summary.json")
    require(native["passed"] and len(native["cases"])==19 and not args.output.exists(),"test fixtures or output")
    rows=[]
    with tempfile.TemporaryDirectory() as tmp, patch("board_shell.ui.read_project",side_effect=AssertionError("offline")) as reader:
        root=tk.Tk()
        root.withdraw()
        errors=[]
        root.report_callback_exception=lambda t,e,b:errors.append((t.__name__,str(e)))
        app=App(root,Path(tmp))
        try:
            # Same live widget instances for every switch, including STL -> DXF.
            for r in native["cases"]:
                rows.append(run_case(app,args.input,r))
                require(not errors,str(errors))
                print(r["case"],"ok (offline)",flush=True)
        finally:
            app.close()
        reader.assert_not_called()
    record={"version":__version__,"passed":True,"mode":"withdrawn-widgets-offline-fixtures",
            "live_gui_acceptance":False,"native_reads_by_this_script":0,"visible_windows":0,
            "all_cases_in_one_withdrawn_app":True,"tk_callback_errors":0,
            "scope":"PCB fields from recorded JSON serve only as test inputs. Mechanical files parsed again. No screen inspection, actual EDA launch or recording.",
            "checked_local":datetime.now().astimezone().isoformat(timespec="seconds"),
            "cases":rows,"total_focus_targets":sum(len(r["focus_targets"]) for r in rows)}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open("x",encoding="utf-8",newline="\n") as out:
        json.dump(record,out,ensure_ascii=False,indent=2,allow_nan=False)
        out.write("\n")


if __name__=="__main__":
    main()
