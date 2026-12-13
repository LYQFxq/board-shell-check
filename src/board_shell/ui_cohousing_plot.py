"""Front elevation. Draw only measured extents; never infer an assembly pass."""
from .shared_view import number
from .ui_theme import WHITE, INK, MUTED, BLUE, RED, GREEN, LINE, BLUE_BG, RED_BG, FACE


def _sizes(w):
    c,px = w.plot,w.app._px
    width,height = c.winfo_width(),c.winfo_height()
    if width<=1:
        width,height = px(620),px(196)
    return c,px,width,height


def _label(c,x,y,value,fg=INK,anchor="center",strong=False,size=9,**kw):
    return c.create_text(x,y,text=value,fill=fg,font=(FACE,size,"bold" if strong else "normal"),
                         anchor=anchor,**kw)


def idle(w):
    c,px,width,height = _sizes(w)
    cx,cy = width/2,height/2
    if w.busy:
        title = "正在读取并校核两版 PCB"
        line = w.status.get()
    elif not w.study or w.pair or w.summary.get()=="等待修正":
        title = "请检查输入"
        line = w.status.get()
    else:
        title = "比较原窗与候选窗"
        line = "读取两版 PCB 后，查看端子位置、开口余量和装配问题。"
    if height>px(154):
        # Abstract comparison glyph, deliberately dimensionless.
        y = cy-px(32)
        for sign in (-1,1):
            x = cx+sign*px(46)
            c.create_rectangle(x-px(31),y-px(22),x+px(31),y+px(22),outline=LINE,fill=WHITE)
            c.create_rectangle(x-px(15),y-px(15),x+px(15),y+px(15),
                               outline=BLUE if sign>0 else MUTED,fill=BLUE_BG,width=px(2))
            for hole in (-1,1):
                h = x+hole*px(23)
                c.create_oval(h-px(2),y-px(2),h+px(2),y+px(2),outline=MUTED)
        c.create_line(cx-px(9),y,cx+px(9),y,arrow="last",fill=BLUE,width=px(2))
        cy += px(24)
    _label(c,cx,cy-px(8),title,BLUE,strong=True,size=11)
    if height>px(78):
        line = " ".join(line.split())
        n = max(12,int((width-px(42))/px(14)))
        _label(c,cx,cy+px(19),line if len(line)<=n else line[:n-1]+"…",MUTED)


def _meaning(port):
    if not port["orientation_passed"]:
        return "朝向不符",RED
    if not port["recess_passed"]:
        return "凹入不符",RED
    gap = min(port["margins_mm"].values())
    if gap < -1e-7:
        return "越出 "+number(-gap)+" mm",RED
    if not port["passed"]:
        return "预留不足",RED
    return "前窗通过",GREEN


def _scale(ports,span,depth):
    # Use the same x,z origin and scale in both panes, including off-centre ports.
    bounds = []
    for port in ports:
        if port:
            bounds.append(port["opening_uz_mm"])
            if port["orientation_passed"]:
                bounds.append(port["envelope_uz_mm"])
    left,bottom = min(v[0] for v in bounds),min(v[1] for v in bounds)
    right,top = max(v[2] for v in bounds),max(v[3] for v in bounds)
    scale = min(span/max(.001,right-left),depth/max(.001,top-bottom))
    return (left+right)/2,(bottom+top)/2,scale


def elevations(w):
    c,px,width,height = _sizes(w)
    r,key = w.result,w.view
    ports = [r["limits"]["boards"][key]["port"]]
    trial = r["after"].get(key)
    ports.append(trial["assembly"]["port_rows"][0] if trial else None)
    gutter = px(7)
    card = (width-3*gutter)/2
    header = px(33)
    footer = height-px(31)
    center = (header+footer)/2
    if height<px(92) or card<px(167):
        _label(c,width/2,height/2,"请放大窗口查看前窗对比。",MUTED)
        return
    midx,midz,scale = _scale(ports,card-px(32),max(1,footer-header-px(12)))
    for i,port in enumerate(ports):
        x = gutter+i*(card+gutter)
        cx = x+card/2
        on = w.selection==2*i+int(key=="B")
        c.create_rectangle(x,gutter,x+card,height-gutter,outline=BLUE if on else LINE,
                           fill=WHITE,width=px(2) if on else 1)
        _label(c,x+px(10),px(21),key+" 版  ·  "+("原窗" if not i else "候选窗"),INK,"w",True)
        if not port:
            why = "已暂停候选复核" if r["selected"]["window"] else "当前限制下无候选窗"
            _label(c,cx,center,why,RED,strong=True)
            _label(c,cx,footer+px(9),"请查看下方原因",MUTED)
            continue
        verdict,color = _meaning(port)
        _label(c,x+card-px(10),px(21),verdict,color,"e",True)

        def points(v):
            a,b,d,e = v
            return (cx+(a-midx)*scale,center-(e-midz)*scale,
                    cx+(d-midx)*scale,center-(b-midz)*scale)
        opening = port["opening_uz_mm"]
        c.create_rectangle(x+px(6),header,x+card-px(6),footer,fill="#e8eff5",outline="")
        c.create_rectangle(*points(opening),fill=WHITE,outline="#465c70",width=px(2),tags="opening")
        if not port["orientation_passed"]:
            _label(c,cx,center,"请校正端子朝向",RED,strong=True)
            _label(c,cx,footer+px(10),"当前方向不适用",MUTED)
            continue
        u,z,v,t = port["envelope_uz_mm"]
        a,b,d,e = points((u,z,v,t))
        c.create_rectangle(a,b,d,e,fill=BLUE_BG,outline=BLUE,width=px(1),tags="port")
        left,bottom,right,top = opening
        for cut in [(u,z,min(v,left),t),(max(u,right),z,v,t),
                    (u,z,v,min(t,bottom)),(u,max(z,top),v,t)]:
            if cut[2]-cut[0]>1e-7 and cut[3]-cut[1]>1e-7:
                c.create_rectangle(*points(cut),fill=RED_BG,outline=RED,width=px(2),tags="intrusion")
        if d-a>=px(34) and e-b>=px(20) and len(port["ref"])<6:
            _label(c,(a+d)/2,(b+e)/2,port["ref"],BLUE,strong=True)
        m = port["margins_mm"]
        _label(c,cx,footer+px(11),f'左 {number(m["left"])}   /   右 {number(m["right"])} mm',
               RED if not port["fit_passed"] else INK)


def _bounds(shape):
    if shape["shape"]=="circle":
        x,y = shape["center_xy_mm"]
        r = shape["radius_mm"]
        return x-r,y-r,x+r,y+r
    xs,ys = zip(*shape["points"])
    return min(xs),min(ys),max(xs),max(ys)


def _short(name):
    return name if len(name)<=11 else name[:7]+"…"+name[-3:]


def local_plot(w):
    c,px,width,height = _sizes(w)
    scene = w.focused_local()
    if not scene or scene["metric"]["clearance_mm"] is None:
        _label(c,width/2,height/2-px(13),"没有可复核的局部投影",MUTED,strong=True)
        _label(c,width/2,height/2+px(12),"请核对装配参数和元件尺寸依据。",MUTED)
        return
    if height<px(125) or width<px(414):
        _label(c,width/2,height/2,"请放大窗口查看局部包络。",MUTED)
        return
    m = scene["metric"]
    target,obstacle = scene["target"],scene["obstacle"]
    row = scene["row"]
    a,b = target["z_range_mm"]
    u,v = obstacle["z_range_mm"]
    risk = row["status"]!="pass"
    color = RED if risk else GREEN
    rib = "#955400"
    gutter = px(7)
    card = (width-3*gutter)/2
    field_top,field_bottom = px(34),height-px(34)
    cx,cy = gutter+card/2,(field_top+field_bottom)/2
    names = [_short(m["ref"]),_short(m["obstacle_id"])]
    for i,title in enumerate(("俯视  ·  XY 投影","高度  ·  Z 区间  /  mm")):
        x = gutter+(card+gutter)*i
        c.create_rectangle(x,gutter,x+card,height-gutter,outline=LINE,fill=WHITE)
        _label(c,x+px(12),px(21),title,INK,"w",True)
    ax,ay,bx,by = _bounds(target["xy"])
    ex,ey,fx,fy = _bounds(obstacle["xy"])
    x0,x1,y0,y1 = min(ax,ex),max(bx,fx),min(ay,ey),max(by,fy)
    scale = min((card-px(32))/max(x1-x0,.001),(field_bottom-field_top-px(12))/max(y1-y0,.001))
    def convert(x,y):
        return cx+(x-(x0+x1)/2)*scale,cy-(y-(y0+y1)/2)*scale
    for idx,body in enumerate((target,obstacle)):
        footprint = body["xy"]
        options = dict(outline=rib if idx else BLUE,fill="#ffdf99" if idx else BLUE_BG,
                       width=px(2),tags="obstacle" if idx else "target")
        if idx:
            options.update(stipple="gray50")
        if footprint["shape"]=="circle":
            l,s,r,t = _bounds(footprint)
            c.create_oval(*convert(l,t),*convert(r,s),**options)
        else:
            points = [axis for p in footprint["points"] for axis in convert(*p)]
            c.create_polygon(*points,**options)
    _label(c,cx-px(6),height-px(20),names[0],BLUE,"e",True)
    _label(c,cx+px(6),height-px(20),names[1],rib,"w",True)
    _label(c,card+gutter-px(10),px(21),"平面相交" if row["xy_overlap"] else "平面分离",MUTED,"e")
    # Only axial extents are compared here; this is not a solid cut through both parts.
    x = 2*gutter+card
    upper = m.get("upper_limit")
    low,high = min(a,u),max(b,v,upper["required_base_mm"] if upper else v)
    def z(p):
        return field_bottom-px(4)-(field_bottom-field_top-px(8))*(p-low)/max(high-low,.001)
    xmid = x+card/2
    if row["xy_overlap"] and m["z_overlap_mm"]>1e-8:
        # Keep both dimensions in clear gutters, outside the shared height band.
        c.create_rectangle(x+card*.28,z(min(v,b)),x+card*.72,z(max(u,a)),
                           fill=RED_BG,outline=RED,tags="overlap")
    for idx,(lo,hi,fg,bg) in enumerate(((a,b,BLUE,BLUE_BG),(u,v,rib,"#fff1d6"))):
        bar_x = xmid+(-1 if idx==0 else 1)*card*.13
        half = card*.09
        c.create_rectangle(bar_x-half,z(hi),bar_x+half,z(lo),fill=bg,outline=fg,width=px(2))
        side = -1 if idx==0 else 1
        col = bar_x+(half+px(5))*side
        align = "e" if idx==0 else "w"
        _label(c,col,z(hi),number(hi),fg,align,True,tags="z-label")
        if z(lo)-z(hi)>=px(20):
            _label(c,col,z(lo),number(lo),fg,align,tags="z-label")
        _label(c,bar_x,height-px(20),names[idx],fg,strong=True)
    if upper:
        elev = z(upper["required_base_mm"])
        c.create_line(x+card*.28,elev,x+card*.72,elev,fill=GREEN,dash=(4,3),width=px(2),tags="threshold")
        _label(c,x+card-px(9),px(21),"虚线为最低底面",GREEN,"e")
    else:
        _label(c,x+card-px(10),px(21),m["message"],color,"e")
