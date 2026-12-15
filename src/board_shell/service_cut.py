"""Subtract one axis-aligned rectangular cutter from a closed shell.

Clip a working solid against the cutter, retaining the source triangle id.
Afterwards, substitute only the affected source patches and reverse the caps.
Propagate shared-edge subdivisions to direct neighbours so unrelated regions
are not re-tessellated, and a downstream coupon can be matched independently.
"""
from __future__ import annotations

from .core import ValidationError
from .stl import MAX_TRIANGLES
from .trial_clip import _seal
from .trial_planar import edges
from .trial_output import volume


def _key(a,b):
    return (a,b) if a<b else (b,a)


def _pierce(a,b,k,cut,splits):
    key = _key(a,b)
    if key not in splits:
        a,b = key
        t = (cut-a[k])/(b[k]-a[k])
        splits[key] = tuple(cut if i==k else v+(b[i]-v)*t for i,v in enumerate(a))
    return splits[key]


def _split(active, k, cut, side, edge_splits, retained):
    inside, border = [], set()
    for tri, owner in active:
        d = [side*(p[k]-cut) for p in tri]
        if max(d)<=0:
            if owner is not None:
                retained.append((tri,owner))
            continue
        if min(d)>0:
            inside.append((tri,owner))
            continue
        keep, drop = [], []
        for i,p in enumerate(tri):
            if d[i-1]*d[i]<0:
                hit = _pierce(tri[i-1],p,k,cut,edge_splits)
                keep.append(hit)
                drop.append(hit)
            if d[i]>=0:
                keep.append(p)
            if d[i]<=0:
                drop.append(p)
        for a,b in edges(keep):
            if a[k]==b[k]==cut:
                if (a,b) in border:
                    border.remove((a,b))
                elif (b,a) in border:
                    raise ValidationError("切口出现重边，请调整预留量或工作面。")
                else:
                    border.add((b,a))
        inside.extend(((keep[0],keep[j],keep[j+1]),owner) for j in range(1,len(keep)-1))
        if owner is not None:
            retained.extend(((drop[0],drop[j],drop[j+1]),owner) for j in range(1,len(drop)-1))
    if not inside:
        raise ValidationError("所选开口未切到材料，请先检查通道与方向。")
    if border:
        inside.extend((t,None) for t in _seal(sorted(border),k,side))
    if len(inside)>MAX_TRIANGLES or len(retained)>MAX_TRIANGLES*2:
        raise ValidationError("切割边界过密，请先简化模型。")
    return inside


def _propagate(tri, splits):
    """Insert only edge vertices a neighbouring triangle actually introduced."""
    stack = [tri]
    while stack:
        t = stack.pop()
        for i,(a,b) in enumerate(edges(t)):
            mid = splits.get(_key(a,b))
            if mid is not None:
                if mid in t:
                    raise ValidationError("开口过近于源网格微小特征，请微调窗口。")
                stack.extend([(a,mid,t[i-1]),(mid,b,t[i-1])])
                break
        else:
            yield t


def subtract(triangles, box, k):
    lateral = [i for i in range(3) if i!=k]
    # Early cap diagonals can create a sliver at the next plane. Intersect
    # exactly the same half-spaces in the other order; never move a face.
    try:
        return _subtract(triangles,box,[k]+lateral)
    except ValidationError:
        return _subtract(triangles,box,[k]+lateral[::-1])


def _subtract(triangles, box, order):
    source = [tuple(tuple(p) for p in tri) for tri in triangles]
    active = [(tri,i) for i,tri in enumerate(source)]
    splits,retained = {},[]
    # Isolate the wall on the chosen end of the shell before slicing its outline.
    for axis in order:
        for index,side in ((axis,1),(axis+3,-1)):
            plane = box[index]
            if any((p[axis]-plane)*side<0 for t,_ in active for p in t):
                active = _split(active,axis,plane,side,splits,retained)
    touched = {owner for t,owner in active if owner is not None}
    if not touched:
        raise ValidationError("该方向未接触外壁，不能开窗。")
    cut = [t for t,owner in active]
    caps = [(c,b,a) for (a,b,c),owner in active if owner is None]
    if not caps or volume(cut)<=1e-6:
        raise ValidationError("没有切穿有效实体，请核对尺寸。")
    # Original faces not cut away stay exactly as drawn except along shared edges.
    adjacent = {}
    todo = [_key(a,b) for i in touched for a,b in edges(source[i])]
    while todo:
        edge = todo.pop()
        if edge not in splits or edge in adjacent:
            continue
        a,b = edge
        p = adjacent[edge] = splits[edge]
        todo.extend((_key(a,p),_key(p,b)))
    result = list(caps)
    for i,t in enumerate(source):
        if i not in touched:
            result.extend(_propagate(t,adjacent))
    for t,owner in retained:
        if owner in touched:
            result.extend(_propagate(t,splits))
    if not result or len(result)>MAX_TRIANGLES:
        raise ValidationError("窗口切割结果无效或面数过多，请换较小的开口。")
    return result,cut,caps
