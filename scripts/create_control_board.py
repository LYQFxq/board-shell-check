"""Create an original native schematic/PCB sample via the installed official CLI.

The discovery phase only reads the public system component library. The build
phase will use explicit reviewed library identities; no UUID is invented.
Only an independently opened session is closed by this tool.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from board_shell.eda import _CLI, _snapshot_project, _file_hashes
from board_shell.core import ValidationError


def new_local_project(directory):
    """Only a local folder index is written; never call cloud createProject."""
    directory.mkdir()
    now=datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    metadata={
        'name':'ControlInterface5V', 'owner_uuid':'', 'creator_uuid':'',
        'created_at':now,'updated_at':now,'modifier_uuid':'',
        'content':'Original 5 V NE555 indicator/interface board for local enclosure checking; not fabrication validated',
        'archive':False,'cbb_project':0,'thumb':'','ticket':1,'g_ticket':1,
        'boards':[],'block_symbol_attrs_groups':{},'default_sheet':'','branch_uuid':'','pcb_count':0,
        'format':'folder','profile':{'boards':{},'schematics':{},'sheets':{},'pcbs':{},'panels':{},
                                     'blockSymbols':{},'owner':{'uuid':''},'simSchematics':{},'simulations':{}},
        'config':{'defaultSheet':'','settings':{}}
    }
    file=directory/'ControlInterface5V.eprj3'
    file.write_text(json.dumps(metadata,ensure_ascii=False,indent=2),'utf-8')
    return file


def canonical_snapshot(snapshot):
    result=json.loads(json.dumps(snapshot))
    result['components'].sort(key=lambda c:c['ref'])
    for component in result['components']:
        component['pins'].sort(key=lambda p:p['number'])
    result['standalone_pads'].sort(key=lambda p:p['id'])
    return result


def near_structure(a,b,tolerance=.00001):
    if isinstance(a,(int,float)) and isinstance(b,(int,float)) and not isinstance(a,bool) and not isinstance(b,bool):
        return math.isfinite(a) and math.isfinite(b) and abs(a-b)<=tolerance
    if isinstance(a,dict) and isinstance(b,dict):
        return a.keys()==b.keys() and all(near_structure(a[k],b[k],tolerance) for k in a)
    if isinstance(a,list) and isinstance(b,list):
        return len(a)==len(b) and all(near_structure(x,y,tolerance) for x,y in zip(a,b))
    return a==b


def verify_variant(result,reopened,options):
    before=canonical_snapshot(result['before']);after=canonical_snapshot(result['after'])
    reloaded=canonical_snapshot(reopened['snapshot'])
    if not near_structure(after,reloaded):
        raise ValidationError('Saved variant does not match its independently reopened native geometry.')
    if not near_structure(before['standalone_pads'],reloaded['standalone_pads']) or not near_structure(before['outlines'],reloaded['outlines']):
        raise ValidationError('Variant unexpectedly changed standalone mounting holes or board outline.')
    old={c['ref']:c for c in before['components']};new={c['ref']:c for c in reloaded['components']}
    if old.keys()!=new.keys():raise ValidationError('Variant component set changed.')
    for ref in old:
        if ref!=options.component and not near_structure(old[ref],new[ref]):
            raise ValidationError('Variant unexpectedly changed a non-target component: '+ref)
    a,b=old[options.component],new[options.component]
    expected=((a['rotation_deg']+options.rotate_deg)%360+360)%360
    if abs(b['rotation_deg']-expected)>.00001 or abs((b['x_mm']-a['x_mm'])-options.dx)>.003 or abs((b['y_mm']-a['y_mm'])-options.dy)>.003:
        raise ValidationError('Target placement readback does not match requested translation / EDA rotation.')
    if [p['number'] for p in a['pins']]!=[p['number'] for p in b['pins']]:
        raise ValidationError('Variant target pin set changed.')
    measured=[]
    for p,q in zip(a['pins'],b['pins']):
        if (p['net'],p['hole'],p['plated'])!=(q['net'],q['hole'],q['plated']):
            raise ValidationError('Variant target connectivity, hole type or plating changed.')
        ax,ay=p['x_mm']-a['x_mm'],p['y_mm']-a['y_mm']
        bx,by=q['x_mm']-b['x_mm'],q['y_mm']-b['y_mm']
        if abs(math.hypot(ax,ay)-math.hypot(bx,by))>.005:
            raise ValidationError('Variant distorted its component pin geometry.')
        if math.hypot(ax,ay)>.1:
            measured.append(math.degrees(math.atan2(ax*by-ay*bx,ax*bx+ay*by)))
        if options.rotate_deg%360==0 and (abs((q['x_mm']-p['x_mm'])-options.dx)>.003 or abs((q['y_mm']-p['y_mm'])-options.dy)>.003):
            raise ValidationError('Pure translation did not preserve every target pin offset.')
    result['reopened']=reloaded
    result['saved_and_reopened']=True
    result['only_requested_component_changed']=True
    result['mounting_holes_and_board_outline_unchanged']=True
    result['target_pin_nets_and_hole_types_unchanged']=True
    result['measured_pad_rotation_ccw_deg']=measured
    result['local_native_project_saved']=True


def invoke_phase(options):
    work = options.work_dir.resolve()
    work.mkdir(parents=True, exist_ok=True)
    runtime = Path(tempfile.mkdtemp(prefix='native-control-', dir=work))
    cli = _CLI(options.cli, runtime)
    session_id = None
    result = None
    generated_project = None
    source_before = None
    try:
        args = ['open', '--headless', 'true']
        payload = {'phase': options.phase}
        if options.phase in ('build','variant'):
            target=options.project_dir.resolve()
            if target.exists() and (not target.is_dir() or any(target.iterdir())):
                raise ValidationError('Project destination is not empty. Choose a new independent directory; no existing project is overwritten.')
        if options.phase == 'build':
            if options.design is None or not options.design.is_file():
                raise ValidationError('Build requires --design with explicit reviewed real component library identities and pin nets.')
            design=json.loads(options.design.read_text('utf-8-sig'))
            if not isinstance(design,dict) or not design.get('components'):
                raise ValidationError('The reviewed design does not contain components.')
            generated_project=new_local_project(runtime/'project')
            args += ['--path',str(generated_project)]
            payload['design']=design
        elif options.phase=='variant':
            if options.source_project is None or not options.source_project.is_file():
                raise ValidationError('Variant requires --source-project pointing to the original native local project.')
            source=options.source_project.resolve()
            if target==source.parent or source.parent in target.parents or target in source.parents:
                raise ValidationError('Variant destination must be an independent sibling / outside directory, never inside or containing its source.')
            source_before=_file_hashes(source)
            generated_project,_,_=_snapshot_project(source,runtime)
            args+=['--path',str(generated_project)]
            payload.update(component=options.component,rotate_deg=options.rotate_deg,dx_mm=options.dx,dy_mm=options.dy)
            if options.pcb:payload['pcb_id']=options.pcb
        opened = cli.run(args)
        if not isinstance(opened, dict) or not opened.get('sessionId'):
            raise ValidationError('The CLI did not return a new independent session.')
        session_id = str(opened['sessionId'])
        if generated_project is not None and Path(opened.get('path','')).resolve()!=generated_project.resolve():
            raise ValidationError('The opened session path does not match the freshly generated local project. No component APIs were invoked.')
        if options.query:
            payload['queries'] = options.query
        result = cli.run(['invoke', '--session', session_id, '--code-file',
                          Path(__file__).resolve().parent / 'js' / 'create_control_board.js',
                          '--args', json.dumps(payload, ensure_ascii=False, separators=(',', ':')),
                          '--timeout', '360000'], timeout=390)
    finally:
        if session_id is not None:
            cli.run(['session', 'close', '--session', session_id, '--destroy', 'true'], timeout=30)
    if options.phase=='variant':
        reopened_session=None
        try:
            opened=cli.run(['open','--path',str(generated_project),'--headless','true'])
            if not isinstance(opened,dict) or not opened.get('sessionId'):
                raise ValidationError('Variant reopen did not return an independent session.')
            reopened_session=str(opened['sessionId'])
            inspected=cli.run(['invoke','--session',reopened_session,'--code-file',
                Path(__file__).resolve().parent/'js'/'create_control_board.js',
                '--args',json.dumps({'phase':'inspect','pcb_id':result['after']['pcb_id']},separators=(',',':')),
                '--timeout','60000'],timeout=75)
            verify_variant(result,inspected,options)
        finally:
            if reopened_session is not None:
                cli.run(['session','close','--session',reopened_session,'--destroy','true'],timeout=30)
        if source_before!=_file_hashes(options.source_project):
            raise ValidationError('Original normal project bytes changed during copied variant creation.')
        result['original_source_unchanged']=True
    if options.phase in ('build','variant'):
        if not isinstance(result,dict) or result.get('local_native_project_saved') is not True:
            raise ValidationError('Native build did not confirm saved local schematic and PCB.')
        if not any((generated_project.parent/'sch').rglob('*.esch2')) or not any((generated_project.parent/'pcb').glob('*.epcb2')):
            raise ValidationError('Native build did not produce both associated schematic and PCB files on disk.')
        metadata=json.loads(generated_project.read_text('utf-8-sig'))
        for key in ('owner_uuid','creator_uuid','modifier_uuid'):
            if key in metadata:metadata[key]=''
        if isinstance(metadata.get('profile',{}).get('owner'),dict):
            metadata['profile']['owner']['uuid']=''
        generated_project.write_text(json.dumps(metadata,ensure_ascii=False,indent=2),'utf-8')
        target=options.project_dir.resolve()
        target.mkdir(parents=True,exist_ok=True)
        shutil.copytree(generated_project.parent,target,dirs_exist_ok=True)
        result['native_files']={p.relative_to(target).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                                for p in sorted(target.rglob('*')) if p.is_file()}
        result['note']=('Native schematic and logical PCB pin nets generated; copper routing, power test and manufacture remain unvalidated.'
            if options.phase=='build' else 'Only requested component placement in an independent copied PCB was modified, saved and reopened; original normal project unchanged. No copper routing or electrical acceptance added.')
    destination = options.output.resolve()
    if destination.suffix.lower()!='.json':
        raise ValidationError('Phase output must be a .json evidence file, never a native engineering file.')
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), 'utf-8')
    print(json.dumps({'phase': options.phase, 'written': destination.name, 'ok': True}, ensure_ascii=False))
    return result


def main():
    parser = argparse.ArgumentParser(description='Public library discovery and native control-board sample generation.')
    parser.add_argument('--phase', choices=('discover','build','variant'), default='discover')
    parser.add_argument('--cli', default='E:/电脑软件/lceda-pro/lceda-pro.exe')
    parser.add_argument('--output', type=Path, default=ROOT/'samples'/'control-board-family'/'library-discovery.json')
    parser.add_argument('--work-dir', type=Path, default=ROOT/'work'/'control-board-generation')
    parser.add_argument('--query', action='append', help='Optional public-library search terms, repeatable.')
    parser.add_argument('--design',type=Path,help='Reviewed component identities, actual pin nets and physical placements for build.')
    parser.add_argument('--project-dir',type=Path,default=ROOT/'samples'/'control-board-family'/'normal',help='New independent native project folder; nonempty destinations refused.')
    parser.add_argument('--source-project',type=Path,help='Original eprj3 copied for variant; never opened for writing.')
    parser.add_argument('--pcb',help='Explicit PCB UUID for variant if source contains multiple PCB documents.')
    parser.add_argument('--component',default='J1',help='Unique native component designator to change in copied PCB.')
    parser.add_argument('--rotate-deg',type=float,default=0,help='EDA component rotation delta, multiple of 90 degrees.')
    parser.add_argument('--dx',type=float,default=0,help='Component anchor X translation in millimetres.')
    parser.add_argument('--dy',type=float,default=0,help='Component anchor Y translation in millimetres.')
    options=parser.parse_args()
    try:
        invoke_phase(options)
    except (ValidationError, OSError, ValueError) as exc:
        print('Control-board phase failed: '+str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
