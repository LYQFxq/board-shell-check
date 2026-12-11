"""Build original digital mechanical inputs and a dimensioned model.

No CAD/EDA automation, no reported check results, no manufacturing claim.
All declared dimensions are millimetres. Run using standard Python only.
"""
from pathlib import Path
import hashlib
import html
import json
import math

HERE = Path(__file__).resolve().parent
PHOENIX = "https://www.phoenixcontact.com/en-us/products/printed-circuit-board-terminal-mkds-15-2-508-1715721?type=pdf"
MECHANICAL = {
    "schema": "board-shell-digital-mechanical-design/1", "design_id": "CE-80x60-20261210", "units": "mm",
    "status": "original-digital-sample-specification-not-test-results",
    "coordinate_system": "right-handed; bottom inner surface Z=0; X right, Y back; front wall Y=18",
    "bottom": {"outer_xy_mm": [0, 0, 120, 100], "thickness_mm": 1.5, "inner_z_mm": 0,
               "note": "Flanged base, outside footprint includes 18 mm datum-side flanges; blank reference only."},
    "walls": {"inner_xy_mm": [18, 18, 102, 82], "height_mm": 32, "thickness_mm": 1.5,
              "front_inside_y_mm": 18, "note": "84 x 64 inner cavity; fasteners, joints and bend allowances undefined."},
    "lid": {"outer_xy_mm": [16.5, 16.5, 103.5, 83.5], "inner_z_mm": 32, "thickness_mm": 1.5},
    "pcb": {"local_outline_mm": [0, 0, 80, 60], "origin_xy_mm": [20, 20], "rotation_deg": 0,
            "thickness_mm": 1.6, "bottom_z_mm": 8, "top_z_mm": 9.6,
            "allowed_area_xy_mm": [18, 18, 102, 82], "nominal_edge_margin_mm": 2},
    "standoffs": {"height_mm": 8, "outer_diameter_mm": 6, "mounting_hole_diameter_mm": 3.2,
                  "pcb_local_holes": {"H1": [5, 5], "H2": [75, 5], "H3": [75, 55], "H4": [5, 55]},
                  "global_holes": {"H1": [25, 25], "H2": [95, 25], "H3": [95, 75], "H4": [25, 75]},
                  "thread_and_fastening": None},
    "J1": {"model": "Phoenix Contact MKDS 1,5/2-5,08 1715721", "reference": "J1",
           "pcb_pin1_xy_mm": [17.5, 12], "pcb_pin2_xy_mm": [22.58, 12], "rotation_deg": 0,
           "anchor": "native-footprint-origin-midpoint-between-pins", "pcb_anchor_xy_mm": [20.04, 12],
           "local_body_xy_mm": [-5.08, -4.6, 5.08, 5.2],
           "local_front_datum_xy_mm": [0, -4.6], "outward_local_xy": [0, -1],
           "nominal_installed_height_mm": 13.8, "solder_pin_length_from_mount_plane_mm": 3.5,
           "nominal_body_global_xy_mm": [34.96, 27.4, 45.12, 37.2],
           "nominal_front_global_xyz_mm": [40.04, 27.4, 9.6], "nominal_recess_mm": 9.4,
           "source_url": PHOENIX,
           "note": "Datasheet dimensions, sample-defined orientation. No published installed-height tolerance established."},
    "front_service_opening": {"layer": "PORT_J1", "u_axis": "global X", "z_axis": "global Z",
                              "rect_uz_mm": [32.96, 7.6, 47.12, 25.4],
                              "required_clearance_mm": 0.5, "recess_limits_mm": [0, 12],
                              "meaning": "Front-face service-envelope projection; not cable bending, tool access or physical mating validation."},
    "unknowns": ["Material and surface finish", "Screw thread and fastening stack", "Lid/wall joint design",
                 "Bend allowances and tooling", "Cable bend radius and terminal screw-tool path",
                 "Actual manufacturing tolerances and physical assembly"],
    "dimension_provenance": {"board_and_enclosure": "assistant-original-sample-design-authorized-by-user",
                             "J1_nominal_body": "manufacturer-datasheet-pages-4-6-7",
                             "service_opening_clearance_and_recess": "assistant-original-sample-design",
                             "component_heights": "see assembly JSON profiles; absent/null never means zero"},
}


def component_envelopes():
    design = HERE.parent/'control-board-family'/'reviewed-design.json'
    profile_file = HERE/'assembly-normal.json'
    if not design.exists() or not profile_file.exists():
        return []
    components = json.loads(design.read_text('utf-8'))['components']
    profiles = json.loads(profile_file.read_text('utf-8'))['component_profiles']
    result = []
    for component in components:
        anchor = component['pcb']['expected_anchor_mm']
        bbox = component['footprint_body_bbox_mil']
        result.append({'ref':component['ref'], 'part':component['manufacturer_part'],
                       'expected_global_anchor_mm':[anchor[0]+20,anchor[1]+20],
                       'illustrative_global_bbox_mm':[anchor[0]+20+bbox['minX']*.0254,anchor[1]+20+bbox['minY']*.0254,
                                                      anchor[0]+20+bbox['maxX']*.0254,anchor[1]+20+bbox['maxY']*.0254],
                       'declared_max_height_mm':profiles.get(component['ref'],{}).get('max_height_mm'),
                       'scope':'Reviewed library primitive bounds at planned placement; illustration, not exact vendor 3D body or native build readback.'})
    return result


def dxf(filename, rectangles, holes=None):
    pairs = [(0, 'SECTION'), (2, 'HEADER'), (9, '$ACADVER'), (1, 'AC1015'),
             (9, '$INSUNITS'), (70, 4), (9, '$MEASUREMENT'), (70, 1), (0, 'ENDSEC')]
    layers = list(dict.fromkeys([r[0] for r in rectangles] + list((holes or {}).keys())))
    pairs += [(0, 'SECTION'), (2, 'TABLES'), (0, 'TABLE'), (2, 'LAYER'), (70, len(layers))]
    for layer in layers:
        pairs += [(0, 'LAYER'), (2, layer), (70, 0), (62, 7), (6, 'CONTINUOUS')]
    pairs += [(0, 'ENDTAB'), (0, 'ENDSEC'), (0, 'SECTION'), (2, 'ENTITIES')]
    handle = 0x100
    for layer, bounds in rectangles:
        x1, y1, x2, y2 = bounds
        pairs += [(0, 'LWPOLYLINE'), (5, f'{handle:X}'), (100, 'AcDbEntity'), (8, layer),
                  (100, 'AcDbPolyline'), (90, 4), (70, 1), (43, 0)]
        for x, y in [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]:
            pairs += [(10, x), (20, y)]
        handle += 1
    for name, (x, y) in (holes or {}).items():
        pairs += [(0, 'CIRCLE'), (5, f'{handle:X}'), (100, 'AcDbEntity'), (8, name),
                  (100, 'AcDbCircle'), (10, x), (20, y), (30, 0), (40, 1.6)]
        handle += 1
    pairs += [(0, 'ENDSEC'), (0, 'EOF')]
    (HERE / filename).write_text(''.join(f'{code}\n{value}\n' for code, value in pairs), encoding='ascii')


def write_design_inputs():
    MECHANICAL['illustrative_component_envelopes'] = component_envelopes()
    holes = MECHANICAL['standoffs']['global_holes']
    dxf('mounting-normal.dxf', [('PCB_AREA', [18, 18, 102, 82])], holes)
    dxf('mounting-narrow-right.dxf', [('PCB_AREA', [18, 18, 99, 82])], holes)
    rotated = {'H1': [75, 25], 'H2': [75, 95], 'H3': [25, 95], 'H4': [25, 25]}
    dxf('mounting-rotated90.dxf', [('PCB_AREA', [18, 18, 82, 102])], rotated)
    dxf('bottom-blank-reference.dxf', [('BOTTOM_OUTLINE', [0, 0, 120, 100])], holes)
    dxf('lid-blank-reference.dxf', [('LID_OUTLINE', [16.5, 16.5, 103.5, 83.5])])
    side = [('WALL_OUTLINE', [18, 0, 102, 32]), ('PORT_J1', [32.96, 7.6, 47.12, 25.4])]
    dxf('side-front.dxf', side)
    dxf('side-front-bad-opening.dxf', [('WALL_OUTLINE', [18, 0, 102, 32]), ('PORT_J1', [35.96, 7.6, 50.12, 25.4])])
    dxf('side-right-rotated90.dxf', side)
    (HERE / 'mechanical-dimensions.json').write_text(json.dumps(MECHANICAL, ensure_ascii=False, indent=2) + '\n', 'utf-8')


def svg_model():
    out = []
    def put(s): out.append(s)
    def txt(x,y,text,size=14,anchor='start',weight='400'):
        put(f'<text x="{x:g}" y="{y:g}" font-size="{size}" text-anchor="{anchor}" font-weight="{weight}">{html.escape(str(text))}</text>')
    def line(x1,y1,x2,y2,cls='thin'):
        put(f'<line x1="{x1:g}" y1="{y1:g}" x2="{x2:g}" y2="{y2:g}" class="{cls}"/>')
    def rect(x,y,w,h,cls='obj'):
        put(f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" class="{cls}"/>')
    def dimh(x1,x2,y,e1,e2,label):
        line(x1,e1,x1,y-6,'ext');line(x2,e2,x2,y-6,'ext')
        put(f'<line x1="{x1:g}" y1="{y:g}" x2="{x2:g}" y2="{y:g}" class="dim" marker-start="url(#ar)" marker-end="url(#ar)"/>')
        txt((x1+x2)/2,y-7,label,13,'middle')
    def dimv(y1,y2,x,e1,e2,label):
        line(e1,y1,x+6,y1,'ext');line(e2,y2,x+6,y2,'ext')
        put(f'<line x1="{x:g}" y1="{y1:g}" x2="{x:g}" y2="{y2:g}" class="dim" marker-start="url(#ar)" marker-end="url(#ar)"/>')
        txt(x-9,(y1+y2)/2+4,label,13,'end')
    put('<svg xmlns="http://www.w3.org/2000/svg" id="model" viewBox="0 0 1700 1060" role="img" aria-labelledby="sv-title sv-desc">')
    put('<title id="sv-title">CE-80x60 原创数字电控盒尺寸与装配说明</title><desc id="sv-desc">俯视、正面剖视和分解轴测示意；标明尺寸来源和未验证项，不是生产CAD。</desc>')
    put('''<defs><marker id="ar" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 1 L9 5 L0 9Z" fill="#222"/></marker><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="6" stroke="#aaa" stroke-width="1"/></pattern></defs>
    <style>text{font-family:Arial,'Microsoft YaHei',sans-serif;fill:#222;paint-order:stroke;stroke:#fff;stroke-width:3;stroke-linejoin:round} .obj{fill:#fff;stroke:#222;stroke-width:1.6}.surface{fill:#eee;stroke:#222;stroke-width:1.4}.thin{fill:none;stroke:#555;stroke-width:.8}.ext{stroke:#777;stroke-width:.65}.dim{fill:none;stroke:#444;stroke-width:.8}.ghost{fill:none;stroke:#777;stroke-width:1;stroke-dasharray:7 4}.cut{fill:url(#hatch);stroke:#222;stroke-width:1.4}.center{stroke:#777;stroke-width:.7;stroke-dasharray:10 3 2 3}</style>''')
    rect(20,20,1660,1020,'obj')
    txt(50,65,'尺寸说明 / DIGITAL ASSEMBLY ONLY',20,weight='600')
    txt(50,99,'1  所有数值为 mm；不要按屏幕比例量取。',13)
    txt(50,128,'2  仅支持范围内数字几何预检，非生产图。',13)
    txt(50,157,'3  壳体、柱高、间隙均为原创样件设定。',13)
    txt(50,186,'4  J1 名义包络来自原厂尺寸图。',13)
    txt(50,215,'5  未知高度不能当 0，缺资料须阻止完整通过。',13)
    txt(50,244,'6  紧固、材料、折弯与线缆路径尚未定义。',13)
    txt(50,298,'坐标定义',16,weight='600')
    txt(50,328,'底板内表面 Z=0；+Y 向盒后方。',13)
    txt(50,357,'PCB 局部原点 → 全局 (20,20)。',13)
    txt(50,386,'四柱中心只固定刚性基准，不做孔拟合。',13)
    txt(50,439,'J1 前面凹入 9.4（样件设定限 0…12）。',13)
    txt(50,468,'开孔只比较正面包络投影，不保证接线动作。',13)
    txt(640,96,'俯视 / TOP VIEW',18,'middle','600')
    px=lambda x:400+4*x
    py=lambda y:600-4*y
    rect(px(0),py(100),480,400,'surface')
    rect(px(16.5),py(83.5),87*4,67*4,'obj')
    rect(px(18),py(82),84*4,64*4,'ghost')
    rect(px(20),py(80),80*4,60*4,'surface')
    for name,(x,y) in MECHANICAL['standoffs']['global_holes'].items():
        put(f'<circle cx="{px(x)}" cy="{py(y)}" r="12" class="obj"/><circle cx="{px(x)}" cy="{py(y)}" r="6.4" class="thin"/>')
        line(px(x)-18,py(y),px(x)+18,py(y),'center');line(px(x),py(y)-18,px(x),py(y)+18,'center')
        txt(px(x)+(20 if x<60 else -20),py(y)-15,name,12,'start' if x<60 else 'end')
    rect(px(34.96),py(37.2),10.16*4,9.8*4,'obj')
    txt(px(40.04),py(32)+5,'J1',12,'middle','600')
    rect(px(34.96),py(27.4),10.16*4,(27.4-18)*4,'ghost')
    put(f'<line x1="{px(40.04)}" y1="{py(26)}" x2="{px(40.04)}" y2="{py(14)}" class="dim" marker-end="url(#ar)"/>')
    txt(px(50),py(15),'进线朝 −Y',12)
    for component in component_envelopes():
        if component['ref']=='J1':
            continue
        x1,y1,x2,y2=component['illustrative_global_bbox_mm']
        rect(px(x1),py(y2),(x2-x1)*4,(y2-y1)*4,'ghost')
        txt((px(x1)+px(x2))/2,py(y2)-5,component['ref'],11,'middle')
    dimh(px(0),px(120),155,py(100),py(100),'W1')
    dimv(py(100),py(0),935,px(120),px(120),'W2')
    dimh(px(20),px(100),655,py(20),py(20),'W3')
    dimh(px(18),px(102),700,py(18),py(18),'W5')
    dimv(py(80),py(20),987,px(100),px(100),'W4')
    txt(1060,70,'尺寸与来源 / DIMENSION REGISTER',18,weight='600')
    rows=[('W1','法兰底板 X','120','样件设定'),('W2','法兰底板 Y','100','样件设定'),
          ('W3 / W4','PCB X / Y','80 / 60','样件设定'),('W5 / W6','壁内 X / Y','84 / 64','样件设定'),
          ('T1','底 / 壁 / 盖板厚','1.5','样件设定'),('H1','柱高 / 板底 Z','8','样件设定'),
          ('H2','PCB 厚度','1.6','样件设定'),('H3','盖板内表面 Z','32','样件设定'),
          ('H4','J1 名义安装高','13.8','原厂图，第 6 页'),('S1','PCB 四侧名义余量','2','样件设定'),
          ('S2','J1 名义凹入','9.4','27.4−18'),('S3','开孔包络外扩','2','样件设定'),
          ('C1','检查要求投影余量','0.5','样件检查条件'),('D1','四安装孔直径','3.2','样件设定'),
          ('D2','柱体外径（示意）','6','样件设定 / 紧固未定'),
          ('H5','C4 正常上限包络','18.2','原厂L公差＋样件间距'),('H6','C4 高料上限包络','27.7','不同物料工况 / 非实测')]
    for i,(code,label,value,source) in enumerate(rows):
        y=105+i*28
        line(1050,y+9,1638,y+9,'thin')
        txt(1060,y,code,12);txt(1140,y,label,12);txt(1375,y,value,12);txt(1470,y,source,11)
    txt(1060,590,'垂直尺寸链（数值为模型定义）',15,weight='600')
    txt(1060,622,'板顶 Z = H1 + H2 = 9.6',14)
    txt(1060,651,'J1 名义顶 Z = 9.6 + 13.8 = 23.4',14)
    txt(1060,680,'盖内名义余量 = 32 − 23.4 = 8.6',14)
    txt(1060,709,'J1 引脚端 Z = 9.6 − 3.5 = 6.1',14)
    txt(1060,742,'高度检查实际采用 assembly JSON 的 max_height，',12)
    txt(1060,767,'包括已声明的公差/离板间距；本图不是测试结论。',12)
    txt(1060,815,'未定义 / NOT ESTABLISHED',15,weight='600')
    for i,t in enumerate(['实体加工公差、材料与表面处理','支柱螺纹、盖板紧固、折弯与工艺展开','端子接线工具、线缆弯曲和真实装配','电子电路功能、热、电气与实体检验']):txt(1060,844+i*28,t,13)
    txt(295,730,'分解轴测 / EXPLODED SCHEMATIC',17,'middle','600')
    def project(x,y,z):return 60+2.6*x+1.1*y,970-.65*x+.65*y-3.9*z
    def poly(points,cls='obj',id_attr=''):
        put('<polygon '+id_attr+' points="'+' '.join(f'{x:.2f},{y:.2f}' for x,y in points)+'" class="'+cls+'"/>')
    poly([project(x,y,0) for x,y in [(0,0),(120,0),(120,100),(0,100)]],'surface')
    for x,y in holes_values():
        a,b=project(x,y,8);c,d=project(x,y,0);line(c,d,a,b,'thin')
        put(f'<ellipse cx="{a:.2f}" cy="{b:.2f}" rx="7.5" ry="3.6" class="obj"/>')
    poly([project(x,y,8) for x,y in [(20,20),(100,20),(100,80),(20,80)]],'surface')
    poly([project(x,y,9.6) for x,y in [(20,20),(100,20),(100,80),(20,80)]],'obj')
    # Terminal body is a nominal bounding box, not an imported vendor 3D model.
    for pts in [[(34.96,27.4,9.6),(45.12,27.4,9.6),(45.12,27.4,23.4),(34.96,27.4,23.4)],
                [(34.96,27.4,23.4),(45.12,27.4,23.4),(45.12,37.2,23.4),(34.96,37.2,23.4)]]:
        poly([project(*p) for p in pts],'surface')
    for component in sorted(component_envelopes(),key=lambda c:c['expected_global_anchor_mm'][1],reverse=True):
        if component['ref']=='J1':
            continue
        h=component['declared_max_height_mm']
        if h is None:
            continue  # Never convert unknown height to zero.
        x1,y1,x2,y2=component['illustrative_global_bbox_mm']
        for pts in [[(x1,y1,9.6),(x2,y1,9.6),(x2,y1,9.6+h),(x1,y1,9.6+h)],
                    [(x1,y1,9.6+h),(x2,y1,9.6+h),(x2,y2,9.6+h),(x1,y2,9.6+h)]]:
            poly([project(*p) for p in pts],'surface')
    put('<g id="lid-layer" transform="translate(0,-36)">')
    poly([project(x,y,32) for x,y in [(16.5,16.5),(103.5,16.5),(103.5,83.5),(16.5,83.5)]],'ghost')
    put('</g>')
    txt(55,1020,'分解间距仅为观察；盖板位置数值仍为 H3。',12)
    txt(820,752,'正面投影 / FRONT + HEIGHT SECTION',17,'middle','600')
    qx=lambda x:650+4*(x-18)
    qz=lambda z:960-4*z
    rect(qx(18),qz(0),84*4,1.5*4,'cut')
    rect(qx(16.5),qz(32),1.5*4,32*4,'cut');rect(qx(102),qz(32),1.5*4,32*4,'cut')
    rect(qx(16.5),qz(33.5),87*4,1.5*4,'cut')
    rect(qx(20),qz(9.6),80*4,1.6*4,'surface')
    for x in [25,95]:rect(qx(x-3),qz(8),6*4,8*4,'obj')
    rect(qx(34.96),qz(23.4),10.16*4,13.8*4,'surface')
    rect(qx(32.96),qz(25.4),14.16*4,17.8*4,'ghost')
    rect(qx(73.25),qz(27.8),10.5*4,18.2*4,'ghost')
    txt(qx(78.5),qz(18),'C4 / H5',12,'middle')
    txt(qx(48),qz(22),'J1 / H4',12)
    txt(qx(46),qz(28),'虚线：服务开口 U-Z 投影',12)
    dimv(qz(32),qz(0),1020,qx(102),qx(102),'H3')
    txt(650,1008,'盖板固定方式 TBD；未计算螺钉/工具/线缆干涉。',12)
    put('</svg>')
    return ''.join(out)


def holes_values():return MECHANICAL['standoffs']['global_holes'].values()


def write_model():
    svg=svg_model()
    (HERE/'数字装配模型.svg').write_text(svg,'utf-8')
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>CE-80x60 数字装配说明</title><style>*{box-sizing:border-box}body{margin:0;background:#eee;color:#222;font:14px/1.65 Arial,'Microsoft YaHei',sans-serif}.wrap{max-width:1800px;margin:24px auto;padding:0 22px}header{display:grid;grid-template-columns:2.4fr 1fr 1fr;gap:0;border:1px solid #222;background:#fff}header>div{padding:15px 18px;border-right:1px solid #777}header>div:last-child{border:0}h1{margin:0;font-size:27px;font-weight:500}p{margin:7px 0}small{color:#555}.toolbar{display:flex;align-items:center;gap:16px;padding:12px 0}.sheet{background:#fff;overflow:auto;border:1px solid #aaa}.sheet svg{display:block;width:100%;min-width:1100px;height:auto}footer{padding:18px 0 36px;color:#444}.notice{background:#fff;border-left:3px solid #555;padding:10px 16px;margin:14px 0}a{color:#333}input{accent-color:#555}</style><div class="wrap"><header><div><small>原创数字样件 / DIMENSIONED REFERENCE</small><h1>电控盒与 PCB 装配尺寸说明</h1><p>几何包络和来源可复核；不替代生产 CAD、工艺图或实体装配验收。</p></div><div>图号 CE-80x60-20261210<br>REV A · 2026-12-10<br>单位 mm · 屏幕比例不作为量测依据</div><div>板 80×60×1.6<br>四柱 H=8<br>盖内 Z=32<br>样件设定与原厂资料分别标记</div></header><div class="toolbar"><label>轴测盖板分解距离 <input id="explode" type="range" min="0" max="80" value="36"></label><span id="explode-value">36（图示单位，不改变参数）</span><button id="reset" type="button">复位视图</button></div><div class="sheet">'''+svg+'''</div><div class="notice">本图灰色元件块是已核库图元包围框与声明高度形成的示意包络，不是真实精确三维外形。位置是原生生成设计输入，须与实际回读核对；高度以 assembly JSON 为准，缺失不当零，不据图宣称装配通过。</div><footer><p>尺寸来源：J1 为 Phoenix Contact 1715721 原厂名义尺寸；板/壳/孔位/间隙为本次原创样件设定。14.3 等检查包络若采用建模余量，须在档案中另行说明，不是原厂最大公差。</p><p><a href="mechanical-dimensions.json">数字尺寸定义 JSON</a> · <a href="数字装配模型.svg">单独 SVG</a> · <a href="'''+html.escape(PHOENIX,quote=True)+'''">J1 原厂尺寸资料</a></p><p>未采购、未加工、未装配、未验证电气功能；没有调用旧 SW/CAD 互联或折弯模块。</p></footer></div><script>const e=document.getElementById('explode'),l=document.getElementById('lid-layer'),v=document.getElementById('explode-value');function draw(){l.setAttribute('transform','translate(0,-'+e.value+')');v.textContent=e.value+'（图示单位，不改变参数）'}e.addEventListener('input',draw);document.getElementById('reset').addEventListener('click',()=>{e.value=36;draw()});</script></html>'''
    (HERE/'数字装配模型.html').write_text(page,'utf-8')


def main():
    HERE.mkdir(parents=True,exist_ok=True)
    write_design_inputs();write_model()
    files=[p for p in HERE.iterdir() if p.is_file() and p.suffix.lower() in {'.dxf','.svg','.html','.json'}
           and p.name!='geometry-input-manifest.json']
    manifest={'schema':'original-digital-geometry-inputs/1','status':'input-specifications-not-test-results',
              'files':[{'file':p.name,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in sorted(files)]}
    (HERE/'geometry-input-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n','utf-8')
    print(json.dumps({'generated_inputs':len(files),'test_results_generated':False},ensure_ascii=False))


if __name__=='__main__':main()
