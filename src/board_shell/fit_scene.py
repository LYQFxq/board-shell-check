"""Lightweight engineering wire sections cut directly from the validated STL.

The optional display geometry is independent of fit eligibility and never used
to produce a trial file. Compute it once in the solver process for all views.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict


def _paths(edges):
    # Join neighbouring segments only at actual coincident points. Holes and
    # disconnected rims stay separate. Fewer canvas calls during rotation.
    links = defaultdict(set)
    for a, b in edges:
        if a != b:
            links[a].add(b)
            links[b].add(a)
    for point in list(links):
        while links[point]:
            line = [point]
            for _ in range(2):
                while links[line[-1]]:
                    p = line[-1]
                    q = links[p].pop()
                    links[q].remove(p)
                    line.append(q)
                line.reverse()
            yield tuple(line)


def _slice(triangles, axis, positions):
    """Half-open plane intersection, no bridging across gaps."""
    levels = sorted(set(positions))
    cuts = defaultdict(list)
    for tri in triangles:
        a, b, c = tri
        x, y, z = a[axis], b[axis], c[axis]
        start = bisect_left(levels, min(x, y, z))
        end = bisect_left(levels, max(x, y, z))
        if end <= start:
            continue
        for level in levels[start:end]:
            points = []
            for p, q in ((a, b), (b, c), (c, a)):
                if (p[axis] > level) != (q[axis] > level):
                    t = (level-p[axis])/(q[axis]-p[axis])
                    points.append(tuple(round(u+(v-u)*t, 6) for u, v in zip(p, q)))
            if len(points) == 2:
                cuts[level].append(points)
    return {z: tuple(_paths(lines)) for z, lines in cuts.items()}


def display_path(line, tolerance=.015):
    """Thin dense view polylines, with a 0.015 mm point-to-segment bound.

    Split long chains into small chunks so even a sawtooth edge has bounded
    work per vertex. Keep endpoints, closed loops and backtracking. The
    solver, full section and print meshes never use this approximation.
    """
    if len(line) < 5:
        return line
    keep = [line[0]]
    eps2 = tolerance * tolerance
    for start in range(0, len(line)-1, 128):
        stack = [(start, min(start+128, len(line)-1))]
        while stack:
            i, j = stack.pop()
            x, y, z = line[i]
            u, v, w = line[j]
            u, v, w = u-x, v-y, w-z
            length2 = u*u + v*v + w*w
            worst, split = eps2, None
            for k in range(i+1, j):
                a, b, c = line[k]
                a, b, c = a-x, b-y, c-z
                dot = a*u + b*v + c*w
                if dot >= length2:
                    a, b, c = a-u, b-v, c-w
                elif dot > 0:
                    t = dot/length2
                    a, b, c = a-t*u, b-t*v, c-t*w
                d2 = a*a + b*b + c*c
                if d2 > worst:
                    worst, split = d2, k
            if split is None:
                keep.append(line[j])
            else:
                stack.extend(((split,j), (i,split)))
    if line[0] == line[-1] and len(keep) < 4:
        return line
    return tuple(keep)


def contours(mesh, cut_y, features, changes):
    lo, hi = (mesh["bounds_mm"][k] for k in ("min","max"))
    # Include both vertical planes and heights through the ends of posts.
    # Keep the exact inspection cut even on complex customer meshes.
    levels = [[lo[i]+t*(hi[i]-lo[i]) for t in (.08,.5,.92)] for i in range(2)]
    levels.append([lo[2]+t*(hi[2]-lo[2]) for t in (.003,.44,.82,.95)])
    levels[1].append(cut_y)
    for item in [*changes[:6], *features[:6]]:
        for i in range(2):
            levels[i].append(item["center_mm"][i])
        levels[2].append(item.get("new_z_mm", item.get("z_mm"))+.002)
    lines, cut, count = [], (), 0
    simplified = False
    for axis in (1, 0, 2):
        planes = sorted(set(levels[axis]))
        slices = _slice(mesh["triangles_mm"], axis, planes)
        if axis == 1:
            cut = slices.pop(cut_y, ())
        for paths in slices.values():
            for line in paths:
                line = display_path(line)
                if count+len(line) <= 9400 and len(lines) < 280:
                    lines.append(line)
                    count += len(line)
                else:
                    simplified = True
    return dict(lines=tuple(lines), cut_y=cut_y, cut=cut, bounds=mesh["bounds_mm"],
                simplified=simplified, digest=mesh["source_sha256"])


def cutting_plane(r):
    hot = r["options"].get("hot")
    items = r["board"]["items"]
    ref = next((v for v in items if v["ref"] == hot), items[0])
    return round((ref["box"][1]+ref["box"][4])/2, 6)


def scene(r, cover, spacer, *, row=None, original=False, floor=None):
    check = r["before" if original else "after"]
    issues = [item["ref"] for item in check["rows"]
              if item["state"] != "clear" or item["outside_bounds"]]
    sink = r.get("sink", {})
    if original and r["changes"]:
        # Any clearance from a relieved cover belongs only to the after view.
        sink = ({k:v for k,v in sink.items() if k in ("ref","requested_mm","box","rotation")}
                if sink.get("requested_mm") else {})
    return dict(spacer_mm=spacer, floor_z=floor, cover=cover, changes=[] if original else r["changes"],
                items=r["board"]["items"], holes=r["board"]["holes"], features=r["features"],
                blocked=list(row["blocked"]) if row else [], issues=issues, rows=check["rows"],
                seats={} if original and r["changes"] else r["seats"], sink=sink,
                section=r.get("thermal_section", {}) if not original else {},
                positions=r["accessory"].get("options", []), original=original)


def pair(report, start, end):
    """A single-run view needs no stock, bottom datum or heat input."""
    plane=cutting_plane(report)
    base=contours(start,plane,report["features"],[])
    shape=(base if start is end else
           contours(end,plane,report["features"],report["changes"]))
    before=scene(report,base,None,original=True)
    after=scene(report,shape,report["seats"].get("height_mm"))
    if report["decision"] not in ("retain","relieve"):
        after["blocked"]=["shell"]
    for reason in report.get("readiness",{}).get("blockers",[]):
        if reason not in after["blocked"]:
            after["blocked"].append(reason)
    return before,after
