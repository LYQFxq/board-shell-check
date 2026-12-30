"""Reconcile trial parts by file content, not by similarly named models."""
from __future__ import annotations

from dataclasses import dataclass
import csv
from hashlib import sha256
import io
import math
from pathlib import Path
import re

from .core import ValidationError
from .input_guard import read_object
from .retro_report import NAMES


@dataclass(frozen=True)
class Kit:
    shell: str
    label: str
    height: float
    files: dict
    edits: int
    bottom: float
    nearest: str
    hot: str
    sink: tuple
    datum: tuple
    origin: str


@dataclass(frozen=True)
class Delta:
    kept_parts: dict
    new_parts: dict
    edits: int
    rows: list

    @property
    def retain(self):
        return sum(self.kept_parts.values())

    @property
    def print_new(self):
        return sum(self.new_parts.values())


def fingerprints(files):
    return {k:sha256(v).hexdigest() for k,v in files.items() if k.endswith(".stl")}


def _kit(report,h,files,origin):
    r=next((r for r in report["rows"] if r["spacer_mm"]==h),None)
    if not r or r["blocked"] or r["decision"] not in ("retain","relieve"):
        raise ValidationError("该档仍有受阻项，请先选一档可试装的方案。")
    base=report["baseline"]
    options=base["options"]
    count=r["seat_count"]
    if (not {"gauge.stl","spacer.stl","mockup.stl"}<=files.keys() or
            (r["edits"] and "cover.stl" not in files) or
            any(key not in NAMES or not re.fullmatch("[a-f0-9]{64}",value) for key,value in files.items())
            or type(count) is not int or not 1<=count<=32 or count!=len(base["board"]["holes"])
            or not re.fullmatch("[a-f0-9]{64}",report["source_sha256"])):
        raise ValidationError("试件清单、原壳标识或隔套数量不完整。请重新导出。")
    for n in (h,r["bottom_mm"],r["edits"],*(options.get("sink_size") or ())):
        if type(n) not in (int,float) or not math.isfinite(n) or abs(n)>1e8:
            raise ValidationError("试件记录有无效数值。")
    if type(r["edits"]) is not int or r["edits"]!=len(r["changes"]):
        raise ValidationError("壳体变更记录不一致。")
    nearest=r.get("worst",{}).get("closest") or r["closest"] or {}
    ref=str(nearest.get("ref","待核"))[:90]
    if nearest.get("margin_mm") is not None:
        ref+=f' {nearest["margin_mm"]:.3f} mm'
    frame=(options["units"],options["part"])
    data={k:(v,count if k=="spacer.stl" else 1) for k,v in files.items()}
    return Kit(report["source_sha256"],str(base["label"])[:130],h,data,r["edits"],r["bottom_mm"],
               ref,str(options.get("hot") or "未指定")[:90],tuple(options.get("sink_size") or ()),frame,origin)


def selected(report,scene):
    return _kit(report,scene["spacer_mm"],scene["part_digests"],"本次计算")


def _read(root,name):
    path=root/name
    if path.is_symlink() or not path.is_file() or path.stat().st_size>24_000_000:
        raise ValidationError(f"{name} 缺失或超出读取范围。请保留整套导出目录。")
    return read_object(path.read_bytes(),"试件对照")


def from_file(path):
    """Read only well-known local files. Do not open paths supplied in a manifest."""
    path=Path(path)
    if not path.is_dir() and path.name.casefold()!="方案对照.json":
        raise ValidationError("请直接选择试件目录中的「方案对照.json」。")
    root=path if path.is_dir() else path.parent
    trial=root/"trial"
    if trial.is_symlink() or trial.resolve().parent!=root.resolve():
        raise ValidationError("试件目录需要和方案保存在一起。")
    try:
        record=_read(root,"方案对照.json")
        table=_read(root,"compare.json")
        parts=_read(trial,"retrofit.json")
        h=record["chosen_mm"]
        expected=next(r for r in record["comparison"]["rows"] if r["spacer_mm"]==h)
        if (table["rows"]!=[expected] or h!=table["selected_mm"] or
                any(record["comparison"][k]!=table[k] for k in ("source_sha256","baseline","air","required_mm")) or
                parts["before"]["source_sha256"]!=table["source_sha256"] or
                parts["seats"]["count"]!=expected["seat_count"] or
                abs(parts["seats"]["height_mm"]-h)>.001 or
                parts["changes"]!=expected["changes"] or
                not re.fullmatch("HS-[0-9a-f]{14}",record["identity"]) or
                record["identity"]!="HS-"+sha256((root/"compare.json").read_bytes()).hexdigest()[:14]):
            raise ValidationError("方案与所选试件不一致，请重新导出完整资料。")
        files={k:v for k,v in parts["files"].items() if k.endswith(".stl")}
        if {entry.name for entry in trial.glob("*.stl")}!=set(files):
            raise ValidationError("STL 试件与记录不一致，请核对完整目录。")
        kit=_kit(table,h,files,record["identity"])
        total=0
        for key,digest in files.items():
            item=trial/key
            if item.is_symlink() or not item.is_file():
                raise ValidationError(f"试件 {key} 缺失。")
            total+=item.stat().st_size
            if total>256_000_000:
                raise ValidationError("待核试件总量超过 256 MB。")
            result=sha256()
            with item.open("rb") as stream:
                while buf:=stream.read(128*1024):
                    result.update(buf)
            if result.hexdigest()!=digest:
                raise ValidationError(f"{key} 已变更，请从原始方案重新导出整套试件。")
        return kit
    except ValidationError:
        raise
    except (KeyError,IndexError,TypeError,ValueError,OverflowError,AttributeError,StopIteration,RecursionError,OSError) as err:
        raise ValidationError("请打开已完整导出的「方案对照.json」，并保留相邻文件。") from err


def diff(a,b):
    if a.shell!=b.shell or a.datum!=b.datum:
        raise ValidationError("两档的上盖模型、分件或单位不同，请选择同一原壳。")
    reuse,needed,rows={},{},[]
    for name in sorted(set(a.files)|set(b.files)):
        former,n=a.files.get(name,(None,0))
        target,m=b.files.get(name,(None,0))
        saved=min(n,m) if former==target else 0
        if saved:
            reuse[name]=saved
        if m>saved:
            needed[name]=m-saved
        state=("本次不用" if not m else "本次新增" if not n else "文件改变" if target!=former else
               "数量变化" if n!=m else "文件相同")
        rows.append((NAMES[name],name,n,m,saved,m-saved,state))
    return Delta(reuse,needed,b.edits,rows)


def kit_line(item):
    dim=" × ".join(f"{s:g}" for s in item.sink)
    return (f"{item.label}　{item.height:g} mm 隔套　底隙 {item.bottom:.3f} mm　"
            f"最近 {item.nearest}　{item.hot} "+(dim+" mm" if dim else "未指定散热片"))


def totals(delta):
    return f"可沿用 {delta.retain} 件　另打 {delta.print_new} 件　当前改壳 {delta.edits} 处"


COLUMNS=("试件","文件","原版","当前","沿用","另打","依据")
NOTE=("假定原版已整套打印。按同名 STL 内容和数量保守计数，文件改变计为另打。"
      "含检具与占位件，不含成品采购。现场计算未含后生成的局部切片，最终以两套导出包复核。")


def export_diff(a,b,parent):
    from .precheck_report import _e,_page,_table,publish
    out=diff(a,b)
    stream=io.StringIO(newline="")
    w=csv.writer(stream)
    w.writerow(COLUMNS)
    w.writerows(out.rows)
    html=(f"<p>原版　{_e(a.origin)}　{_e(kit_line(a))}</p>"
          f"<p>当前　{_e(b.origin)}　{_e(kit_line(b))}</p>"
          f'<p class="summary"><b>{totals(out)}</b></p>'+_table(COLUMNS,out.rows)+
          f'<p>{NOTE}</p><p class="small">原壳标识　{a.shell}</p>'
          '<p>本表只比试件。清单不能代替模型干涉复核、材料强度校核或温升实测。</p>')
    return publish(parent,{"试件复用.html":_page("合榫　试件复用",html),
                           "试件复用.csv":stream.getvalue().encode("utf-8-sig")},"试件复用")
