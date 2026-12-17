"""Place rigid patterns in six right-angled planes and check shared 3D occupancy."""
from math import hypot
from .core import ValidationError
from .module_library import pattern, fields, vec, val, ident, distance2, box2
from .layout_scene import manual_scene, review_scene

# U, V, depth axis, positive direction towards the inside. All DXFs use positive assembly axes.
AXES={"top":(0,1,2,-1),"bottom":(0,1,2,1),"front":(0,2,1,1),
      "back":(0,2,1,-1),"left":(1,2,0,1),"right":(1,2,0,-1)}
FACES={"top":"顶盖","bottom":"底板","front":"前板","back":"后板","left":"左板","right":"右板"}
TURNS=(0,90,180,270)
EPS=1e-7
LABELS={"overlap":"占位干涉","gap":"净距不足","outside":"超出内腔","wall":"贴边不足",
        "web":"孔窗留边不足","reserved":"侵入原孔窗","region":"超出指定中心范围"}


def projection(box,face):
    i,j,_,_=AXES[face]
    return [box[i],box[j],box[i+3],box[j+3]]


def plane(face):
    return "".join("XYZ"[a] for a in AXES[face][:2])


def rotate(x,y,turn):
    return ((x,y),(-y,x),(-x,-y),(y,-x))[turn//90]


def normal(row):
    fields(row,("id","part","uv","face","turn","locked","region","rotate"))
    key,part=ident(row.get("id")),ident(row.get("part"))
    a=row.get("turn",0)
    face=row.get("face")
    if not isinstance(face,str) or face not in FACES or type(a)!=int or a not in TURNS:
        raise ValidationError(f"{key} 的安装面或转角无效，仅支持正交转角。")
    lock=row.get("locked",False)
    spin=row.get("rotate",False)
    if type(lock)!=bool or type(spin)!=bool:
        raise ValidationError("请明确是否锁定和允许自动旋转。")
    out=dict(id=key,part=part,uv=vec(row.get("uv"),2,"元件中心"),face=face,turn=a,locked=lock,rotate=spin)
    if "region" in row:
        l,b,r,t=vec(row["region"],4,"中心范围")
        if l>r or b>t:
            raise ValidationError("中心范围的起点不能大于终点。")
        out["region"]=[l,b,r,t]
    return out


def _check_clip(scene,part,row):
    """A clip attaches to the enclosure. Verify the same world position on every path."""
    clip=part.get("fixed_clip")
    if not clip:
        return
    msg=f'{row["id"]} 已连接机壳固定线夹。请保留原位置和方向，或从走线试验重新导出。'
    if (not row["locked"] or row["rotate"] or (row["face"],row["turn"])!=(clip["face"],clip["turn"])):
        raise ValidationError(msg)
    i,j,k,direction=AXES[row["face"]]
    xyz=clip["xyz"]
    a,b,z=clip["local"]
    x,y=rotate(a,b,row["turn"])
    u,v=row["uv"]
    pos=[0.,0.,0.]
    pos[i],pos[j],pos[k]=u+x,v+y,scene["box"][k+(3 if direction<0 else 0)]+direction*z
    if any(abs(p-q)>EPS for p,q in zip(pos,xyz)):
        raise ValidationError(msg)
    if "trace" in clip:
        points=clip["trace"]
        for n,box in enumerate(member(scene,part,row)["service"]):
            if any(not box[d]-EPS<=point[d]<=box[d+3]+EPS
                   for point in points[n:n+2] for d in range(3)):
                raise ValidationError("走线中心线与该段占位不一致，请从走线试验重新导出。")


def setup(scene,library,placements,rules=None):
    if not isinstance(placements,list) or not 1<=len(placements)<=48:
        raise ValidationError("请放置 1 至 48 个元件。")
    rules={} if rules is None else rules
    fields(rules,("gap","wall","web"))
    settings={k:val(rules.get(k,d),n,lo,100) for k,d,lo,n in (
        ("gap",max(1.,scene["gap_floor"]),scene["gap_floor"],"装配净距"),
        ("wall",.25,0,"侧壁预留"),("web",1.,.01,"孔窗留边"))}
    rows=[normal(p) for p in placements]
    if len(set(p["id"].upper() for p in rows))!=len(rows):
        raise ValidationError("布置编号重复，请为每个位置指定唯一编号。")
    parts={}
    for p in rows:
        key=p["part"]
        if key not in library or not isinstance(library[key],dict) or library[key].get("id")!=key:
            raise ValidationError(f"元件库缺少 {key}，请先导入对应元件。")
        if key not in parts:
            parts[key]=pattern(library[key])
        _check_clip(scene,parts[key],p)
    return parts,rows,settings


def member(scene,part,row):
    u,v=row["uv"]
    a,face=row["turn"],row["face"]
    i,j,k,direction=AXES[face]
    offset=scene["box"][k+(3 if direction<0 else 0)]
    def point(x,y):
        p,q=rotate(x,y,a)
        return [u+p,v+q]
    def volume(b):
        x,y=point(*b[:2])
        X,Y=point(*b[3:5])
        z,Z=offset+direction*b[2],offset+direction*b[5]
        box=[0.]*6
        box[i],box[j],box[k]=min(x,X),min(y,Y),min(z,Z)
        box[i+3],box[j+3],box[k+3]=max(x,X),max(y,Y),max(z,Z)
        return box
    def shape(h):
        return point(*h[:2])+(h[2:][::-1] if a%180 else h[2:])
    w,h,d=part["size"]
    return dict(row,box=volume([-w/2,-h/2,0,w/2,h/2,d]),holes=[shape(h) for h in part["holes"]],
                cuts=[shape(h) for h in part["cuts"]],service=[volume(b) for b in part["service"]])


def separation(a,b,disk=None,rim=None):
    """Exact product distance for orthogonal boxes and vertical cylinders. Negative means overlap."""
    x,y,z,X,Y,Z=a
    l,f,d,r,B,D=b
    if rim:
        from .obstacles import _rectangle_polygon
        from .footprint import intersection
        overlaps,xy=_rectangle_polygon([(x,y),(X,y),(X,Y),(x,Y)],rim)
        if overlaps:
            _,p=intersection(rim,a)
            if p:
                xy=-min(p[2]-p[0],p[3]-p[1])
    elif disk:
        u,v,diam=disk
        dx,dy=max(x-u,u-X),max(y-v,v-Y)
        xy=hypot(max(dx,0),max(dy,0))+min(max(dx,dy),0)-diam*.5
    else:
        dx,dy=max(x-r,l-X),max(y-B,f-Y)
        xy=hypot(max(dx,0),max(dy,0))+min(max(dx,dy),0)
    dz=max(z-D,d-Z)
    gap=hypot(max(xy,0),max(dz,0))+min(max(xy,dz),0)
    return gap,xy,dz


def solids(m):
    yield m["id"],m["box"]
    for i,box in enumerate(m["service"],1):
        yield f'{m["id"]}/S{i}',box


def shapes(m):
    for group,prefix in (("holes","H"),("cuts","W")):
        for i,shape in enumerate(m[group],1):
            yield f'{m["id"]}/{prefix}{i}',shape


def inspect_one(scene,m,others,rules,quick=False):
    """Return issues and worst reserve. Early exit is used only to reject infeasible candidates."""
    issues=[]
    face=m["face"]
    outer=scene["box"]
    i,j,k,sign=AXES[face]
    best=None
    def record(tag,name,code,current,limit,board="",xy=None,dz=None):
        nonlocal best
        remaining=current-limit
        bad=remaining < -EPS
        if bad or best is None or remaining<best["reserve"]:
            item=dict(part=m["id"],feature=tag,against=name,board=board,code=code,
                      actual=current,required=limit,reserve=remaining,xy=xy,dz=dz)
            if bad:
                issues.append(item)
            if best is None or remaining<best["reserve"]:
                best=item
        return quick and bad
    if "region" in m:
        u,v=m["uv"]
        x,y,X,Y=m["region"]
        if min(u-x,v-y,X-u,Y-v)<-EPS:
            if record(m["id"],"UV","region",min(u-x,v-y,X-u,Y-v),0.):
                return issues,best
    for name,a in solids(m):
        side=min(a[i]-outer[i],a[j]-outer[j],outer[i+3]-a[i+3],outer[j+3]-a[j+3])
        deep=a[k]-outer[k] if sign<0 else outer[k+3]-a[k+3]
        for tag,dist,req in (("侧壁",side,rules["wall"]),("对面",deep,rules["gap"])):
            if record(name,tag,"outside" if dist < -EPS else "wall",dist,req):
                return issues,best
        for t in scene["fixed"]:
            gap,xy,dz=separation(a,t["box"],t.get("disk"),t.get("outline_mm"))
            if record(name,t["ref"],"overlap" if gap < -EPS else "gap",gap,max(rules["gap"],t["gap"]),
                      t["board"],xy,dz):
                return issues,best
        for other in others:
            for target,b in solids(other):
                gap,xy,dz=separation(a,b)
                if record(name,target,"overlap" if gap < -EPS else "gap",gap,rules["gap"],"",xy,dz):
                    return issues,best
    x,y,X,Y=projection(outer,face)
    done=[]
    for name,s in shapes(m):
        l,b,r,t=box2(s)
        if record(name,"孔边","web",min(l-x,b-y,X-r,Y-t),rules["web"]):
            return issues,best
        for target,h in done:
            if record(name,target,"web",distance2(s,h),rules["web"]):
                return issues,best
        done.append((name,s))
        for f in scene["protected"]:
            if f["face"]==face and record(name,f["ref"],"reserved",distance2(s,f["shape"]),rules["web"]):
                return issues,best
        for other in others:
            if other["face"]==face:
                for target,h in shapes(other):
                    if record(name,target,"web",distance2(s,h),rules["web"]):
                        return issues,best
    return issues,best


def check(scene,library,placements,rules=None):
    parts,rows,settings=setup(scene,library,placements,rules)
    members=[]
    issues=[]
    closest=[]
    for p in rows:
        m=member(scene,parts[p["part"]],p)
        problems,worst=inspect_one(scene,m,members,settings)
        issues.extend(problems)
        closest.append(worst)
        members.append(m)
    # Report each collision once, but a later part can constrain an earlier one too.
    for i,m in enumerate(members[:-1]):
        _,later=inspect_one(scene,m,members[i+1:],settings)
        if later["reserve"]<closest[i]["reserve"]:
            closest[i]=later
    return dict(passed=not issues,rules=settings,placements=rows,members=members,issues=issues,
                closest=closest,reserve=min(c["reserve"] for c in closest))
