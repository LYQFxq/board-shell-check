"""Native sheet views. Render the same unsimplified shell used by export."""
from __future__ import annotations

from functools import lru_cache
from math import cos, sin, radians, sqrt, hypot

from .u_shell import profiles, surface
from .orbit import frame
from .u_shell_report import mm, dims
from .ui_mesh import _png, _PALETTE, shade_mesh, PreviewCancelled, MAX_PIXELS
from .ui_theme import BLUE, INK, MUTED, FACE, MONO, AMBER, WHITE

PAPER = "#f8fbff"


@lru_cache(maxsize=2)
def _faces(shell):
    return tuple(surface(shell))


def camera(request):
    shell, width, height, yaw, pitch, zoom, *pan = request
    ox,oy=pan[0] if pan else (0.,0.)
    if width*height > MAX_PIXELS:
        ratio = sqrt(MAX_PIXELS/(width*height))
        width, height = int(width*ratio), int(height*ratio)
    (cx, cy, cz), k = frame((0, 0, 0, *shell.outside), width, height,
                            min(width, height) * .025, zoom)
    cyaw, syaw = cos(radians(yaw)), sin(radians(yaw))
    cp, sp = cos(radians(pitch)), sin(radians(pitch))

    def project(x,y,z):
        x,y,z = x-cx, y-cy, z-cz
        v = x*syaw-y*cyaw
        return (width/2+ox+k*(x*cyaw+y*syaw), height/2+oy+k*(v*sp-z*cp), k*(v*cp+z*sp))

    return width, height, project, (syaw*cp, -cyaw*cp, sp)


_COLORS = tuple("#%02x%02x%02x" % rgb for rgb in _PALETTE)


@lru_cache(maxsize=2)
def _profile(shell):
    return profiles(shell)


def live(canvas, request):
    """Draw the actual extruded profiles without a per-pixel Python loop.

    The two web seams and the radial bend planes separate the surfaces
    into slabs. Draw the far side of each plane first. The near sheet
    then masks the bore walls, leaving the through holes open.
    """
    shell, width, height, *_ = request
    w, h, project, (vx, vy, vz) = camera(request)
    dx, dy = (width-w)/2, (height-h)/2
    rim, bores, sides = _profile(shell)
    t, depth = shell.settings.thickness, shell.outside[1]
    origin = project(0, 0, 0)

    def color(nx, ny, nz):
        u, v, d = project(nx, ny, nz)
        a, b, c = u-origin[0], v-origin[1], d-origin[2]
        light = abs(-.28*a + .68*b - .67*c) / max(1e-12, hypot(a, b, c))
        return _COLORS[round(24 + 225*light)]

    def polygon(points, fill):
        coords = []
        for point in points:
            x, y, _ = project(*point)
            coords.extend((x+dx, y+dy))
        canvas.create_polygon(coords, outline="", fill=fill, tags="solid-live")

    end_y = depth if vy > 0 else 0
    end_color, top_color = color(0, 1, 0), color(0, 0, 1)

    def web():
        if abs(vz) > 1e-10:
            z = t if vz > 0 else 0
            face = [(*p, z) for p in (*rim, rim[0])]
            for ring in bores:
                for a, b in zip(ring, ring[1:] + ring[:1]):
                    nx, ny = b[1]-a[1], a[0]-b[0]
                    if nx*vx + ny*vy > 1e-10:
                        polygon(((*a, 0), (*b, 0), (*b, t), (*a, t)), color(nx, ny, 0))
                # A doubled bridge in an even-odd polygon makes an open cutout.
                face.extend((*p, z) for p in (*ring, ring[0], rim[0]))
            polygon(face, top_color)
        if abs(vy) > 1e-10:
            left, right = rim[0][0], rim[1][0]
            polygon(((left, end_y, 0), (right, end_y, 0),
                     (right, end_y, t), (left, end_y, t)), end_color)

    def side(sign, rows):
        def strip(a, b):
            return ((a[0], 0, a[1]), (b[0], 0, b[1]),
                    (b[0], depth, b[1]), (a[0], depth, a[1]))

        # Each radial plane separates a strip from all subsequent strips.
        order = []
        if vz > 1e-10:
            order.append((strip(*rows[-1]), top_color))
        for (a, b), (c, d) in reversed(list(zip(rows, rows[1:]))):
            nx, nz = sign*(c[1]-a[1]), sign*(a[0]-c[0])
            normal = nx*vx + nz*vz
            if abs(normal) < 1e-10:
                continue
            points = strip(a, c) if normal > 0 else strip(b, d)
            toward = sign*((d[1]-c[1])*vx + (c[0]-d[0])*vz)
            order.insert(0 if toward >= 0 else len(order), (points, color(nx, 0, nz)))
        for points, fill in order:
            polygon(points, fill)
        if abs(vy) > 1e-10:
            edge = [a for a, _ in rows] + [b for _, b in reversed(rows)]
            polygon(((x, end_y, z) for x, z in edge), end_color)

    near, far = sides if vx >= 0 else sides[::-1]
    side(*far)
    web()
    side(*near)


def render(request, cancelled):
    shell = request[0]
    width, height, project, _ = camera(request)
    triangles = []
    for i, tri in enumerate(_faces(shell)):
        if not i%64 and cancelled.is_set():
            raise PreviewCancelled()
        pts = [project(*p) for p in tri]
        a,b,c = pts
        x,y,z = [v-w for v,w in zip(b,a)]
        u,v,w = [v-w for v,w in zip(c,a)]
        nx,ny,nz = y*w-z*v, z*u-x*w, x*v-y*u
        length = hypot(nx,ny,nz)
        shade = abs((-.28*nx+.68*ny-.67*nz)/length) if length else 0
        triangles.append((pts, round(24+225*shade)))
    return _png(shade_mesh(width, height, triangles, cancelled), width, height)


def section(cv, shell, p):
    cv.delete("all")
    if shell is None:
        return
    w,h = cv.winfo_width(),cv.winfo_height()
    if w < p(240) or h < p(28):
        return
    s = shell.settings
    W,_,H = shell.outside
    k = min((w*.48-p(18))/W, (h-p(16))/H)
    def pt(x,z):
        return (w*.25+(x-W/2)*k,h*.5+(H/2-z)*k)

    def edge(radius):
        pts = [(shell.bend_radius-radius, H)]
        for a in range(0,91,5):
            pts.append((shell.bend_radius-radius*cos(radians(a)),
                        shell.bend_radius-radius*sin(radians(a))))
        return pts + [(W-x,z) for x,z in reversed(pts)]
    outline = edge(shell.bend_radius)+edge(s.radius)[::-1]
    cv.create_polygon([v for q in outline for v in pt(*q)], fill="#a6bfd9", outline="#355578", width=p(1))
    if w >= p(450):
        cv.create_text(w*.52,h/2,anchor="w",font=(FACE,9),fill=MUTED,
            text=f"横截面   ·   两侧上折 90°\n直边 {mm(shell.leg)}    每折弧长 {mm(shell.allowance)} mm")


def plan_view(cv, shell, flat, active, p, reference=None):
    w,h = cv.winfo_width(),cv.winfo_height()
    if w < p(190) or h < p(185):
        return
    width,depth = shell.flat if flat else shell.outside[:2]
    s = shell.settings
    from .view_controls import magnification,offset,fit_hint
    ox,oy=offset(cv)
    scale = magnification(cv)*min((w-p(168))/width, (h-p(134))/depth)
    left,top = (w-width*scale)/2+ox, (h-depth*scale)/2+oy
    right,bottom = left+width*scale,top+depth*scale
    def point(x,y):
        return left+x*scale,bottom-y*scale
    def rect(x,y,X,Y,**kw):
        cv.create_rectangle(*point(x,y),*point(X,Y),**kw)
    def dimension(x,y,X,Y,delta,label):
        vertical = x==X
        dx,dy = (delta,0) if vertical else (0,delta)
        for a,b in ((x,y),(X,Y)):
            cv.create_line(a,b,a+1.18*dx,b+1.18*dy,fill="#859ab0")
            cv.create_line(a+dx-p(4),b+dy+p(4),a+dx+p(4),b+dy-p(4),fill=INK)
        cv.create_line(x+dx,y+dy,X+dx,Y+dy,fill=MUTED)
        cv.create_text((x+X)/2+dx+(p(13) if vertical else 0),
                       (y+Y)/2+dy-(0 if vertical else p(13)),
                       text=label,fill=INK,font=(MONO,11),angle=90 if vertical else 0)
    rect(0,0,width,depth,outline="#34506f",width=p(2),fill=WHITE)
    if flat:
        for x in shell.folds:
            cv.create_line(*point(x,0),*point(x,depth),dash=(p(6),p(4)),fill=BLUE,width=p(2))
    else:
        for x in (0,width-s.thickness):
            rect(x,0,x+s.thickness,depth,fill="#91afcd",outline="#355578")
        for x in (shell.bend_radius,width-shell.bend_radius):
            cv.create_line(*point(x,0),*point(x,depth),dash=(3,4),fill=MUTED)
        rect(s.thickness+s.gap,s.gap,width-s.thickness-s.gap,depth-s.gap,
             fill="#e5f0fe",outline=BLUE,width=p(2))
        if (min(shell.width, shell.depth)*scale > p(106) and shell.width*scale>p(200)
                and all(abs((hole.x-width/2)*scale)>p(108)+hole.diameter*scale/2 or
                        abs((hole.y-depth/2)*scale)>p(20)+hole.diameter*scale/2 for hole in shell.holes)):
            cv.create_text(w/2+ox,h/2+oy,fill=BLUE,font=(FACE,10,"bold"),
                           text="PCB   "+dims((shell.width,shell.depth)))
    for hole in shell.holes:
        x,y = point(hole.x+(shell.shift if flat else 0),hole.y)
        r = hole.diameter/2*scale
        color = AMBER if hole.ident==active else INK
        size = max(p(5),r+p(4))
        cv.create_oval(x-r,y-r,x+r,y+r,outline=color,fill=WHITE,width=p(2 if hole.ident==active else 1))
        cv.create_line(x-size,y,x+size,y,fill=color)
        cv.create_line(x,y-size,x,y+size,fill=color)
        if active==hole.ident and reference:
            old_x,old_y=point(reference[0]+(shell.shift if flat else 0),reference[1])
            cv.create_oval(old_x-r,old_y-r,old_x+r,old_y+r,outline=MUTED,width=p(2),
                           dash=(p(3),p(3)),tags="old-hole")
            cv.create_line(old_x-p(3),old_y,old_x+p(3),old_y,fill=MUTED)
            cv.create_line(old_x,old_y-p(3),old_x,old_y+p(3),fill=MUTED)
        elif active==hole.ident:
            cv.create_oval(x-size-p(3),y-size-p(3),x+size+p(3),y+size+p(3),outline=color,width=p(2))
    dimension(left,top,right,top,-p(32),mm(width))
    dimension(right,top,right,bottom,p(30),mm(depth))
    if flat:
        caption="上折中心 X   " + "   /   ".join(mm(x) for x in shell.folds)+" mm"
    else:
        caption=f"板边至侧壁内面   {mm(s.gap)} mm"
    cv.create_text(w/2+ox,bottom+p(32),text=caption,fill=BLUE,font=(FACE,10))
    fit_hint(cv,p)
