"""Planar, rectangular, open-top tray and a two-datum front-wall coupon.

The STL is the measurement source. Never guess unsupported ribs, rounds or
chamfers: require the complete oriented planar boundary to survive rebuilding.
Dimensions in this family are on a 0.001 mm grid; STL coordinates are float32.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from itertools import product
import math
from pathlib import Path
import struct

from .core import ValidationError, _rectangle
from .stl import read_stl, slice_stl

GRID_EPS = 0.00002
SEGMENTS = 64


def _mm(value):
    n = round(value, 3)
    if not math.isfinite(n) or abs(value-n) > GRID_EPS:
        raise ValidationError("壳体尺寸无法可靠还原到 0.001 mm 网格，请核对源单位或原始尺寸。")
    return n


@dataclass(frozen=True)
class Tray:
    base: tuple
    inside: tuple
    floor: float
    wall: float
    height: float
    window: tuple
    holes: tuple
    diameter: float

    def __post_init__(self):
        x, y, X, Y = self.base
        l, f, r, back = self.inside
        u, z, v, Z = self.window
        t = self.wall
        if not (t > 0 and self.floor > 0 and self.diameter > 0 and
                x <= l-t+1e-8 < l < u < v < r < r+t <= X+1e-8 and
                y <= f-t+1e-8 < f < back < back+t <= Y+1e-8 and 0 < z < Z < self.height):
            raise ValidationError("底面、内腔、壁厚或前窗的几何关系不成立。")
        if len(self.holes) != 4:
            raise ValidationError("需要四个已定位的安装孔。")
        fl, fr, bl, br = self.holes
        pad = self.diameter / 2 + .5
        if not (fl[0] == bl[0] and fr[0] == br[0] and fl[1] == fr[1] and bl[1] == br[1] and
                l+pad < fl[0] < fr[0]-2*pad and fr[0] < r-pad and
                f+pad < fl[1] < bl[1]-2*pad and bl[1] < back-pad):
            raise ValidationError("当前直壁壳需要矩形四孔阵列，孔边与壁面须有独立留边。")


def _quad(tris, a, b, c, d):
    tris.extend([(a, b, c), (a, c, d)])


def _cell_faces(out, index, axes, filled, hole):
    """Emit outward faces only. Neighbours share the same vertex lattice."""
    for dim in range(3):
        if hole and dim == 2:
            continue
        for direction in (-1, 1):
            adjacent = list(index)
            adjacent[dim] += direction
            if tuple(adjacent) in filled:
                continue
            corners = []
            for i, j in ((0,0),(1,0),(1,1),(0,1)):
                p = list(index)
                p[dim] += int(direction > 0)
                p[(dim+1)%3] += i
                p[(dim+2)%3] += j
                corners.append(tuple(axis[k] for axis,k in zip(axes,p)))
            _quad(out, *(corners if direction > 0 else corners[::-1]))


def _ring(out, xy, radius, pad, levels, xs, ys):
    """Cut a regular polygon through the floor. Retain every split on the outer rim."""
    x, y = xy
    circle = [(x+radius*math.cos(2*math.pi*i/SEGMENTS), y+radius*math.sin(2*math.pi*i/SEGMENTS))
              for i in range(SEGMENTS)]
    for i,a in enumerate(circle):
        b = circle[(i+1) % SEGMENTS]
        _quad(out, (*b,levels[0]), (*a,levels[0]), (*a,levels[1]), (*b,levels[1]))
    square = [(x+pad,y+pad),(x-pad,y+pad),(x-pad,y-pad),(x+pad,y-pad)]
    faces = []
    n = SEGMENTS // 4
    for k,a in enumerate(square):
        b = square[(k+1) % 4]
        for i in range(k*n,(k+1)*n):
            faces.append((a,circle[(i+1)%SEGMENTS],circle[i]))
        d = k%2
        splits = [q for q in (xs,ys)[d] if min(a[d],b[d]) < q < max(a[d],b[d])]
        points = [a] + [(q,a[1]) if d==0 else (a[0],q)
                        for q in sorted(splits,reverse=(b[d]<a[d]))] + [b]
        for p,q in zip(points,points[1:]):
            faces.append((p,q,circle[((k+1)*n)%SEGMENTS]))
    for tri in faces:
        out.append(tuple((*p,levels[1]) for p in tri))
        out.append(tuple((*p,levels[0]) for p in reversed(tri)))


def _surface(model, coupon=None):
    x, y, X, Y = model.base if coupon is None else coupon
    l, f, r, back = model.inside
    u, z, v, Z = model.window
    t = model.wall
    holes = model.holes if coupon is None else model.holes[:2]
    radius = model.diameter / 2
    pad = radius + .5
    xs = {x,X,u,v}
    ys = {y,Y,f-t,f}
    if coupon is None:
        xs.update((l-t,l,r,r+t))
        ys.update((back,back+t))
    for a,b in holes:
        xs.update((a-pad,a+pad))
        ys.update((b-pad,b+pad))
    axes = [sorted(xs),sorted(ys),[-model.floor,0.,z,Z,model.height]]
    for axis in axes:
        if any(q-p < 0.0001 for p,q in zip(axis, axis[1:])):
            raise ValidationError("几何分界过近，不能稳定生成封闭 STL。请核对孔边与开口。")
    filled, cut = set(), set()
    for cell in product(*(range(len(axis)-1) for axis in axes)):
        i,j,k = [(ax[n]+ax[n+1])/2 for n,ax in zip(cell, axes)]
        if k < 0:
            filled.add(cell)
            if any(abs(i-a)<pad and abs(j-b)<pad for a,b in holes):
                cut.add(cell)
        elif f-t < j < f and (coupon is not None or l-t < i < r+t):
            if not (u < i < v and z < k < Z):
                filled.add(cell)
        elif coupon is None and ((back < j < back+t and l-t < i < r+t) or
                                    (f < j < back and (l-t < i < l or r < i < r+t))):
            filled.add(cell)
    out = []
    for cell in sorted(filled):
        _cell_faces(out,cell,axes,filled,cell in cut)
    for h in holes:
        _ring(out,h,radius,pad,axes[2][:2],axes[0],axes[1])
    return out


def _normal(tri):
    a,b,c = tri
    p,q,r = b[0]-a[0],b[1]-a[1],b[2]-a[2]
    u,v,w = c[0]-a[0],c[1]-a[1],c[2]-a[2]
    x,y,z = q*w-r*v,r*u-p*w,p*v-q*u
    length = math.hypot(x,y,z)
    if not length:
        raise ValidationError("几何产生了退化面，无法导出试件。")
    return x/length,y/length,z/length


def _binary(triangles, origin=(0.,0.,0.)):
    data = bytearray(struct.pack("<80sI",b"BoardShell  |  millimetres  |  unpowered fit study", len(triangles)))
    x,y,z = origin
    pack = struct.Struct("<12fH").pack
    for tri in triangles:
        a,b,c = tri
        nx,ny,nz = _normal(tri)
        data.extend(pack(nx,ny,nz,a[0]-x,a[1]-y,a[2]-z,b[0]-x,b[1]-y,b[2]-z,
                         c[0]-x,c[1]-y,c[2]-z,0))
    return bytes(data)


def stl_bytes(model):
    return _binary(_surface(model))


def _clean(path):
    mesh = read_stl(Path(path), "mm")
    q = mesh["quality"]
    if q["status"] != "topology-clean" or q["connected_surface_shells"] != 1:
        raise ValidationError("本次需要单个闭合且方向一致的壳体，请检查破面或多壳。")
    return mesh


def _inner(section, label):
    loops = section["unsupported_features"]
    if len(loops)!=1 or section["holes"] or len(section["areas"]) != 1:
        raise ValidationError(label+"应为一个矩形内环。请核对壳体方向或额外开孔。")
    return _rectangle(loops[0]["points"])[1]


def _front(mesh, y):
    # On a Y section the native coordinates are (Z,X). Expose (X,Z).
    z, u, Z, v = _inner(slice_stl(mesh,"y",y), "前窗")
    return (u,z,v,Z)


def _boundary(tris):
    """Cancel internal edges per oriented plane. Extra features must not disappear on rebuild."""
    planes = defaultdict(Counter)
    inclined = Counter()
    for tri in tris:
        pts = [tuple(round(x,5) for x in p) for p in tri]
        d = next((k for k in range(3) if len({p[k] for p in pts})==1),None)
        if d is None:
            # The only oblique surfaces supported here are the vertical polygonal hole faces.
            if len({p[:2] for p in pts}) != 2:
                raise ValidationError("存在未支持的斜面、倒角或台阶，不能无损重建局部试件。")
            key = tuple(sorted({p[:2] for p in pts}))
            edges = inclined
        else:
            key = (d,pts[0][d],_normal(pts)[d]>0)
            edges = planes[key]
        for p,q in zip(pts,pts[1:]+pts[:1]):
            if edges[(key,q,p)]:
                edges[(key,q,p)] -= 1
            else:
                edges[(key,p,q)] += 1
    # For axis-parallel edges a contiguous split has the same two end points.
    result = Counter({k:n for k,n in inclined.items() if n})
    for counts in planes.values():
        for (plane,p,q),n in counts.items():
            if not n:
                continue
            axis = [i for i in range(3) if p[i]!=q[i]]
            if len(axis) == 1:
                result[(plane,axis[0],p)] += n
                result[(plane,axis[0],q)] -= n
            else:
                result[(plane,p,q)] += n
    return {k:v for k,v in result.items() if v}


def _decoded(binary):
    return [[row[3:6], row[6:9], row[9:12]] for row in struct.iter_unpack("<12fH",binary[84:])]


def read_tray(path):
    """Infer a planar rectilinear shell from its actual sections, then prove coverage."""
    mesh = _clean(path)
    x,y,low = mesh["bounds_mm"]["min"]
    X,Y,high = mesh["bounds_mm"]["max"]
    if low >= 0 or high <= 0:
        raise ValidationError("请以底板上表面为 Z=0，壳体向上，前窗朝 -Y。")
    floor = slice_stl(mesh,"z",low/2)
    if len(floor["holes"])!=4 or floor["unsupported_features"] or len(floor["areas"])!=1:
        raise ValidationError("底板应有一个矩形外圈和四个独立圆孔。")
    base = tuple(map(_mm,_rectangle(floor["areas"][0]["points"])[1]))
    band = slice_stl(mesh,"z",high/32)
    inner = tuple(map(_mm,_inner(band,"内腔")))
    outer = _rectangle(band["areas"][0]["points"])[1]
    wall = _mm(inner[1]-outer[1])
    opening = tuple(map(_mm,_front(mesh,inner[1]-wall/2)))
    holes = tuple((_mm(h["x"]),_mm(h["y"])) for h in floor["holes"])
    diameter = _mm(floor["holes"][0]["diameter"])
    if any(h["quality"]!="fine" or _mm(h["diameter"]) != diameter for h in floor["holes"]):
        raise ValidationError("四个定位孔应同径，并满足截面精度。")
    model = Tray(base,inner,_mm(-low),wall,_mm(high),opening,holes,diameter)
    if _boundary(mesh["triangles_mm"]) != _boundary(_decoded(stl_bytes(model))):
        raise ValidationError("直壁重建与实际 STL 面边界不同，保留原件。请使用等厚四壁、单前窗、四个 64 段直孔的模型。")
    # The raw stock outline is deliberately not the allowed PCB rectangle.
    floor["areas"][0].update(layer="INNER_WALL_LIMIT", points=band["unsupported_features"][0]["points"])
    floor["mesh_metadata"].update(scope="floor-holes-and-inner-wall-section",wall_level_mm=high/32)
    return model, floor


def _crop(tray):
    """Intersect this supported family with a rectangular front strip, retaining both datums."""
    a,b = tray.holes[:2]
    size = max(5., tray.diameter/2+1.)
    l,f,r,back = tray.inside
    left = max(l, min(a[0]-size, tray.window[0]-2))
    right = min(r, max(b[0]+size, tray.window[2]+2))
    rear = min(back, a[1]+max(6., size))
    if rear >= tray.holes[2][1]-tray.diameter/2 or rear <= a[1]+tray.diameter/2+.5:
        raise ValidationError("前排两孔无法截出独立且完整的定位基准，请重新选取试件。")
    return left,f-tray.wall,right,rear


def coupon_bytes(tray):
    """Produce one L-profile in print coordinates with flat base on Z = 0."""
    bounds = _crop(tray)
    offset = (bounds[0],bounds[1],-tray.floor)
    return _binary(_surface(tray,bounds),offset),offset


def volume_mm3(path):
    """Signed tetrahedron sum for a re-opened member of the verified family."""
    def six_times(face):
        (ax,ay,az),(bx,by,bz),(cx,cy,cz) = face
        return ax*(by*cz-bz*cy)+ay*(bz*cx-bx*cz)+az*(bx*cy-by*cx)
    value = math.fsum(map(six_times,_clean(path)["triangles_mm"]))/6
    if not math.isfinite(value) or value <= 0:
        raise ValidationError("网格体积异常，请检查面朝向。")
    return value


def inspect_coupon(path, tray):
    """Measure the local file back in the common frame, independent of triangle order."""
    mesh = _clean(path)
    blank, origin = coupon_bytes(tray)
    if _boundary(mesh["triangles_mm"]) != _boundary(_decoded(blank)):
        raise ValidationError("试件与所选壳体的裁剪范围不符。")
    size = mesh["bounds_mm"]["max"]
    wall = slice_stl(mesh,"z",tray.floor+tray.height/32)
    if wall["holes"] or wall["unsupported_features"] or len(wall["areas"])!=1:
        raise ValidationError("试件前壁下部不是连续矩形。")
    edge = _rectangle(wall["areas"][0]["points"])[1]
    thickness = edge[3]-edge[1]
    floor = slice_stl(mesh,"z",tray.floor/2)
    if len(floor["holes"])!=2 or floor["unsupported_features"] or len(floor["areas"])!=1:
        raise ValidationError("试件缺少完整的两个前排定位孔。")
    # The flat tail end is outside the hole rims. Its top face gives the floor thickness.
    tail = slice_stl(mesh,"y",size[1]-.125)
    foot = _rectangle(tail["areas"][0]["points"])[1]
    base = foot[2]-foot[0]
    front = _front(mesh,(edge[1]+edge[3])/2)
    measured = [v+shift for v,shift in zip(front,(origin[0],origin[2])*2)]
    holes = [[h["x"]+origin[0],h["y"]+origin[1]] for h in floor["holes"]]
    deviations = [abs(u-v) for u,v in zip(measured,tray.window)]
    deviations.extend([abs(base-tray.floor),abs(thickness-tray.wall)])
    for actual,target,h in zip(holes,tray.holes[:2],floor["holes"]):
        deviations.extend([math.dist(actual,target),abs(h["diameter"]-tray.diameter)])
        if h["quality"]!="fine":
            raise ValidationError("试件圆孔截面精度不足。")
    if max(deviations)>GRID_EPS:
        raise ValidationError("试件回读的尺寸误差超过 STL 数字回读上限。")
    return {"origin_mm":list(origin),"measured_window_mm":measured,
            "datum_holes_mm":[list(map(_mm,p)) for p in holes],
            "measured_datum_holes_mm":holes,"diameters_mm":[h["diameter"] for h in floor["holes"]],
            "print_size_mm":[_mm(v) for v in size],"wall_mm":_mm(thickness),"floor_mm":_mm(base),
            "max_deviation_mm":max(deviations),"readback_tolerance_mm":GRID_EPS,
            "source_sha256":mesh["source_sha256"],"quality":mesh["quality"],
            "scope":"仅为数字网格回读。孔径为截面拟合值，未验证实际打印尺寸或工艺公差。"}
