"""Draw the selected stroke in the shell coordinate system. Projections, not a solid model."""
from .view_controls import fixed_label
from .bench_record import entry, mm
from .ui_theme import (BLUE, BLUE_BG, INK, MUTED, RED, RED_BG, WHITE, LINE, WASH, SMALL, UNIT, BOLD)


def draw(w):
    cv, p = w.canvas, w.p
    cv.delete("all")
    width, height = cv.winfo_width(), cv.winfo_height()
    if width < p(130) or height < p(65):
        return

    r, key, side = w.report, w.key, w.board
    b, cfg = r["boards"][side], r["settings"]
    row = entry(b,key)
    wire, static = key.startswith("wire"), key=="rib"
    other = r["boards"]["A" if side=="B" else "B"]
    fail = row["status"]=="blocked"
    accent, fill = (RED,RED_BG) if fail else (BLUE,BLUE_BG)
    top, rib, body = r["cavity"][5], r["rib"], b["body"]
    if wire:
        x,z,X,Z = r["window"]
        x,X,z,Z = x-3, X+3, z-2, Z+2
        title = "前窗投影　X / Z"
    else:
        boxes = [box for box in (body, rib, row["box"]) if box]
        x,X = min(a[0] for a in boxes)-3, max(a[3] for a in boxes)+3
        z,Z = min(a[2] for a in boxes)-1, top+5
        title = "侧向投影　X / Z"
        if not static:
            u,y,v = row["point"]
            end = u+(cfg["slide"] if key.startswith("return") else 0.)
            rh = cfg["handle_d"]/2
            x,X = min(x, min(u,end)-rh-2), max(X,max(u,end)+rh+2)
            Z = max(Z, min(v+cfg["length"]+4, top+17),
                    min(v+cfg["lift"]+3, top+22) if key.startswith("return") else 0.)
    spacing = p(32) if height >= p(175) else p(14)
    scale = min((width-2*p(36))/(X-x), (height-2*spacing)/(Z-z))
    if scale <= 0:
        return

    from .view_controls import magnification, offset
    scale*=magnification(cv)
    dx,dy=offset(cv)
    def pt(u,v):
        return width*.5+dx+(u-(x+X)*.5)*scale, height*.5+dy-(v-(z+Z)*.5)*scale

    def box(left,bottom,right,high,outline,shade="",dash=()):
        cv.create_rectangle(*pt(left,bottom),*pt(right,high),fill=shade,outline=outline,width=p(1.5),dash=dash)

    def solid(a,line,shade):
        box(a[0],a[2],a[3],a[5],line,shade)

    def line(u,v,U,V,ink,**kwargs):
        cv.create_line(*pt(u,v),*pt(U,V),fill=ink,width=p(1.5),**kwargs)

    def text(u,v,value,ink=INK,anchor="center",font=SMALL):
        cv.create_text(*pt(u,v),text=value,font=font,anchor=anchor,fill=ink)

    def callout(u,v,caption,ink=accent,right=True):
        start,py = pt(u,v)
        target = width-p(12) if right else p(12)
        room = abs(target-start)
        if room < p(115):
            return
        py = max(p(28),min(height-p(28),py))
        end = target-p(102) if right else target+p(102)
        cv.create_line(start,py,end,py,fill=ink,width=p(1))
        cv.create_oval(start-p(2),py-p(2),start+p(2),py+p(2),fill=ink,outline=ink)
        cv.create_text(end+(p(6) if right else -p(6)),py,text=caption,fill=ink,
                       font=SMALL,anchor="w" if right else "e",width=p(93))

    if height >= p(175):
        fixed_label(cv,p,p(12),p(10),text=title,fill=MUTED,font=SMALL,anchor="nw")
        fixed_label(cv,p,width-p(12),p(10),text="mm",fill=MUTED,font=UNIT,anchor="ne")
    if wire:
        box(*r["window"],BLUE,WHITE)
        box(*r["original"],MUTED,dash=(p(4),p(3)))
        box(*b["face"],INK,BLUE_BG)
        if fail and row["box"]:
            l,_,d,h,_,H = row["box"]
            l,d,h,H = max(l,x),max(d,z),min(h,X),min(H,Z)
            if l<h and d<H:
                box(l,d,h,H,RED,RED_BG,dash=(p(3),p(2)))
                callout(h,(d+H)/2,row["object"])
        for i in (1,2):
            name = "wire"+str(i)
            u,_,v = b["steps"][name]["point"]
            a = cfg["wire_d"]/2
            cv.create_oval(*pt(u-a,v-a),*pt(u+a,v+a),fill=fill if key==name else WHITE,
                           outline=accent if key==name else MUTED,width=p(2))
            if a*scale > p(9):
                text(u,v,str(i),accent if key==name else MUTED,font=UNIT)
        if not (fail and row["box"]):
            callout(b["face"][2],(b["face"][1]+b["face"][3])/2, "右余量 "+mm(b["revised"]["right"]),INK)
        callout(b["face"][0],(b["face"][1]+b["face"][3])/2, "左余量 "+mm(b["revised"]["left"]),INK,False)
        if height >= p(175):
            fixed_label(cv,p,width/2,height-p(6),text="虚线  原窗      蓝框  共窗      深框  端子端面",anchor="s",font=SMALL,fill=MUTED)
        cv.tag_raise("view-caption")
        return
    line(x,top,X,top,MUTED if cfg["lid_open"] else RED,dash=(p(4),p(3)) if cfg["lid_open"] else ())
    if not cfg["lid_open"]:
        text(x,top,"顶盖",RED,"sw")
    solid(body,INK,WHITE)
    if (body[3]-body[0])*scale > p(34):
        text((body[0]+body[3])/2,(body[2]+body[5])/2,"J1",font=BOLD)
    if row["box"] and row["box"] not in (rib,body) and row["object"]!="顶盖未拆":
        solid(row["box"],accent,fill)
    if rib:
        marked = row["object"]=="附加横筋" or static
        solid(rib, accent if marked else MUTED, fill if marked else LINE)
        if (rib[3]-rib[0])*scale > p(30) and (rib[5]-rib[2])*scale > p(18):
            text((rib[0]+rib[3])/2,(rib[2]+rib[5])/2,"筋",accent if marked else INK)
    if not static:
        a = cfg["shaft_d"]/2
        h = v+cfg["length"]
        box(u-a,v,u+a,min(Z,h),accent,dash=())
        if h < Z:
            box(u-rh,h,u+rh,min(Z,h+cfg["handle_l"]),accent,fill)
        if key.startswith("return"):
            rise = min(v+cfg["lift"],Z)
            line(u,v,u,rise,accent)
            if end != u:
                line(u,rise,end,rise,accent,arrow="last")
                if rise < Z:
                    box(min(u,end)-a,rise,max(u,end)+a,min(rise+cfg["length"],Z),accent,dash=(p(3),p(2)))
            if rise < Z:
                line(end,rise,end,Z,accent,arrow="last")
        else:
            line(u,Z,u,v,accent,arrow="last")
        other_x = other["steps"][key]["point"][0]
        line(other_x,v,other_x,min(top+3,Z),MUTED,dash=(p(3),p(3)))
        foot = f'刀轴 X {mm(u)}    Y {mm(y)}    ·    虚线为另一版刀轴'
    else:
        foot = "横筋静态位置　·　按合盖状态检查"
    if rib and (row["object"]=="附加横筋" or static):
        callout(rib[3],(rib[2]+rib[5])/2,"横筋 X "+mm(rib[0]))
    if not static:
        callout(u-a,(v+min(top,h))/2, "刀杆 Ø"+mm(2*a), INK, False)
    if height >= p(175):
        fixed_label(cv,p,width/2,height-p(6),text=foot,anchor="s",font=SMALL,fill=MUTED)
        cv.tag_raise("view-caption")
