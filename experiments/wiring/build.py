"""Rebuild the offline wiring study from the A/B layout with the application itself."""
import argparse
import base64
import struct
import hashlib
import json
import sys
from copy import deepcopy
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SAMPLES = ROOT / 'samples' / 'layout'
sys.path.insert(0, str(ROOT / 'src'))
from board_shell import __version__
from board_shell.layout_project import open_plan, assert_current, make_plan, assess
from board_shell.layout_solve import solve
from board_shell.module_library import catalog, read_catalog


def reference():
    scene, seed = open_plan(SAMPLES / 'triad.json', read_catalog(SAMPLES / 'modules.json'), SAMPLES / 'dual')
    parts = catalog(seed['parts'])
    search = solve(scene, parts, seed['placements'], seed['rules'], seed['step'], cooling=seed['cooling'])
    if not search['options']:
        raise ValueError('三面共壳案例没有可复核的组合，请先检查样件。')
    plan = make_plan(scene, parts, search['options'][0]['placements'], seed['rules'], seed['step'], seed['cooling'])
    return scene, plan


def scene_data():
    scene, plan = reference()
    result = assess(scene, plan)
    if not result['passed']:
        raise ValueError('原始排布未通过，请先处理元件与壳体冲突。')
    fixed = list(scene['fixed'])
    camera = next(m for m in result['members'] if m['id'] == 'LENS')
    for item in result['members']:
        if item is not camera:
            for i, box in enumerate([item['box'], *item['service']]):
                name = item['id'] + ('/S' + str(i) if i else '')
                fixed.append(dict(board='', ref=name, box=box, gap=0, disk=None))
    assert_current(scene)
    return dict(schema='shell-wire-lab/v1', version=__version__, units='mm', gap=plan['rules']['gap'],
                sources=scene['sources'], shell=scene['box'], camera=camera, fixed=fixed, plan=plan,
                cases=change_cases(scene, plan, camera))

def variants(plan):
    """Single source for the wire page and the portable desktop examples."""
    def module(p):
        return next(c for c in p['parts']['parts'] if c['id'] == 'CAM44')

    side = [22, -4, 3, 30, 4, 4]
    back = [-4, -15, 7, 4, -6, 7.6]
    trials = {'A00': [], 'A01': [], 'A02': [], 'A03': [],
              'C00': [side], 'C01': [back], 'C02': [[-4, -15, 7, 4, -6, 8.2]],
              'C03': [[-30, -4, 3, -22, 4, 4]], 'C04': [back]}
    for name, service in trials.items():
        item = deepcopy(plan)
        if name.startswith('C'):
            module(item)['service'] = [side]
        item['baseline'] = deepcopy({k: item[k] for k in ('parts', 'placements')})
        m = module(item)
        m['service'] = service
        if name == 'A01':
            m['holes'].reverse()
        if name == 'A02':
            next(p for p in item['placements'] if p['id'] == 'LENS')['turn'] = 180
        if name in ('A03', 'C04'):
            m['cuts'][0][0] += .25
        yield name,item


def change_cases(scene, plan, origin):
    """Keep identity-based layout changes separate from the machined hole set."""
    cases = {}
    for name,item in variants(plan):
        tested = assess(scene, item)
        after = next(c for c in tested['members'] if c['id'] == 'LENS')
        move = [a - b for a, b in zip(after['cuts'][0][:2], origin['cuts'][0][:2])]
        cases[name] = dict(passed=tested['passed'], issues=tested['issues'], changes=len(tested['changes']),
                           movement=move, service=after['service'],
                           same_holes=origin['face'] == after['face'] and sorted(after['holes']) == sorted(origin['holes']))
    return cases

def thermal_variants():
    scene, seed = open_plan(SAMPLES/'thermal.json', read_catalog(SAMPLES/'modules.json'), SAMPLES/'dual')
    parts = catalog(seed['parts'])
    candidates = solve(scene, parts, seed['placements'], seed['rules'], seed['step'], cooling=seed['cooling'])
    if len(candidates['options'])!=3:
        raise ValueError('缺少原五面风扇案例的第三个候选位置。')
    plan = make_plan(scene, parts, candidates['options'][2]['placements'], seed['rules'],
                     seed['step'], seed['cooling'])
    host = next(p for p in plan['parts']['parts'] if p['id']=='CAM44')
    host['service'] = [[22.,-4.,3.,30.,4.,4.]]
    plan['baseline'] = deepcopy({key:plan[key] for key in ('parts','placements')})
    for case,speed,watts in [('T01',100,16.8),('T02',85,16.8),('T03',85,14),('T04',85,16.8)]:
        current = deepcopy(plan)
        current['cooling']['system'].update(media='150',area_mm2=2400.,factor=1.5,loss_pa_b=6.,
                                            speed_pct=speed,watts_b=watts)
        camera = next(p for p in current['parts']['parts'] if p['id']=='CAM44')
        camera['service'] = [[-30.,-4.,3.,-22.,4.,4.]]
        if case=='T04':
            camera['cuts'][0][0]+=.25
            camera['service']=[[-4.,-15.,7.,4.,-6.,8.2]]
        yield case,scene,current


def write_projects(path):
    from board_shell.design_project import open_project, save_project
    from board_shell.layout_reuse import output_allowed
    from board_shell.layout_project import decode
    from itertools import chain
    import tempfile
    labels = dict(A00='原安装片', A01='孔序重排', A02='四孔对齐镜头错窗', A03='镜头窗右移',
                  C00='原右出预留', C01='背部净距不足', C02='背部干涉', C03='接线改到左边', C04='错窗与净距不足',
                  T01='五面换线满速', T02='原壳降至百分之八十五', T03='降速与减热', T04='错窗干涉与风量不足')
    if path.exists():
        raise FileExistsError(path)
    path.parent.mkdir(exist_ok=True,parents=True)
    scene,base = reference()
    index={}
    with tempfile.TemporaryDirectory(dir=path.parent,prefix='.cases-') as tmp:
        staging=Path(tmp)/'samples'
        staging.mkdir()
        for name,space,plan in chain(((k,scene,p) for k,p in variants(base)),thermal_variants()):
            plan['reuse']=dict(required=True,hole=.30,edge=0.)
            _, plan=decode(plan,{},SAMPLES/'dual')
            filename=f'{name}-{labels[name]}.bscproj'
            fan=name in ('T01','T02','T03')
            sample=staging/filename
            save_project(sample,space,plan,selected='FAN1' if fan else 'LENS',face='top' if fan else 'bottom')
            with open_project(sample) as loaded:
                report=assess(loaded.scene,loaded.plan)
                air=report['cooling'].get('thermal',{})
                index[name]=dict(project=filename,mechanical=report['passed'],drawings=output_allowed(report),
                                 features=len(report['reuse']['rows']),window_or_hole_changes=report['reuse']['blocking'],
                                 thermal=air.get('status','not_evaluated'),air_rise_k={
                                     row['board']:row['rise_k'] for row in air.get('cases',[])},physical_test=False)
        (staging/'cases.json').write_text(json.dumps(index,indent=2,ensure_ascii=False)+'\n','utf8')
        staging.rename(path)
    print('已生成并读回',len(index),'个独立设计工程。')


def snapshot():
    scene = scene_data()
    value = json.dumps(scene, ensure_ascii=False, allow_nan=False, separators=(',', ':'), sort_keys=True)
    shape = value.replace('<', r'\u003c').replace('>', r'\u003e').replace('&', r'\u0026')
    ico = (ROOT / 'assets' / 'workbench.ico').read_bytes()
    for i in range(struct.unpack_from('<H', ico, 4)[0]):
        w, h, size, off = struct.unpack_from('<BB6xII', ico, 6 + i * 16)
        if w == h == 128 and ico[off:off+4] == b'\x89PNG':
            brand = base64.b64encode(ico[off:off+size]).decode('ascii')
            break
    else:
        raise ValueError('品牌图标缺少 128 px PNG 图层。')
    script = 'globalThis.CableScene = ' + shape + ';\n'
    script += 'globalThis.CableBrand = "data:image/png;base64,' + brand + '";\n'
    return script.encode('utf-8')


def write_snapshot(path):
    value = snapshot()
    with path.open('xb') as output:
        output.write(value)

def checked_data():
    content = snapshot()
    if (HERE / 'scene.js').read_bytes().replace(b'\r\n', b'\n') != content:
        raise ValueError('快照与应用的排布数据不同，请先检查安装片和 A/B 复核记录。')
    return content


def bundle(path):
    if path.suffix.lower() != '.html':
        raise ValueError('请使用新的 .html 文件名。')
    scene = checked_data().decode('utf-8')
    html = (HERE / 'index.html').read_text('utf-8')
    css = (HERE / 'style.css').read_text('utf-8')
    html = html.replace('<link rel="stylesheet" href="style.css">', '<style>' + css + '</style>')
    for stem in ['scene', 'route', 'view']:
        payload = scene if stem == 'scene' else (HERE / (stem + '.js')).read_text('utf-8')
        if '</script' in payload.lower():
            raise ValueError('内嵌脚本结束标记冲突。')
        html = html.replace(f'<script src="{stem}.js"></script>', '<script>' + payload + '</script>')
    if '<script src=' in html or 'href="style.css"' in html:
        raise ValueError('单文件仍有外部依赖。')
    with path.open('x', encoding='utf-8', newline='\n') as out:
        out.write(html)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description='复核 A/B 换型试验数据，或生成可单独打开的离线页。')
    group = p.add_mutually_exclusive_group()
    group.add_argument('--output', type=Path, help='新的 HTML 文件路径')
    group.add_argument('--snapshot', type=Path, help='新的 JS 快照路径，供对照')
    group.add_argument('--projects', type=Path, help='保存含双板复核依据的独立设计案例，新目录')
    args = p.parse_args()
    if args.projects:
        write_projects(args.projects)
    elif args.output:
        bundle(args.output)
        print('已生成离线试验页', args.output.name)
    elif args.snapshot:
        write_snapshot(args.snapshot)
    else:
        print('现场复算与快照一致', hashlib.sha256(checked_data()).hexdigest())
