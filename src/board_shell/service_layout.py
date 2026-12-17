"""Transfer effective, turned dimensions from the arrangement into a new STL study."""
from dataclasses import dataclass

from .core import ValidationError
from .layout import AXES
from .layout_project import assess as check_layout,assert_current
from .module_library import val


@dataclass(frozen=True)
class Handoff:
    ref: str
    items: list
    review: object
    options: dict
    note: str


def transfer(scene,plan,selected):
    assert_current(scene)
    result=check_layout(scene,plan)
    from .layout_reuse import require_original_panel
    require_original_panel(result)
    member=next((m for m in result["members"] if m["id"]==selected),None)
    if not member:
        raise ValidationError("先在排布图选一个已应用的元件。")
    items=[dict(board="",ref=m["id"],box=list(m["box"])) for m in result["members"]]
    review=None
    if scene["kind"]=="dual":
        review=scene.proof.reference.files[0][0].parent
        taken={r["ref"] for r in scene["fixed"] if r["board"]}
        if any(m["ref"] in taken for m in items):
            raise ValidationError("排布件与两版 PCB 位号重复，请先重命名排布件。")
    u,v,k,sign=AXES[member["face"]]
    direction=("-" if sign>0 else "+")+"XYZ"[k]
    options=dict(direction=direction,reserve=plan["rules"]["wall"])
    note="来自当前排布。仅带入元件外廓与已关联的 PCB，原壳、风量和旧装配结论不沿用。"
    if plan.get("reuse"):
        note+=" 此处是独立通道试验，改窗后需回设计工程复核旧壳。"
    if len(member["cuts"])==1:
        shape=member["cuts"][0]
        options.update(kind="tool",size=[shape[2],shape[-1]],
                       offset=[shape[i]-member["uv"][i] for i in (0,1)])
        note+=(" 圆孔按外接矩形检查。" if len(shape)==3 else " 已使用功能开口矩形。")
    else:
        note+=" 没有唯一功能开口，请指定量规或保留本体投影。"
    assert_current(scene)
    return Handoff(selected,items,review,options,note)


def suggested_zone(study,assessment,rim=6.):
    """Suggest a local section. The user can edit all limits before generating."""
    rim=val(rim,"窗口周边留料",.1,1000)
    settings=assessment["settings"]
    direct=settings["direction"]
    k="XYZ".index(direct[1])
    u,v=("XYZ".index(a) for a in assessment["axes"])
    bounds=study.mesh["bounds_mm"]
    window=assessment["window_mm"]
    box=[0.]*6
    for i,axis in enumerate((u,v)):
        box[axis]=round(window[i]-rim,6)
        box[axis+3]=round(window[i+2]+rim,6)
    positions=[r["datum_mm"][k] for r in assessment["rows"]]
    if direct[0]=="-":
        box[k]=bounds["min"][k]-1.
        box[k+3]=min(positions)-.01
    else:
        box[k]=max(positions)+.01
        box[k+3]=bounds["max"][k]+1.
    if box[k]+.001>=box[k+3]:
        box[k],box[k+3]=bounds["min"][k]-1.,bounds["max"][k]+1.
    return dict(label=assessment["ref"][:25]+" 操作区",box=box)
