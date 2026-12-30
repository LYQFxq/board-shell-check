"""Local assembly inputs, reversible decisions and an itemized re-use list."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from decimal import Decimal
from hashlib import sha256
import json
import math
from pathlib import Path
import re

from .core import ValidationError, validate_outline
from .input_guard import read_object
from .prescreen import pair_options, FIELDS, um, cooling
from .rear_map import Fixture, Plate, Opening, evaluate, example

VERSION="hesun/mechanical-screen-1"
BILLABLE=("需换件","需改壳")


@dataclass(frozen=True)
class Job:
    shell: str
    plate: Plate | None
    spots: tuple
    offset: float
    extra: float
    dims: dict
    installed: str = ""
    thermal: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Action:
    key: str
    title: str
    before: str
    after: str
    action: str
    note: str
    attention: bool = False
    clearance: str = ""


def practice():
    spots=(Fixture("S1",17.,34.,5.7),Fixture("S2",49.,34.,5.7))
    a=dict(inner="25.3",thickness="1.6",stack="17.8",leg="2.6",head="1.6",
           margin="0.5",error="0.2",stock="4 5 6",base="3.5",sinks="12 14 14.3 15")
    b=dict(a,head="1.2",stack="18.2",base="3.9",washers="0.6")
    return (Job("示例支架",example("A"),spots,.25,.2,a,"5"),
            Job("示例支架",example("B"),spots,.25,.2,b,"4.6"))


def _string(item,cap=100):
    if not isinstance(item,str) or not item.strip() or len(item)>cap or not item.isprintable():
        raise ValidationError("名称或说明不是有效的单行文本。")
    return item


def _n(value,lo=-50000,hi=50000):
    if type(value) not in (int,float) or not lo<=value<=hi:
        raise ValidationError("预检记录存在无效尺寸。")
    return value


def _board(row):
    if row is None:
        return None
    if not isinstance(row,dict) or set(row)!=set(Plate.__dataclass_fields__):
        raise ValidationError("板图字段不匹配。")
    geom=row["outline"]
    if not (3<=len(geom)<=800 and len(row["holes"])<=500 and len(row["marks"])<=32000
            and len(row["notes"])<=20 and isinstance(row["complete"],bool)):
        raise ValidationError("板图范围或资料状态异常。")
    rim=tuple((_n(x),_n(y)) for x,y in geom)
    validate_outline([*rim,rim[0]])
    holes=tuple((_n(x),_n(y),_n(d,.000001)) for x,y,d in row["holes"])
    marks=[]
    for raw in row["marks"]:
        q=Opening(**raw)
        _string(q.ref,150)
        _n(q.x)
        _n(q.y)
        for v in (q.r,q.u,q.v):
            _n(v,0)
        if (q.r+min(q.u,q.v)<=0 or q.kind not in
                ("开窗","孔口","焊盘包络","板背器件","定位孔","钻孔","待核孔")):
            raise ValidationError("预检板图包含未知标记或无效半径。")
        marks.append(q)
    if not re.fullmatch("[a-fA-F0-9]{64}|",row["digest"]):
        raise ValidationError("板图来源标识损坏。")
    return Plate(_string(row["name"],255),rim,holes,tuple(marks),
                 tuple(_string(s,300) for s in row["notes"]),_string(row["source"]),
                 row["digest"],row["complete"])


def _job(obj):
    if (not isinstance(obj,dict) or set(obj)!=set(Job.__dataclass_fields__)
            or not isinstance(obj["spots"],(list,tuple)) or len(obj["spots"])>12):
        raise ValidationError("请选择合榫的装配预检记录。")
    spots=tuple(Fixture(**s) for s in obj["spots"])
    for s in spots:
        if not re.fullmatch(r"S(?:[1-9]|1[012])",s.ref) or type(s.mounted) is not bool:
            raise ValidationError("支点编号或类型错误。")
        _n(s.x)
        _n(s.y)
        _n(s.d,.001,5000)
    dims=obj["dims"]
    if (not isinstance(dims,dict) or set(dims)-set(FIELDS)-{"base","sinks"}
            or any(not isinstance(v,str) or len(v)>240 for v in dims.values())
            or not isinstance(obj["installed"],str) or len(obj["installed"])>12):
        raise ValidationError("卡尺记录内容异常。")
    if dims:
        pair_options(dims,obj["installed"])
    elif obj["installed"]:
        raise ValidationError("需先填写尺寸，才能指定总架高。")
    plate=_board(obj["plate"])
    heat=cooling(obj["thermal"])
    if plate is None and (spots or (not dims and heat is None)):
        raise ValidationError("请先读板或完成卡尺试算。")
    result=Job(_string(obj["shell"],64),plate,spots,_n(obj["offset"],0,5000),
               _n(obj["extra"],0,5000),dict(dims),obj["installed"],dict(obj["thermal"]))
    if plate and spots:
        evaluate(plate,spots,result.offset,result.extra)
    return result


def _encode(data):
    return json.dumps(data,sort_keys=True,ensure_ascii=False,allow_nan=False,
                      separators=(",",":")).encode("utf8")


def job_bytes(job):
    info=asdict(job)
    _job(info)
    data=_encode(dict(schema=VERSION,units="mm",input=info,checksum=sha256(_encode(info)).hexdigest()))
    if len(data)>12_000_000:
        raise ValidationError("预检图形过多，记录超过 12 MB。")
    return data


def save_job(job,path):
    data=job_bytes(job)
    with Path(path).open("xb") as f:
        f.write(data)


def load_job(path):
    with Path(path).open("rb") as stream:
        raw=stream.read(12_000_001)
    if len(raw)>12_000_000:
        raise ValidationError("预检记录大于 12 MB。")
    obj=read_object(raw,"预检记录")
    try:
        if (set(obj)!={"schema","units","input","checksum"} or obj["schema"]!=VERSION or
                obj["units"]!="mm" or obj["checksum"]!=sha256(_encode(obj["input"])).hexdigest()):
            raise ValidationError("记录格式或校验值不匹配。请从原始文件重新建立预检记录。")
        return _job(obj["input"])
    except ValidationError:
        raise
    except (TypeError,ValueError,KeyError,RecursionError,OverflowError) as e:
        raise ValidationError("预检记录内容不完整，请重新保存。") from e


def _ring(rim):
    points=tuple((round(x,5),round(y,5)) for x,y in rim)
    i=points.index(min(points))
    pts=points[i:]+points[:i]
    return min(pts,pts[:1]+pts[:0:-1])


def _holes(p):
    return sorted(tuple(round(x,5) for x in row) for row in p.holes)


def _dim(item):
    return "待量" if item is None else f"{item:g} mm"


def _read_size(job):
    if not job.dims:
        return None,None,None,None
    p=pair_options(job.dims,job.installed)
    fixed=job.dims.get("base","").strip()
    stack=job.dims.get("stack","").strip()
    known=p.chosen is not None and p.chosen.top is not None
    bare=round(float(stack)-float(fixed),3) if fixed and stack else None
    return (p.chosen.height if known else None,float(job.dims["head"]) if known else None,
            bare if known else None,p)


@dataclass(frozen=True, slots=True)
class Refit:
    height: float
    head: float
    stack: float
    changed: int
    top: float
    bottom: float

    def text(self):
        return (f"优先沿用　保持组件总高 {self.stack:g} mm，试架高 {self.height:g}、头顶高 {self.head:g} mm。"
                f"这两项变更 {self.changed} 项，上方余隙 {self.top:g}、板背余隙 {self.bottom:g} mm。")


def retain_plan(a,b):
    """Compare stock and the original hardware without silently reducing cooling height."""
    if not a or not b or not a.dims or not b.dims or a.shell.strip()!=b.shell.strip():
        return None
    h0,d0,_,_=_read_size(a)
    opts=pair_options(b.dims,b.installed).options
    if h0 is None or opts.high is None:
        return None
    old_s,old_b=round(h0*1000),round(d0*1000)
    h,t,stack,p,d,m,e=(um(b.dims[k],FIELDS[k]) for k in
                   ("inner","thickness","stack","leg","head","margin","error"))
    candidates=[]
    for s in {old_s,*(round(x.height*1000) for x in opts.rows)}:
        for head in {old_b,d}:
            top,bottom=h-t-stack-s-e,s-p-head-e
            if min(top,bottom)<m:
                continue
            count=int(s!=old_s)+int(head!=old_b)
            rank=(count,-min(top,bottom),abs(s-old_s),s,head)
            candidates.append((rank,Refit(s/1000,head/1000,stack/1000,count,top/1000,bottom/1000)))
    return min(candidates)[1] if candidates else None


def _headroom(key,old,chosen,values):
    """Change just one part and show the worst surplus relative to the target clearance."""
    margin=um(values["margin"],"预留")
    bottom=round(1000*chosen.bottom)
    top=round(1000*chosen.top)
    old=round(1000*old)
    if key=="height":
        delta=old-round(1000*chosen.height)
        top-=delta
        bottom+=delta
    elif key=="head":
        bottom+=um(values["head"],"头顶")-old
    elif key=="sink":
        top+=um(values["stack"],"组件")-um(values["base"],"固定高度")-old
    if key=="sink" or key=="height" and top<=bottom:
        label,value="上方",top
    else:
        label,value="板背",bottom
    diff=value-margin
    return f"沿用原件，其余按当前输入，相对预留{label}{'差' if diff<0 else '余'} {abs(diff)/1000:.3f} mm。"


def _mechanical(a,b):
    if not a.dims and not b.dims:
        return []
    h1,d1,s1,v1=_read_size(a)
    h2,d2,s2,v2=_read_size(b)
    rows=[]
    for key,title,u,v,note in (
        ("height","支撑总架高",h1,h2,"只核叠高，须复核底座、支柱、垫片与螺纹啮合。"),
        ("head","底面至头顶",d1,d2,"核对螺钉头高及安装面。头径与平面位置另列。"),
        ("sink","裸散热片高度",s1,s2,"仅比高度。底面、接触压力、功耗和温升仍需验证。")):
        if u is None or v is None:
            status="待补量"
            if v2 and not v2.chosen:
                k=v2.options
                note=("当前上下空间矛盾，单换隔套无解。" if k.high is not None and k.low>k.high
                      else "现有架高无可用档位，请核对库存与预留量。")
            elif key=="sink":
                note="补齐两版组件总高和芯片、垫片固定高度，并确认可用架高。"
            else:
                note="两版均需量好高度并确定可用档位。反算上限不能证明旧件可用。"
        else:
            status="沿用" if u==v else "需换件"
            note=_headroom(key,u,v2.chosen,b.dims)+note
        rows.append(Action(key,title,_dim(u),_dim(v),status,note))
    return rows

def _projected(job):
    if not job.plate:
        return {}
    rows=evaluate(job.plate,job.spots,job.offset,job.extra)
    return {s.ref:(s,q) for s,q in zip(job.spots,rows)}


def _gap_label(item):
    if not item:
        return "未指定"
    _,check=item
    return "孔位待核" if check.nearest=="未配对安装孔" else f"{check.gap:+.3f} mm"


def _describe(item):
    if not item:
        return "未指定"
    s,q=item
    value="孔位待核" if q.nearest=="未配对安装孔" else f"{q.nearest}  {q.gap:+.3f} mm"
    return f"Ø{s.d:g}  ·  {value}"


def same_name_notice(left, right):
    """An input ID describes file contents, not the amount or cause of a change."""
    if not left or not right or left is right or left.name.casefold()!=right.name.casefold():
        return ""
    if left.digest and right.digest:
        return "文件同名，输入不同" if left.digest.lower()!=right.digest.lower() else ""
    return "板图同名，请核对版本"


@dataclass(frozen=True, slots=True)
class CentreMove:
    before: Opening
    after: Opening
    dx: float
    dy: float

    def detail(self):
        return f"{self.after.ref} 中心 ΔX {self.dx:+.3f}、ΔY {self.dy:+.3f} mm。"


def centre_comparison(a, b, *, aligned=False):
    """Compare unique pin centres only in a frame explicitly confirmed by the operator."""
    left,right=a.plate,b.plate
    if (not aligned or not left or not right or left is right or
            left.source!=right.source or not a.shell.strip() or a.shell.strip()!=b.shell.strip()):
        return None, {}
    kind={"原生 PCB":"焊盘包络","Gerber":"开窗","演示板":"开窗"}.get(left.source)
    if not kind:
        return None, {}

    def unique(plate):
        found={}
        for m in plate.marks:
            if "." not in m.ref:
                continue
            # A generated window number, hole, or ambiguous test point is not a pin ID.
            if m.ref in found or m.kind!=kind or not re.fullmatch(r"[^.\s]+[.][^.\s]+",m.ref):
                found[m.ref]=None
            else:
                found[m.ref]=m
        return found

    was=unique(left)
    matched=0
    changed={}
    for ref,now in unique(right).items():
        old=was.get(ref)
        if old and now:
            matched+=1
            x,y=now.x-old.x,now.y-old.y
            if max(abs(x),abs(y))>=.001-1e-10:
                changed[ref]=CentreMove(old,now,round(x,3) or 0.,round(y,3) or 0.)
    return matched, changed


def centre_moves(a, b, *, aligned=False):
    """Keep the desktop change map independent from the count used by MCP."""
    return centre_comparison(a, b, aligned=aligned)[1]


def _board_diff(a,b,aligned):
    if not (a.plate or b.plate):
        return []
    left,right=a.plate,b.plate
    both=bool(left and right)
    shared=both and aligned
    reason=("请确认同一坐标原点、方向和装配基准。" if both else "请补齐另一版板图。")
    warn=same_name_notice(left,right)
    moves=centre_moves(a,b,aligned=aligned)
    def title(p):
        if not p:
            return "未读"
        return p.name+(f" [{p.digest[:8]}]" if warn and p.digest else "")
    agree=shared and _ring(left.outline)==_ring(right.outline)
    edge=reason if not shared else "外形投影相符。壳内净空需另核。" if agree else "板框有变化，请对照壳内边界。"
    if warn:
        edge=warn+"。"+edge
    if moves:
        edge+=f"同位号中心变化 {len(moves)} 处，详见导出的中心位移表。"
    items=[Action("edge","板框投影",title(left),title(right),"沿用" if agree else "待补量",edge)]
    agree=shared and bool(left.holes) and _holes(left)==_holes(right)
    count=lambda p:f"{len(p.holes)} 孔" if p else "未读"
    if not shared:
        note=reason
    elif agree:
        note="候选孔的孔心与孔径一致。仍需核对实际用于安装的孔。"
    else:
        note="候选孔未读全或存在差异。核准哪些孔用于定位，不自动判定改壳。"
        added,removed=set(_holes(right))-set(_holes(left)),set(_holes(left))-set(_holes(right))
        for prefix,pts in (("原",removed),("新",added)):
            if pts:
                x,y,d=min(pts)
                note+=f" {prefix}孔 ({x:g}, {y:g}) Ø{d:g} 等 {len(pts)} 处。"
    items.append(Action("holes","候选安装孔",count(left),count(right),"沿用" if agree else "待补量",note))
    was,now=_projected(a),_projected(b)
    if not was and not now:
        items.append(Action("none","壳上支点","未指定","未指定","待补量","请实测紧固件中心和头径。未放支点不能判断避让。"))
    for ref in sorted(set(was)|set(now),key=lambda r:int(r[1:])):
        old,new=was.get(ref),now.get(ref)
        status="待补量"
        if not shared:
            note=reason
        elif not old or not new:
            note="支点仅见于一版。请按相同编号匹配，不能直接视为拆除。"
        else:
            f,q=old
            s,v=new
            if v.pending or q.pending:
                note="相关位置有待核数据。"+"、".join((q.pending+v.pending)[:3])
            elif not v.clear:
                what="投影重叠" if v.gap<0 else "平面预留不足"
                note=f"{what}。复测轴向距离，按已知图形需头径 ≤ {v.limit:.2f} mm 或移位复核。"
                if v.limit<=0:
                    note=f"{what}。仅缩头径不可行，复测轴向距离或另找位置。"
            elif not q.clear or not left.complete or not right.complete or s.mounted!=f.mounted:
                note="原始预检未通过、资料不全或安装方式改变，请补核开窗、焊脚与孔位。"
            elif math.hypot(f.x-s.x,f.y-s.y)>.00001:
                status="需改壳"
                note=f"支点移位 ΔX {s.x-f.x:+.3f}，ΔY {s.y-f.y:+.3f} mm。复核耳片与强度。"
                if s.d!=f.d:
                    note+=" 同时改变头径，报价需含配套件。"
            elif f.d!=s.d:
                status="需换件"
                note="头部外径已变更，请核对规格与锁紧效果。"
            else:
                status="沿用"
                note="已知平面范围满足预留，请补核焊锡与轴向间隙。"
            move=moves.get(v.nearest) or moves.get(q.nearest)
            if move:
                note=move.detail()+note
        attention=bool(shared and new and not new[1].clear)
        clearance=f"净距 {_gap_label(old)}　→　{_gap_label(new)}"
        items.append(Action(ref,ref+" 支点",_describe(old),_describe(new),status,note,attention,clearance))
    return items


def compare(a,b,*,aligned=False):
    if not a.shell.strip() or a.shell.strip()!=b.shell.strip():
        raise ValidationError("两份记录的外壳标识不同。请核对实物后，选择同一个外壳的记录。")
    return _board_diff(a,b,aligned)+_mechanical(a,b)


def tally(rows,quotes):
    """Only explicit line totals in yuan are counted. No zero-value placeholders."""
    allowed={r.key for r in rows if r.action in BILLABLE}
    if set(quotes)-allowed:
        raise ValidationError("清单已变化，请重新核对报价。")
    total=count=0
    for val in quotes.values():
        text=str(val).strip()
        if not text:
            continue
        if not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,2})?",text):
            raise ValidationError("请填该行的合计报价，单位元，非负数且最多两位小数。")
        total+=int(Decimal(text)*100)
        count+=1
    return total if count else None,count,len(allowed)
