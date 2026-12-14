"""Orthographic inspection. Only an explicit zoom or viewport resize changes scale."""
import math


def frame(box, width, height, padding, zoom=1.):
    """Fit the unrotated bounding sphere once for all orientations."""
    middle=tuple((a+b)/2 for a,b in zip(box,box[3:]))
    diameter=max(1e-9,math.dist(box[:3],box[3:]))
    return middle, max(1,min(width,height)-2*padding)/diameter*zoom


def zoom_step(current, delta):
    if not delta:
        return current
    return min(4.,max(.4,current*(1.2 if delta>0 else 1/1.2)))


def orbit_angles(yaw,pitch,dx,dy,*,sense=1,sensitivity=.45,slop=3):
    """Ignore hand tremor perpendicular to a single-axis drag."""
    if abs(dy)<=slop and abs(dx)>slop:
        dy=0
    if abs(dx)<=slop and abs(dy)>slop:
        dx=0
    return (yaw+sense*dx*sensitivity)%360, min(90,max(-90,pitch+dy*sensitivity))
