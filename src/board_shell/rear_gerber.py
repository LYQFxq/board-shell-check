"""Read a deliberately narrow, verifiable subset of EasyEDA production archives.

The archive is never extracted. Unknown geometric commands stop this screen.
"""
from __future__ import annotations

from hashlib import sha256
import io
import json
import math
from pathlib import Path, PurePosixPath
import re
import zipfile
import zlib

from .core import ValidationError, validate_outline, _inside_polygon
from .rear_map import Plate, Opening


def _fail(label, text):
    raise ValidationError(f"{label} {text}。请选单块板的毫米制直线板框生产包，或用原生 PCB。")


def _members(z):
    if len(z.infolist())>256:
        _fail("ZIP", "文件数超过 256")
    parts = {}
    folders = set()
    total = 0
    pin_folder=None
    for f in z.infolist():
        if f.is_dir():
            continue
        p = PurePosixPath(f.filename.replace("\\","/").upper())
        key = p.suffix[1:]
        if p.name=="FLYINGPROBETESTING.JSON":
            key="PIN"
            pin_folder=p.parent
        elif key in ("DRL","XLN","EXC"):
            if "NPTH" in p.name:
                key="NPTH"
            elif "PTH" in p.name:
                key="VIA" if "VIA" in p.name else "PTH"
            else:
                _fail("钻孔文件", "无法区分电镀孔和非电镀孔")
        elif key not in ("GBS","GKO"):
            continue
        if key in parts:
            _fail(key, "同类图层重复")
        total += f.file_size
        if f.file_size>8_000_000 or total>18_000_000 or f.flag_bits&1 or f.compress_type not in (0,8):
            _fail(key, "压缩方式、加密或数据量超出支持范围")
        if key!="PIN":
            folders.add(p.parent)
        with z.open(f) as stream:
            data=stream.read(f.file_size+1)
        if len(data)!=f.file_size:
            _fail(key,"长度不符")
        parts[key]=data.decode("utf-8-sig")
    if len(folders)>1:
        _fail("ZIP", "关键图层分属不同文件夹，无法确认是同一块板")
    if pin_folder not in folders:
        parts.pop("PIN",None)
    if "GKO" not in parts:
        _fail("ZIP", "缺少板框 GKO")
    if not any(k in parts for k in ("GBS","NPTH","PTH")):
        _fail("ZIP", "未找到底面阻焊 GBS 或可识别的钻孔 DRL")
    return parts


def _roundrect():
    # Only accept a convex, positive macro with four end circles and the same four corners.
    pts=["$2,$3","$4,$5","0-$2,0-$3","0-$4,0-$5"]
    return "*".join(["AMRoundRect", *["1,1,$1,"+p for p in pts],
                     *[f"20,1,$1,{p},{pts[(i+1)%4]},0" for i,p in enumerate(pts)],
                     "4,1,4,"+",".join(pts+[pts[0]])+",0",""])


def _shape(kind, params, macro):
    if not re.fullmatch(r"[-+]?\d{1,5}(?:\.\d{1,10})?(?:X[-+]?\d{1,5}(?:\.\d{1,10})?){0,4}",params):
        _fail("Gerber", "光圈参数无法识别")
    v=tuple(map(float,params.split("X")))
    if kind=="C" and len(v)==1 and v[0]>0:
        return (v[0]/2,0.,0.)
    if kind in ("R","O") and len(v)==2 and min(v)>0:
        r=0. if kind=="R" else min(v)/2
        return (r,v[0]/2-r,v[1]/2-r)
    if kind=="RoundRect" and macro and len(v)==5:
        d,x,y,a,b=v
        if d>0 and x*y!=0 and ((x==-a and y==b) or (x==a and y==-b)):
            return (d/2,abs(x),abs(y))
    _fail("Gerber","存在未支持的光圈、圆角宏或旋转矩形")


def _attributes(s,layer):
    """Distinguish material polarity (X2) from LPD/LPC image operations."""
    s="".join(s.strip("*%").split()).upper()
    if s.startswith("G04"):
        s=s[3:].removeprefix("#@!")
    if s.startswith("TF.FILEFUNCTION,"):
        fn=s.split(",")[1:]
        if not (fn[:2]==["SOLDERMASK","BOT"] if layer=="GBS" else fn[:1]==["PROFILE"]):
            _fail(layer,"声明的图层用途与文件名不符")
    elif s.startswith("TF.FILEPOLARITY,"):
        if s!=("TF.FILEPOLARITY,NEGATIVE" if layer=="GBS" else "TF.FILEPOLARITY,POSITIVE"):
            _fail(layer,"图层材料极性不符合开窗或正向板框")
    elif s.startswith("LAYER:"):
        if s!=("LAYER:BOTTOMSOLDERMASKLAYER" if layer=="GBS" else "LAYER:BOARDOUTLINELAYER"):
            _fail(layer,"层名与板背预检不符")
    elif s.startswith("SCALE:") and s!="SCALE:100PERCENT,ROTATED:NO,REFLECTED:NO":
        _fail(layer,"板图带有缩放、旋转或镜像")


def _layer(raw,layer):
    rim=layer=="GKO"
    limit=801 if rim else 12000
    apertures={}
    w=scale=pos=selected=None
    metric=macro=ended=False
    points=[]
    cursor=0
    # A percent block is parsed as a whole, including all primitives of a macro.
    token=re.compile(r"\s+|%[^%]*%|[^%*]+\*")
    while cursor<len(raw):
        item=token.match(raw,cursor)
        if not item:
            _fail(layer,"文件分隔异常")
        cursor=item.end()
        s=item.group().strip()
        if not s:
            continue
        if ended:
            _fail(layer,"结束符之后有内容")
        if s.startswith("G04"):
            _attributes(s,layer)
            continue
        if s.startswith("%"):
            p="".join(s[1:-1].split())
            if p.startswith("TF."):
                _attributes(p,layer)
            fmt=re.fullmatch(r"FSLAX([1-6])([2-7])Y\1\2\*",p)
            ad=re.fullmatch(r"ADD(\d{2,5})([A-Za-z]+),([^*]+)\*",p)
            if fmt and scale is None and not points:
                w=sum(map(int,fmt.groups()))
                scale=10**int(fmt[2])
            elif p=="MOMM*" and not metric and not points:
                metric=True
            elif p==_roundrect() and not macro:
                macro=True
            elif ad and ad[1] not in apertures:
                apertures[ad[1]]=_shape(ad[2],ad[3],macro)
            elif p!="LPD*" and not re.fullmatch(r"T[FAOD][^*]*\*",p):
                _fail(layer,"含非绝对毫米格式、负片、变换或未知宏")
            continue
        if s in ("G75*","G74*","G01*","G90*"):
            continue
        if s=="M02*":
            ended=True
            continue
        code=re.fullmatch(r"(?:G54)?D(\d{2,5})\*",s)
        if code and code[1] in apertures:
            selected=apertures[code[1]]
            continue
        match=re.fullmatch(r"(?:G0?1)?(?:X([-+]?\d{1,13}))?(?:Y([-+]?\d{1,13}))?D0?([123])\*",s)
        if not match or not scale or not metric or not selected or not any(match.groups()[:2]):
            _fail(layer,"含弧线、区域、未声明坐标或未知指令")
        x,y,d=match.groups()
        if (not pos and (x is None or y is None)) or any(a and len(a.lstrip("+-"))>w for a in (x,y)):
            _fail(layer,"坐标位数与声明不符")
        xy=tuple(int(a)/scale if a else pos[i] for i,a in enumerate((x,y)))
        if rim:
            if d=="2" and pos==xy:
                continue
            if d!=("1" if points else "2"):
                _fail(layer,"需单一连续板框，不支持内部挖槽或拼板")
            points.append(xy)
        elif d=="3":
            points.append((*xy,*selected))
        else:
            _fail(layer,"只支持独立闪绘开窗，存在描线或复合图元")
        pos=xy
        if len(points)>limit:
            _fail(layer,f"图形数大于 {limit}")
    if cursor!=len(raw) or not ended or not points:
        _fail(layer,"数据为空或缺少结束符")
    return tuple(map(tuple,validate_outline(points)[:-1])) if rim else points


def _drill(data,label):
    if data is None:
        return []
    tools={}
    unit=absolute=ended=header=False
    d=None
    out=[]
    for line in data.splitlines():
        s=line.strip().upper()
        if s.startswith(";TYPE=") and s!=(";TYPE=NON_PLATED" if label=="NPTH" else ";TYPE=PLATED"):
            _fail(label,"文件名与电镀类型矛盾")
        if not s or s.startswith(";"):
            continue
        if ended:
            _fail(label,"结束符之后有指令")
        tool=re.fullmatch(r"T(\d{1,4})(?:C(\d{1,5}(?:\.\d{1,9})?))?",s)
        xy=re.fullmatch(r"X([+-]?\d{1,5}\.\d{1,9})Y([+-]?\d{1,5}\.\d{1,9})",s)
        if s=="M48" and not header:
            header=True
        elif re.fullmatch(r"METRIC(?:,[LT]Z)?(?:,0{1,6}\.0{1,8})?",s):
            unit=True
        elif s in ("%","G05"):
            continue
        elif s=="G90":
            absolute=True
        elif s=="M30":
            ended=True
        elif tool and tool[2] and float(tool[2])>0 and tool[1] not in tools:
            tools[tool[1]]=float(tool[2])
        elif tool and not tool[2] and tool[1] in tools:
            d=tools[tool[1]]
        elif xy and header and d and unit and absolute:
            out.append((float(xy[1]),float(xy[2]),d))
        else:
            _fail(label,"仅支持绝对毫米、小数坐标、圆形通孔")
        if len(out)>20000:
            _fail(label,"钻孔超过 20000 处")
    if not ended or not unit or not header:
        _fail(label,"缺少完整的钻孔头或结束符")
    return out

def _key(x,y):
    return math.floor(x*250), math.floor(y*250)


def _lookup(values,x,y):
    i,j=_key(x,y)
    for a in range(i-1,i+2):
        for b in range(j-1,j+2):
            for px,py,v in values.get((a,b),()):
                if math.hypot(px-x,py-y)<=.002:
                    yield v


def _index(items):
    values={}
    for x,y,v in items:
        bucket=values.setdefault(_key(x,y),[])
        if len(bucket)>=32:
            _fail("板图","同一位置叠加了过多图元")
        bucket.append((x,y,v))
    return values


def _labels(raw):
    try:
        data=json.loads(raw)
        unit={"mil":.0254,"mm":1}[data["lengthUnit"].lower()]
        table=data["pins"]
        x,y,n=(table["fields"].index(k) for k in ("PIN_X","PIN_Y","PIN_NAME"))
        names=set()
        for row in table["rows"]:
            ref=".".join(str(row[n]).rsplit("_",1))
            if ref and len(ref)<=64 and ref.isprintable():
                names.add((float(row[x])*unit,float(row[y])*unit,ref))
        return _index(names)
    except (KeyError,TypeError,IndexError,ValueError,OverflowError,AttributeError,RecursionError):
        return {}


def _geometry(parts):
    rim=_layer(parts["GKO"],"GKO")
    mask=_layer(parts["GBS"],"GBS") if "GBS" in parts else []
    holes=_drill(parts.get("NPTH"),"NPTH")
    plated=_drill(parts.get("PTH"),"PTH")
    via=_drill(parts.get("VIA"),"VIA")
    if (len(holes)+len(plated)+len(mask)+len(via))*len(rim)>2_000_000 or len(holes)>500:
        _fail("板图","图形组合超过预检上限")
    for x,y,d in [*holes,*plated,*via]:
        if not _inside_polygon((x,y),rim):
            _fail("钻孔","有孔心位于板外，请核对原点或半孔工艺")
    labels=_labels(parts.get("PIN",""))
    notes=[]
    if not labels:
        notes.append("缺少可配对的飞针位号，开窗与钻孔按文件顺序编号。")
    certain=True
    for key,msg in (("GBS","仅看钻孔，不能代替板背阻焊开窗"),
                    ("NPTH","不能确定独立安装孔"),
                    ("PTH","未核对电镀通孔")):
        if key not in parts:
            notes.append(f"缺 {key}，{msg}。")
            certain=False
    def name(x,y,fallback):
        ids=set(_lookup(labels,x,y))
        return ids.pop() if len(ids)==1 else fallback
    mapped=_index((x,y,i) for i,(x,y,_) in enumerate(holes,1))
    obstacles=[]
    for i,(x,y,r,u,v) in enumerate(mask,1):
        if not _inside_polygon((x,y),rim):
            _fail("GBS","开窗中心在板框外，需核对图层原点或板边特殊工艺")
        np=next(_lookup(mapped,x,y),None)
        kind="孔口" if np is not None else "开窗"
        ref=f"孔 {np} 开窗" if np is not None else name(x,y,f"开窗 {i}")
        obstacles.append(Opening(ref,x,y,r,u,v,kind))
    apertures=_index((p.x,p.y,p) for p in obstacles)
    tented=_index(via)
    hidden=0
    for i,(x,y,d) in enumerate(plated,1):
        if any(-p.distance(x,y)>=d/2 for p in _lookup(apertures,x,y)):
            continue
        if mask and any(abs(d-dv)<.002 for dv in _lookup(tented,x,y)):
            continue
        kind="待核孔" if mask else "钻孔"
        obstacles.append(Opening(name(x,y,f"{kind} {i}"),x,y,d/2,kind=kind))
        hidden+=1
    if hidden and mask:
        notes.append(f"{hidden} 处钻孔缺独立开窗或过孔标注，单列待核，不推定为焊脚。")
        certain=False
    if not mask and not holes and not plated:
        _fail("ZIP","没有有效孔位和开窗数据")
    notes.append("开窗与孔位按正面俯视投影。未计焊锡、底面器件实体或轴向间隙。")
    return rim,tuple(holes),tuple(obstacles),tuple(notes),certain


def read_archive(path):
    path=Path(path)
    try:
        with path.open("rb") as f:
            data=f.read(64_000_001)
        if len(data)>64_000_000:
            _fail("ZIP","压缩包超过 64 MB")
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            parts=_members(z)
        rim,holes,marks,notes,complete=_geometry(parts)
    except ValidationError:
        raise
    except (OSError,zipfile.BadZipFile,RuntimeError,zlib.error,ValueError,EOFError,NotImplementedError) as e:
        raise ValidationError("无法读取生产包，请核对 ZIP 完整性、字符编码和文件权限。") from e
    return Plate(path.name,rim,holes,marks,notes,"Gerber",sha256(data).hexdigest(),complete)
