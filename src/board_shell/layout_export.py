"""Stage new folders only. Regenerate every drawing, coupon, coordinate and report on replay."""
from pathlib import Path
import csv
import hashlib
import io
import os
import tempfile

from . import __version__
from .core import ValidationError
from .input_guard import read_object
from .layout import shapes, plane, FACES
from .layout_dxf import drawings
from .layout_print import trial_piece
from .layout_reuse import output_allowed
from .layout_project import as_bytes, assess, assert_current, open_plan
from .module_library import val, fields, ident


def coordinates(report):
    from .layout_reuse import require_original_panel
    require_original_panel(report)
    stream=io.StringIO()
    out=csv.writer(stream)
    out.writerow(["元件","元件编号","安装面","投影","特征","图层","U_mm","V_mm","直径_mm","宽_mm","高_mm","角度_deg"])
    for m in report["members"]:
        for label,h in shapes(m):
            out.writerow([m["id"],m["part"],FACES[m["face"]],plane(m["face"]),label,
                          "MOUNT" if "/H" in label else "CUTOUT",*h[:2],
                          *([h[2],"",""] if len(h)==3 else ["",*h[2:]]),m["turn"]])
    return stream.getvalue().encode("utf-8-sig")


def _files(scene,plan,trial_id=None,modes=(),thickness=2.4):
    from .layout_report import html
    report=assess(scene,plan)
    files={"plan.json":as_bytes(plan)}
    from .design_review import HEADERS, handover
    actions=handover(scene,plan,report)
    stream=io.StringIO()
    out=csv.writer(stream)
    out.writerow(HEADERS.split())
    for row in actions:
        out.writerow([("'"+v if v.lstrip().startswith(("=","+","-","@")) else v) for v in row])
    files["改版复核.csv"]=stream.getvalue().encode("utf-8-sig")
    if "reuse" in report:
        from .layout_reuse import LABELS
        stream=io.StringIO()
        out=csv.writer(stream)
        out.writerow(["元件","面","基准特征","当前特征","类别","ΔU_mm","ΔV_mm","中心距_mm",
                      "余量_mm","孔中心限差_mm","窗口单边预留_mm","结果","说明"])
        limits=report["reuse"]["rules"]
        for row in report["reuse"]["rows"]:
            out.writerow([row["part"],FACES[row["face"]],row["old"],row["new"],
                          "孔" if row["kind"]=="hole" else "窗",*(row["delta"] or ["",""]),
                          row["shift"],row["reserve"],limits["hole"],limits["edge"],
                          LABELS[row["status"]],row["note"]])
        files["旧壳孔窗复核.csv"]=stream.getvalue().encode("utf-8-sig")
        if report["impact"]:
            from .layout_reuse import IMPACT_HEADER, impact_cells
            stream=io.StringIO()
            out=csv.writer(stream)
            out.writerow(IMPACT_HEADER.split())
            out.writerows(impact_cells(x) for x in report["impact"])
            files["装配变更.csv"]=stream.getvalue().encode("utf-8-sig")
            from .layout_reuse import SERVICE_HEADER,service_cells
            boxes=list(service_cells(report))
            if boxes:
                stream=io.StringIO()
                out=csv.writer(stream)
                out.writerow(SERVICE_HEADER.split())
                out.writerows(boxes)
                files["接线预留.csv"]=stream.getvalue().encode("utf-8-sig")
    thermal=(report["cooling"] or {}).get("thermal")
    if thermal and thermal["cases"]:
        from .thermal import FLAGS, speed_advice
        stream=io.StringIO()
        out=csv.writer(stream)
        out.writerow(["版本","热负荷_W","目标_K","进风_C","滤棉","有效面积_mm2","倍率","参考_m3h","其余参考_Pa",
                      "所需_m3h","工作点_m3h","静压_Pa","滤棉_Pa","其余_Pa","面速_ms","温升_K","排风_C",
                      "余量_K","所需面积_mm2","直投影_pct","图纸进风总面积_mm2","其余参考压降可用预算_Pa",
                      "转速比_pct","本工况自由风量_m3h","热负荷上限_W","目标转速比_pct","转速判读",
                      "对照转速比_pct","对照风量_m3h","对照温升_K","对照状态","估算状态","实物验证"])
        s=thermal["settings"]
        for r in thermal["cases"]:
            other=r["comparison"]
            out.writerow([r["board"],r["watts"],report["cooling"]["rise"],s["ambient_c"],thermal["media"],
                          s["area_mm2"] if s["media"]!="none" else "",s["factor"],s["ref_m3h"],r["loss_pa"],
                          *(r[k] for k in ("required_m3h","flow_m3h","pressure_pa","filter_pa","path_pa",
                                            "velocity_ms","rise_k","exhaust_c","margin_k","min_area_mm2")),
                          report["cooling"]["projection_pct"][r["board"]],report["cooling"]["opening_mm2"],
                          r["max_ref_loss_pa"],s["speed_pct"],thermal["curve"][-1][0],
                          r["max_watts"] if r["status"]!="extrapolated" else "",r["min_speed_pct"],speed_advice(r),
                          other["speed_pct"],other["flow_m3h"],other["rise_k"],FLAGS[other["status"]],
                          FLAGS[r["status"]],"待测"])
        files["散热工况.csv"]=stream.getvalue().encode("utf-8-sig")
    if (not isinstance(modes,(tuple,list)) or len(modes)>2 or
        any(m not in ("panel","frame") for m in modes) or len(modes)!=len(set(modes))):
        raise ValidationError("请指定面板小样、孔位骨架或两者。")
    order=dict(trial_id=ident(trial_id) if modes else None,modes=list(modes),thickness=val(thickness,"试件厚度",.4,30))
    proofs={}
    if output_allowed(report):
        for name,raw in drawings(scene,report).items():
            files[name+".dxf"]=raw
        files["孔窗坐标.csv"]=coordinates(report)
        for mode in modes:
            sample=trial_piece(report,order["trial_id"],mode,order["thickness"])
            name=f'{mode}-{trial_id}.stl'
            files[name]=sample.data
            proofs[name]=sample.report
    elif modes:
        if report["passed"]:
            raise ValidationError("必须沿用旧壳，孔窗尚未全部符合。请取消试件选项以导出问题报告。")
        raise ValidationError("存在机械冲突，只能保存问题报告和可编辑方案。")
    doc=dict(schema="board-shell/layout-review-1",version=__version__,units="mm",physical_test="pending",
             order=order,result=report,trial=proofs)
    files["机械复核.html"]=html(scene,plan,doc,actions=actions).encode("utf-8")
    doc["files"]={name:hashlib.sha256(data).hexdigest() for name,data in files.items()}
    files["layout.json"]=as_bytes(doc)
    return files,report


def write_bundle(scene,plan,destination,trial_id=None,modes=(),thickness=2.4,guard=None):
    target=Path(destination).absolute()
    if os.path.lexists(target):
        raise ValidationError("需使用新的输出目录。已有文件保持原样。")
    assert_current(scene)
    if guard:
        guard()
    files,report=_files(scene,plan,trial_id,modes,thickness)
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".layout-",dir=target.parent) as folder:
        staging=Path(folder)/"result"
        staging.mkdir()
        for name,data in files.items():
            path=staging/name
            path.write_bytes(data)
            if path.read_bytes()!=data:
                raise ValidationError("输出回读不一致，已停止。")
        assert_current(scene)
        if guard:
            guard()
        if os.path.lexists(target):
            raise ValidationError("目录已被占用，请另选位置。")
        staging.rename(target)
    return dict(path=target,html=target/"机械复核.html",passed=report["passed"],output_allowed=output_allowed(report))


def replay_bundle(folder,review=None,*,expected_plan=None):
    root=Path(folder)
    scene,plan=open_plan(root/"plan.json",{},review)
    if expected_plan is not None and plan != expected_plan:
        raise ValidationError("复核包与指定工程的方案不一致。全局排位后请用对应的新方案复核。")
    record=root/"layout.json"
    if record.stat().st_size>32*1024**2:
        raise ValidationError("复核文件超过 32 MiB。")
    doc=read_object(record.read_bytes(),"排布复核")
    if doc.get("version")!=__version__ or doc.get("schema")!="board-shell/layout-review-1":
        raise ValidationError("请使用生成该文件的软件版本复验。")
    order=doc.get("order")
    fields(order,("trial_id","modes","thickness"))
    files,report=_files(scene,plan,**order)
    if {p.name for p in root.iterdir()}!=set(files):
        raise ValidationError("输出目录的文件清单已变化。请使用独立的原始输出目录复验。")
    for name,data in files.items():
        p=root/name
        if p.is_symlink() or not p.is_file() or p.stat().st_size!=len(data) or p.read_bytes()!=data:
            raise ValidationError(f"{name} 与重新生成结果不一致，请核对版本或重新导出。")
    assert_current(scene)
    return report
