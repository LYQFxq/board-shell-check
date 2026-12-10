"""Author declared digital assembly inputs; never generate test outcomes."""
from pathlib import Path
from copy import deepcopy
import json
import re

HERE = Path(__file__).resolve().parent
PHOENIX = 'https://www.phoenixcontact.com/en-us/products/printed-circuit-board-terminal-mkds-15-2-508-1715721?type=pdf'
JST = 'https://www.jst-mfg.com/product/pdf/eng/eXH.pdf'
FR = 'https://mediap.industry.panasonic.eu/assets/imported/industrial.panasonic.com/cdbs/www-data/pdf/RDF0000/RDF0000C1266.pdf'


def native_footprint_bindings():
    """Read only the final PCB document's ATTRs; embedded library IDs differ."""
    source=HERE.parent/'control-board-family'/'normal'/'pcb'/'PCB1.epcb2'
    records=[];active=False;found=False
    for line in source.read_text('utf-8-sig').splitlines():
        if '||' not in line:
            continue
        header,body=line.split('||',1)
        head=json.loads(header)
        if head.get('type')!='DOCHEAD' and not (active and head.get('type')=='ATTR'):
            continue
        data=json.loads(body[:-1] if body.endswith('|') else body)
        if head.get('type')=='DOCHEAD':
            active=data.get('docType')=='PCB'
            if active:
                records=[];found=True
        elif active:
            records.append((head,data))
    if not found:
        raise ValueError('Native sample has no saved PCB document')
    attrs={}
    for head,data in records:
        if head.get('type')!='ATTR' or data.get('key') not in {'Designator','Footprint'}:
            continue
        parent=data.get('parentId')
        if not parent:
            continue
        entry=attrs.setdefault(parent,{})
        key=data['key']
        if key in entry and entry[key]!=data.get('value'):
            raise ValueError('Conflicting component attribute in native sample')
        entry[key]=data.get('value')
    refs={}
    for entry in attrs.values():
        if 'Designator' not in entry:
            continue
        ref,footprint=entry['Designator'],entry.get('Footprint')
        if not ref or ref in refs or not isinstance(footprint,str) or not re.fullmatch(r'[0-9a-fA-F]{16}',footprint):
            raise ValueError('Native REF/local footprint binding missing or ambiguous')
        refs[ref]=footprint
    return refs


def profile(height, title, notes, url=None):
    source = {'kind': 'assembly_spec', 'title': title, 'notes': notes}
    if url:
        source['url'] = url
    return {'max_height_mm': height, 'side': 'top', 'source': source}


def normal():
    profiles = {
        'U1': profile(5.5, 'NE555P：本次数字样件安装包络5.5 mm', '助手样件设定，非原厂最大公差或实测高度；包含本样件声明的安装间距。'),
        'J1': profile(14.3, 'MKDS1,5/2-5,08 1715721：13.8名义安装高＋0.5样件建模余量',
                      '13.8来自原厂第4/6页；未确认其制造高度公差。0.5为助手样件设定，不声称物理最大高度保证。原生器件C5183929，footprint原点是两脚中点。', PHOENIX),
        'J2': profile(10.3, 'JST XH：9.8名义组合高度＋0.5样件建模余量',
                      '原厂XH资料的9.8为配合连接后的组合高度，不等同裸针座高度；0.5是样件设定。只作本次数值包络，未验证配合件或插拔操作。', JST),
        'C4': profile(18.2, 'Panasonic EEU-FR1C102B：16＋1.5＋0.7＝18.2 mm',
                      'EEUFR1C102系列名义Ø10×16、pitch5；FR图L≤16允许+1.5。离板间距0.5±0.2为助手样件设定，采用上限0.7。不是电气功能或实体安装验证。', FR),
    }
    for ref, value, part in [('R1','10k','C25804'),('R2','100k','C25803'),('R3','1k','C21190'),('R4','1k','C21190')]:
        profiles[ref] = profile(1.0, f'{ref} {value} 0603（{part}）：数字样件包络1.0 mm',
                                '助手样件设定，未读取该具体料号制造高度公差；不是从丝印或缺失字段猜测为0。')
    for ref, part in [('C1','CL10A106KP8NNNC/C19702'),('C2','0603B103K500NT/C57112'),('C3','CC0603KRX7R9BB104/C14663')]:
        profiles[ref] = profile(1.2, f'{ref} {part}：数字样件包络1.2 mm',
                                '助手样件设定，非原厂最大公差或实测高度；与本次原生0603组件REF逐项关联。')
    for ref in ['D1','D2']:
        profiles[ref] = profile(10.0, f'{ref} WP7113ID/C6926004：数字样件安装包络10.0 mm',
                                '助手样件设定并包括本样件声明的离板间距；未声称已核验灯体制造公差、实际焊装或面板突出量。')
    bindings=native_footprint_bindings()
    if set(bindings)!=set(profiles):
        raise ValueError('Height-profile REF set differs from saved native PCB')
    for ref,entry in profiles.items():
        entry['footprint_id']=bindings[ref]
    return {
        'schema': 'board-shell-assembly/1', 'units': 'mm',
        'stack': {'base_z_mm':0, 'standoff_mm':8, 'pcb_thickness_mm':1.6, 'lid_inner_z_mm':32,
                  'required_top_clearance_mm':1, 'required_bottom_clearance_mm':1},
        'component_profiles': dict(sorted(profiles.items())),
        'walls': [{'id':'front', 'anchor_xy_mm':[0,18], 'outward_xy':[0,-1], 'u_axis_xy':[1,0],
                   'openings_dxf':'side-front.dxf'}],
        'ports': [{'id':'J1', 'component_ref':'J1', 'wall_id':'front', 'datum_local_xy_mm':[0,-4.6],
                   'outward_local_xy':[0,-1], 'u_axis_local_xy':[1,0], 'u_limits_mm':[-5.08,5.08],
                   'z_limits_mm':[0,13.8], 'opening_layer':'PORT_J1', 'required_clearance_mm':0.5,
                   'recess_limits_mm':[0,12],
                   'source': {'kind':'assembly_spec', 'title':'Phoenix1715721名义正面包络＋本样件服务开口条件', 'url':PHOENIX,
                              'notes':'真实库组件原点是两脚中点。datum=(0,-4.6)，0°进线朝-Y；u±5.08和z0..13.8为原厂名义面包络，至少0.5的投影余量为样件要求。此投影不保证电缆、螺丝刀、手指或真实接线路径可达。'}}],
    }


def write(filename, data):
    (HERE/filename).write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+'\n', 'utf-8')


def main():
    base = normal()
    write('assembly-normal.json', base)
    low = deepcopy(base);low['stack']['lid_inner_z_mm']=22
    write('assembly-low-lid.json', low)
    bad = deepcopy(base);bad['walls'][0]['openings_dxf']='side-front-bad-opening.dxf'
    write('assembly-bad-opening.json', bad)
    missing = deepcopy(base);missing['component_profiles']['U1']['max_height_mm']=None
    missing['component_profiles']['U1']['source']['title']='U1：高度资料缺失负例'
    missing['component_profiles']['U1']['source']['notes']='故意缺少U1高度的负例。真实未知，不得按0或忽略该REF后给全板通过。'
    write('assembly-missing-height.json', missing)
    tall = deepcopy(base)
    tall['component_profiles']['C4']=profile(27.7, 'Panasonic EEUFR1C152L：25＋2.0＋0.7＝27.7 mm',
        '不同物料的数字改版工况：EEUFR1C152L 1500µF16V名义Ø10×25、pitch5；FR图L≥20允许+2.0。样件离板间距上限0.7。并非同料号被拉高，也未证明其与1000µF料电气可替代。', FR)
    tall['component_profiles']['C4']['footprint_id']=base['component_profiles']['C4']['footprint_id']
    write('assembly-tall-cap.json', tall)
    rotated = deepcopy(base)
    rotated['walls']=[{'id':'right', 'anchor_xy_mm':[82,0], 'outward_xy':[1,0], 'u_axis_xy':[0,1],
                       'openings_dxf':'side-right-rotated90.dxf'}]
    rotated['ports'][0]['wall_id']='right'
    rotated['ports'][0]['source']['notes'] += ' 适用主板逆时针90°、平移(80,20)及对应旋转盒；原前面转为右面。'
    write('assembly-rotated90.json', rotated)
    print(json.dumps({'authored_assembly_variants':6,'profile_refs':list(base['component_profiles']),
                      'J1_native_origin_datum':[0,-4.6],'test_outcomes_generated':False},ensure_ascii=False))


if __name__=='__main__':main()
