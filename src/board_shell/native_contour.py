"""Millimetre outside envelope for EasyEDA Pro circular and curved polylines."""
from __future__ import annotations

import math
from .core import ValidationError, _number, validate_outline

ERROR_MM = .02
CURVE_NOTICE = "板框含圆弧，试装按外侧折线近似，单段几何偏差不超过 0.02 mm。请以 EDA 原始轮廓复核孔边和极限间隙。"
BAD = "板框曲线格式不完整。请使用单一闭合 L、ARC、CARC 多段线或整圆，去掉其它图元。"


def _value(raw):
    if isinstance(raw,str):
        raise ValidationError(BAD)
    return _number(raw,"板框数据")


def _pieces(radius, angle):
    if not .005 <= radius <= 1e6:
        raise ValidationError("板框圆弧半径过小或过大，请核实坐标。")
    limit = min(math.pi/12,2*math.acos(radius/(radius+ERROR_MM)))
    return math.ceil(abs(angle)/limit)


def _check_count(n):
    if n > 512:
        raise ValidationError("圆弧轮廓在 0.02 mm 偏差下超过 512 段，请简化板框。")


def circle(src):
    if len(src)!=4:
        raise ValidationError(BAD)
    x,y,r = (_value(v)*.0254 for v in src[1:])
    count = 4*math.ceil(_pieces(r,math.tau)/4)
    _check_count(count)
    outer = r/math.cos(math.pi/count)
    angles = ((2*i+1)*math.pi/count for i in range(count))
    points = [[x+outer*math.cos(t),y+outer*math.sin(t)] for t in angles]
    return validate_outline(points+points[:1])

def _arc(a,b,angle,outer):
    x,y = a
    u,v = b
    turn = math.radians(angle)
    if not .001<=abs(angle)<=359.999 or math.dist(a,b)<1e-7:
        raise ValidationError(BAD)
    h = .5/math.tan(turn/2)
    cx,cy = (x+u)/2-(v-y)*h, (y+v)/2+(u-x)*h
    start = math.atan2(y-cy,x-cx)
    radius = math.hypot(x-cx,y-cy)
    n = max(2,_pieces(radius,turn))
    _check_count(n)
    delta = turn/n
    if outer:
        start += delta/2
        radius /= math.cos(delta/2)
    for i in range(0 if outer else 1,n):
        t = start+i*delta
        yield [cx+radius*math.cos(t),cy+radius*math.sin(t)]
    yield b


def curved(src):
    """ARC/CARC in the CLI payload uses signed degrees, then the endpoint."""
    from .core import _signed_area

    def xy(i):
        if i+1>=len(src):
            raise ValidationError(BAD)
        return [_value(src[i])*.0254,_value(src[i+1])*.0254]

    first = xy(0)
    i=2
    curves=[]
    while i<len(src):
        cmd=src[i]
        i+=1
        if cmd=="L":
            curves.append((xy(i),None))
            i+=2
            while i<len(src) and not isinstance(src[i],str):
                curves.append((xy(i),None))
                i+=2
        elif cmd in ("ARC","CARC") and i+2<len(src):
            curves.append((xy(i+1),_value(src[i])))
            i+=3
        else:
            raise ValidationError(BAD)
        _check_count(len(curves))

    def path(winding):
        points=[first]
        for b,angle in curves:
            if angle is None:
                points.append(b)
            else:
                points.extend(_arc(points[-1],b,angle,winding*angle>0))
            _check_count(len(points)-1)
        return validate_outline(points)

    # Chords on a recess and outside tangents on a convex edge both leave
    # slightly more material. A second simplicity check catches narrow turns.
    wind = _signed_area(path(0))
    result = path(wind)
    if _signed_area(result)*wind<=0:
        raise ValidationError(BAD)
    return result
