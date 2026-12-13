"""Front projection, kept in the engineering frame even when the STL camera turns."""
from html import escape


STYLE = """
.projection{padding:15px 0 0;border-top:1px solid #dce5ec;margin-top:14px}
.projection .buttons{gap:6px}.profile{display:grid;grid-template-columns:1.3fr 1fr;gap:18px;align-items:center;margin:12px 0}
.profile[hidden]{display:none}.profile svg{display:block;width:100%;background:#f3f7fa;border-radius:8px}
.figures{display:flex;flex-wrap:wrap;gap:13px 20px;align-items:baseline}.figures b{display:block;font-size:21px}
.profile h3{font-size:16px;margin:3px 0 7px}.profile p{margin-top:5px}.gapok{color:#066a55}.gapbad{color:#b2342a}
@media(max-width:810px){.profile{display:block}.profile svg{margin-bottom:10px}.profile h3{font-size:15px}}
@media print{.projection .buttons{display:none}.profile[hidden]{display:none}.profile{break-inside:avoid}}
"""


def _figure(port,limits,space,number):
    """Draw orthographic X / Z at equal scale. Wide enough to show the left hole datum."""
    left,zmin,right,zmax,datum = space
    scale = min(540/(right-left),218/(zmax-zmin))
    def x(coord):
        return 300+(coord-(left+right)/2)*scale
    def y(coord):
        return 129-(coord-(zmin+zmax)/2)*scale
    def rect(bounds,fill,stroke,style=""):
        u,z,v,top = bounds
        return (f'<rect x="{x(u):.5f}" y="{y(top):.5f}" width="{scale*(v-u):.5f}" '
                f'height="{scale*(top-z):.5f}" fill="{fill}" stroke="{stroke}" stroke-width="1.3" {style}/>')
    body = port["envelope_uz_mm"]
    opening = port["opening_uz_mm"]
    l,z,r,t = body
    a,_,b,_ = opening
    gap = limits["required_mm"]
    shapes = [rect((left,zmin,right,zmax),"#d9e4ec","#c9d9e5"),
              rect(opening,"#fff","#324c66"),
              rect((l-gap,z-gap,r+gap,t+gap),"none","#135b99",'stroke-dasharray="5 3"'),
              rect(body,"#467eb0","#2c5982")]
    # A violating segment of a connector is shown on top of the wall. No displacement or fitting.
    if l<a:
        shapes.append(rect((l,z,min(a,r),t),"#cf4339","#aa231d"))
    if r>b:
        shapes.append(rect((max(b,l),z,r,t),"#cf4339","#aa231d"))
    ref=escape(str(limits["ref"]))
    if (r-l)*scale>50 and (t-z)*scale>21:
        shapes.append(f'<text x="{x((l+r)/2):.3f}" y="{y((z+t)/2)+5:.3f}" text-anchor="middle" font-weight="bold" fill="#fff">{ref}</text>')
    if datum<=a:
        # Front hole is actually in the floor. Its X centerline is the horizontal dimension datum only.
        shapes.append(f'<path d="M{x(datum):.4f} 14 V253" stroke="#486987" stroke-dasharray="8 3 2 3"/>')
        shapes.append(f'<text x="{max(x(datum),65):.3f}" y="271" text-anchor="middle" fill="#345675">左前孔心</text>')
    shapes.append('<text x="582" y="271" text-anchor="end" fill="#345675">+X →</text>')
    shapes.append('<text x="12" y="17" fill="#345675">+Z ↑</text>')
    return (f'<svg viewBox="0 0 600 280" role="img" aria-label="{ref} 正视投影，沿 X 向右，Z 向上，'
            f'左边余量 {number(port["margins_mm"]["left"],5)}，右边余量 {number(port["margins_mm"]["right"],5)}" '
            f'font-size="15">{"".join(shapes)}</svg>')


def _readout(port,gap,datum,number):
    margins = port["margins_mm"]
    lb,_,rb,_ = port["opening_uz_mm"]
    values = []
    for field,name in (("left","左余量"),("right","右余量"),("top","上余量"),("bottom","下余量")):
        value = margins[field]
        color = "gapok" if value+1e-8>=gap else "gapbad"
        values.append(f'<span>{name}<b class="{color}">{number(value,5)}</b></span>')
    tight = min(margins,key=margins.get)
    text = {"left":"左","right":"右","top":"上","bottom":"下"}[tight]
    amount = margins[tight]
    note = (f'最紧处在{text}边。投影越出开口 {number(-amount,5)} mm。' if amount<0 else
            f'最紧处在{text}边，距目标还差 {number(gap-amount,5)} mm。' if amount+1e-8<gap else
            f'最紧处在{text}边。四边投影净距满足 {number(gap,5)} mm。')
    return ('<div class="figures">'+"".join(values)+'</div>'
            f'<p>{note}</p><p class="note">沿 +X，左前孔心到窗边的带符号距离为 '
            f'{number(lb-datum,5)} / {number(rb-datum,5)} mm。</p>')


def projection(data,number):
    limits = data["limits"]
    datum = data["print"]["datum_holes_mm"][0][0]
    ports = {phase+label:board["port"] for phase,boards in (
        ("old",limits["boards"]),("new",data["post_constraints"])) for label,board in boards.items()}
    boxes = [p[key] for p in ports.values() for key in ("opening_uz_mm","envelope_uz_mm")]
    space = (min(datum,min(r[0] for r in boxes))-2.5,min(r[1] for r in boxes)-2,
             max(r[2] for r in boxes)+2.5,max(r[3] for r in boxes)+2,datum)
    buttons,figures = [],[]
    for key,port in ports.items():
        title = key[-1]+" 版 · "+("原窗" if key.startswith("old") else "共用窗")
        selected = key=="newB"
        buttons.append(f'<button data-projection="{key}" aria-controls="proj-{key}" '
                       f'aria-pressed="{str(selected).lower()}">{title}</button>')
        env = ",".join(str(v) for v in port["envelope_uz_mm"])
        note = "" if selected else " hidden"
        figures.append(f'<div class="profile" id="proj-{key}" data-envelope="{env}"{note}>'
                       f'{_figure(port,limits,space,number)}<div><h3>{title}　/　mm</h3>'
                       f'{_readout(port,limits["required_mm"],datum,number)}</div></div>')
    return ('<div class="projection"><div class="bar"><strong>前窗正视　·　从外侧看向壳内</strong>'
            '<div class="buttons">'+"".join(buttons)+'</div></div><div aria-live="polite">'+"".join(figures)+
            '</div><small>局部等比例投影。灰色为前壁，白色为开口，蓝色为端子，虚线框含预留，红色为越出部分。'
            '左前孔位于底板，图中只投影它的 X 基准线。这里不表达插拔路径。</small></div>')+SWITCH


SWITCH = """<script>
(()=>{
 const controls=[...document.querySelectorAll('[data-projection]')];
 controls.forEach(link=>link.addEventListener('click',()=>{
  controls.forEach(b=>{
   b.setAttribute('aria-pressed',String(link===b));
   document.getElementById(b.getAttribute('aria-controls')).hidden=(link!==b);
  })
 }));
})();</script>"""
