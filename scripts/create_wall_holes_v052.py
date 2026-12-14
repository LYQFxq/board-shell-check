"""Reproducible validation part: a second original front plate, no PCB association."""
from pathlib import Path
import math
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from board_shell.stl import read_stl
from board_shell.tray import _binary
from board_shell.trial_planar import edges, triangulate


def sample():
    mesh=read_stl(ROOT/"samples/cohousing/front-tray.stl","mm")
    ts=[tuple(tuple(p) for p in tri) for tri in mesh["triangles_mm"]]
    # Positions in the same assembly frame as the source. These openings are
    # deliberately far apart in X and Z to catch transposed-axis selections.
    openings=[]
    for x,z,diam in ((60.,10.,4.2),(87.,21.,6.4)):
        openings.append([(x+diam/2*math.cos(-i*math.pi/32),z+diam/2*math.sin(-i*math.pi/32))
                         for i in range(64)])
    for y in (16.5,18.):
        border=set()
        rest=[]
        for tri in ts:
            if not all(p[1]==y and p[2]>=0 for p in tri):
                rest.append(tri)
                continue
            loop=[(p[0],p[2]) for p in tri]
            if y==18.:
                loop.reverse()
            for a,b in edges(loop):
                if (b,a) in border:
                    border.remove((b,a))
                else:
                    border.add((a,b))
        todo=dict(sorted(border))
        rings=[]
        while todo:
            first=p=next(iter(todo))
            ring=[]
            while True:
                ring.append(p)
                p=todo.pop(p)
                if p==first:
                    break
            rings.append(ring)
        ts=rest
        for face in triangulate(rings+openings):
            ts.append(tuple((x,y,z) for x,z in (face if y==16.5 else face[::-1])))
    for ring in openings:
        for (x,z),(X,Z) in edges(ring):
            a,b,c,d=(x,16.5,z),(x,18.,z),(X,18.,Z),(X,16.5,Z)
            ts.extend([(a,b,c),(a,c,d)])
    return _binary(ts)


if __name__ == "__main__":
    target=ROOT/"samples/trial/wall-openings.stl"
    target.parent.mkdir(exist_ok=True)
    with target.open("xb") as stream:
        stream.write(sample())
    checked=read_stl(target,"mm")
    assert checked["quality"]["status"]=="topology-clean"
    assert checked["quality"]["connected_surface_shells"]==1
    print(checked["source_sha256"])
