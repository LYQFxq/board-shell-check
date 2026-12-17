"""Read-only engineering decisions from one assessed revision, shared by Tk and exports."""
from dataclasses import dataclass
from math import ceil

from .layout import EPS, FACES, LABELS, projection
from .layout_reuse import changed_services, output_allowed
from .module_library import box2, distance2
from .thermal import FLAGS

ORDER = ("需改", "待核", "可查", "符合")
HEADERS = "分类 复核项 对象 元件名称 安装面 依据 下一步"


@dataclass(frozen=True)
class Item:
    level: str
    kind: str
    title: str
    basis: str
    action: str
    part: str = ""
    face: str = ""
    index: int = -1

    def cells(self, names):
        return (self.level, self.title, self.part, names.get(self.part,""),
                FACES.get(self.face,""), self.basis, self.action)


def format_mm(x):
    """A small signed conflict must never look like zero."""
    if abs(x) <= EPS:
        return "0.000"
    if abs(x) < .0005:
        return f"{x:.4g}"
    return f"{x:.3f}"


def _up(x):
    # State the requirement conservatively to a micron, remove roundoff only.
    return format_mm(ceil(x*1000-1e-8)/1000)


def _down(x):
    return format_mm(-ceil(-x*1000-1e-8)/1000)


def expansion(scene, report, row):
    """One old aperture only. All other old holes/windows stay in place.

    Gap to the neighbouring shape is exact for the current 2D disk/box model.
    The reported web is independent of the installation and tolerance decisions.
    """
    old, new = row["before"],row["after"]
    if not old or not new or row["kind"]!="window":
        return None
    face=row["face"]
    clearance=report["reuse"]["rules"]["edge"]
    web=report["rules"]["web"]
    sides=[]
    if len(old)==3:
        # The actual signed containment margin already includes the edge rule.
        need=[*old[:2], old[2]+2*max(0.,-row["reserve"])]
    else:
        l,b,r,t=box2(old)
        x,y,X,Y=box2(new)
        ext=[max(0.,v) for v in (l-x+clearance,b-y+clearance,X-r+clearance,Y-t+clearance)]
        sides=[(k,n) for k,n in zip(("U−","V−","U+","V+"),ext) if n>EPS]
        l,b,r,t=l-ext[0],b-ext[1],r+ext[2],t+ext[3]
        need=[(l+r)/2,(b+t)/2,r-l,t-b]
    x,y,X,Y=projection(scene["box"],face)
    l,b,r,t=box2(need)
    gaps=[(min(l-x,b-y,X-r,Y-t),"板边")]
    for item in report["reuse"]["rows"]:
        if item["face"]==face and item["before"] and item["old"]!=row["old"]:
            gaps.append((distance2(need,item["before"]),item["old"]))
    for item in scene["protected"]:
        if item["face"]==face:
            gaps.append((distance2(need,item["shape"]),item["ref"]))
    gap,against=min(gaps)
    reserve=gap-web
    return dict(need=need, sides=sides, reserve=reserve, against=against,
                maximum=max(0.,need[2]+2*reserve) if len(need)==3 else None)


def _cut_action(scene, r, row, changes):
    if not row["before"]:
        return "核对安装面与编号。确需新增时，另审面板开孔位置、留边及密封。"
    if not row["after"]:
        return "核对移除或换面原因、遗留开口的封堵和密封。"
    if row["kind"]=="hole":
        if row["status"]=="review":
            return "核对紧固件、孔径、垫圈及螺纹，中心相符不能证明可以紧固。"
        return "先核对装配基准及旋向。再以旧孔为约束试排，复核全部紧固件。"
    result=expansion(scene,r,row)
    lead=""
    change=changes.get(row["part"])
    if change and change["old"] and change["new"]:
        a,b=change["old"],change["new"]
        if a["turn"]!=b["turn"]:
            lead=f'改前 {a["turn"]}°，当前 {b["turn"]}°。若允许转动，先试回 {a["turn"]}° 并复核。'
    if result["maximum"] is not None:
        desc=f'原心需 Ø{_up(result["need"][2])}，上限 Ø{_down(result["maximum"])}'
    else:
        desc="各边增量 "+"、".join(key+" "+_up(n) for key,n in result["sides"])
    tight=result["reserve"]
    reason="不可满足留边" if tight < -EPS else "仅留边满足，需复核强度与密封"
    return (lead+f'单处扩窗试算（mm）{desc}。受 {result["against"]} 限制，'
            f'留边余量 {format_mm(tight)}，{reason}。')


def _panel_items(scene,r):
    data=r.get("reuse")
    if not data:
        yield Item("待核","datum","缺旧壳基准","当前未与原壳比较。",
                   "选择同原点同轴向的旧工程。确认当前排布与原壳一致后，才可点「设为旧壳基准」。")
        return
    if not data["rows"]:
        yield Item("待核","datum","未定义孔窗","没有可以对比的孔窗。",
                   "检查元件安装面和孔窗用途，补齐基准与现件。")
        return
    rev={x["id"]:x for x in r["revisions"]}
    groups={}
    for index,row in enumerate(data["rows"]):
        groups.setdefault(row["face"],[]).append((index,row))
        if row["status"]=="ok":
            continue
        tag=row["new"] or row["old"]
        msg=f'{FACES[row["face"]]} {tag}　{row["note"]}'
        if row["delta"] is not None:
            x,y=row["delta"]
            msg+=f'。ΔU {format_mm(x)}，ΔV {format_mm(y)}，余量 {format_mm(row["reserve"])} mm'
            if row["kind"]=="hole" and abs(row["before"][2]-row["after"][2])>EPS:
                msg+=f'，孔径 {format_mm(row["before"][2])} → {format_mm(row["after"][2])} mm'
        yield Item("需改" if row["status"]=="change" else "待核","cut",tag,msg+"。",
                   _cut_action(scene,r,row,rev),row["part"],row["face"],index)
    for face,rows in groups.items():
        bad=sum(x["status"]=="change" for _,x in rows)
        todo=sum(x["status"]=="review" for _,x in rows)
        matched=len(rows)-bad-todo
        idx,lim=min(rows,key=lambda a:(a[1]["status"]=="ok",
                                      a[1]["reserve"] if a[1]["reserve"] is not None else float("-inf")))
        msg=f'{len(rows)} 处，符合 {matched}，需改 {bad}，待核 {todo}。'
        if lim["reserve"] is not None:
            msg+=f'{lim["new"]} 余量 {format_mm(lim["reserve"])} mm。'
        yield Item("可查" if bad or todo else "符合","panel",FACES[face]+"孔窗汇总",msg,
                   "先看逐处差异。单处扩窗上限不能叠加使用。" if bad or todo else
                   "仅孔窗几何符合。核对图纸公差、实物孔径与安装方向。",lim["part"],face,idx)


def _air_items(r):
    air=r["cooling"]
    if not air:
        yield Item("待核","air","未设通风工况","尚未评估空气温升。",
                   "需要强制通风时放置风扇并填写工况。无此要求时按项目范围处理。")
        return
    key,face=air["fan"],air["face"]
    th=air.get("thermal")
    if not th or not th["cases"]:
        bad=air["status"]=="insufficient" or bool(th and th["status"]=="opening")
        status=FLAGS[th["status"]] if th else ("风量上限不足" if bad else "缺装机工作点")
        yield Item("需改" if bad else "待核","air",status,
                   f'{key} 估算所需风量 {air["required_m3h"]:.2f} m³/h。',
                   "核对进风面积、风扇曲线与风阻。自由风量不能代表装机风量。",key,face)
    else:
        for i,row in enumerate(th["cases"]):
            flag=row["status"]
            msg=f'{key}，{row["watts"]:g} W，转速比 {th["settings"]["speed_pct"]:g}%。'
            if row["rise_k"] is not None:
                msg+=f'空气温升估算 {row["rise_k"]:.3f} K，目标 {air["rise"]:g} K。'
            action="按实机测量风量、温升和局部热点。"
            if flag=="short":
                action="检查风阻、热负荷及可用转速。"+action
                rpm=row["min_speed_pct"]
                if rpm is not None and row["speed_limit"]=="estimated":
                    action=f'按给定曲线试算，目标转速比至少 {_up(rpm)}%，再核对实机余量。'
            if row["over_rated"]:
                action="滤材面速超额定，请核对实际面积。"+action
            if th.get("slow_risk") and row["board"] in th["slow_boards"]:
                action="85% 转速时估算超限。"+action
            yield Item("需改" if flag=="short" else "待核","air",
                       f'{row["board"]} · {FLAGS[flag]}',msg,action,key,face,i)
    for vent in (air,*air["intakes"]):
        if not vent["obstructions"]:
            continue
        first=vent["obstructions"][0]
        ratios="、".join(f"{board} {v:.2f}%" for board,v in vent["projection_pct"].items())
        yield Item("待核","vent",vent["id"]+" 风口投影",
                   f'向内 {air["depth"]:g} mm，直投影遮挡 {ratios}。最近为 {first["ref"]}。',
                   "确认障碍位置与真实流路。投影比不能直接当作流量损失。",
                   vent["id"],vent["face"])


def _space_items(r,members):
    for i,issue in enumerate(r["issues"]):
        key=issue["part"]
        feature=issue["feature"]
        other=issue["against"]
        target=(issue["board"]+" "+other).strip()
        cause=LABELS[issue["code"]]
        detail=(f'{feature} 与 {target}，实距 {format_mm(issue["actual"])} mm，'
                f'要求 {format_mm(issue["required"])} mm，差 {format_mm(-issue["reserve"])} mm。')
        if "/S" in feature or "/S" in other:
            action="核对接线预留的方向和深度，再查插拔、护套与弯曲半径。"
        elif issue["code"] in ("web","reserved"):
            action="核对开口尺寸、留边和受保护区域，再试排。"
        elif members[key]["locked"]:
            action="当前安装位已锁定。核对外形或调整相邻可动件。"
        else:
            action="固定其他件并试排。净距差不等于单轴平移量。"
        yield Item("需改","space",f'{feature} · {issue["board"]} {cause}',detail,action,
                   key,members[key]["face"],i)
    for i,row in enumerate(changed_services(r)):
        old,new=row["old"],row["new"]
        def note(m):
            if m is None:
                return "无此件"
            return FACES[m["face"]]+f' {len(m["service"])} 区'
        msg=f'{row["id"]} 接线预留，{note(old)} → {note(new)}。'
        if old and new and old["service"] and new["service"]:
            extents=[]
            for i,axis in enumerate("XYZ"):
                def span(m):
                    boxes=m["service"]
                    return min(b[i] for b in boxes),max(b[i+3] for b in boxes)
                before,after=span(old),span(new)
                if any(abs(a-b)>EPS for a,b in zip(before,after)):
                    def limits(pair):
                        return " 至 ".join(format_mm(v) for v in pair)
                    extents.append(f"{axis}  {limits(before)} → {limits(after)}")
            msg+=("总范围变化（mm）"+"，".join(extents)+"。" if extents else
                  "总范围相同，内部预留有变化。请对照各区坐标。")
        yield Item("待核","service",row["id"]+" 接线变化",
                   msg,
                   "核对实际线长、线夹、弯曲半径、余线收纳及拆装空间。",
                   row["id"],(new or old)["face"],i)
    for impact in r.get("impact",()):
        key=impact["part"]
        if impact["service_changed"]:
            continue
        a,b=impact["previous"],impact["current"]
        def text(lim):
            return (f'{lim["against"]} 余量 {format_mm(lim["reserve"])} mm' if lim else "无此件")
        yield Item("可查","impact",key+" 装配变化",
                   f'{impact["note"]}。{text(a)} → {text(b)}。',
                   "两版按当前规则计算。查看约束对象是否也发生变化。",key,
                   members.get(key,{}).get("face",""))


def review_items(scene,plan,report):
    """Never change a datum, approve an output or replace the engineer's lock."""
    members={m["id"]:m for m in report["members"]}
    items=list(_panel_items(scene,report))
    items.extend(_space_items(report,members))
    items.extend(_air_items(report))
    if scene["kind"]=="manual":
        items.append(Item("待核","scope","未关联主板","仅检查自由内腔内已录入的元件与孔窗。",
                          "如需检查板上器件、柱和接口，先载入双板共壳复核。"))
    if output_allowed(report):
        rows=report.get("reuse",{}).get("rows",[])
        changed={x["id"] for x in report["revisions"] if x["new"]}
        def priority(key):
            limits=[r["reserve"] for r in rows if r["part"]==key and r["reserve"] is not None]
            return (key not in changed, min(limits,default=float("inf")), key)
        possible=[key for key,m in members.items() if 1<=len(m["holes"])+len(m["cuts"])<=24]
        for key in sorted(possible,key=priority):
            m=members[key]
            reason="与旧版相比有变更。" if key in changed else "按当前安装面核对尺寸。"
            items.append(Item("可查","trial",key+" 局部试装",
                              f'{FACES[m["face"]]}，{len(m["holes"])} 孔、{len(m["cuts"])} 窗。'+reason,
                              "试打当前件的孔窗面板，另核厚度与收缩。实物待测。",key,m["face"]))
    return sorted(items,key=lambda x:ORDER.index(x.level))


def handover(scene,plan,report):
    names={}
    for m in report["members"]:
        names[m["id"]]=next(part["name"] for part in plan["parts"]["parts"] if part["id"]==m["part"])
    return [item.cells(names) for item in review_items(scene,plan,report)]
