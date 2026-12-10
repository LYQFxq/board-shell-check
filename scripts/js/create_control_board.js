// Native JLCEDA-only creation helper for the original 5 V control-board sample.
// No cloud project, upload, personal-library writes, or global mode changes.
const options = __CLI__.args || {};
const pause = ms => new Promise(resolve => eda.sys_Timer.setTimeoutTimer('control-board-' + Math.random(), ms, resolve));

if (options.phase === 'discover') {
    // Keep the first probe minimal. The installed batch endpoint has returned a
    // backend schema error, so use the documented legacy system-library APIs.
    const queries = options.queries || ['NE555P', '1715721'];
    const groups=[];
    for (const query of queries) {
        let devices=[],errorText='';
        for(let attempt=0;attempt<3;attempt++) {
            try {
                if(query==='NE555P'||/^C\d+$/.test(query)) {
                    const exact=await eda.lib_Device.getByLcscIds(query==='NE555P'?'C46749':query);
                    if(exact) devices=Array.isArray(exact)?exact:[exact];
                }
                if(!devices.length) devices=await eda.lib_Device.search(query,undefined,undefined,undefined,3,1);
                if(!Array.isArray(devices)) throw new Error('Legacy library search did not return an array');
                errorText=''; break;
            } catch(error) {
                errorText=error.message||String(error);
                if(attempt<2) await pause(1000);
            }
        }
        groups.push({wd:query,total:devices.length,devices,error:errorText});
    }
    const results = [];
    for (const group of groups) {
        const candidates = [];
        for (const candidate of group.devices) {
            const detail = await eda.lib_Device.get(candidate.uuid,candidate.libraryUuid);
            if (!detail) { candidates.push({candidate,error:'Device detail unavailable'}); continue; }
            const symbol = detail.association?.symbol;
            const footprint = detail.association?.footprint;
            let symbolGeometry, footprintGeometry;
            const errors=[];
            if (symbol?.uuid && symbol?.libraryUuid) {
                try { symbolGeometry=await eda.lib_Symbol.getGeometry(symbol.uuid,symbol.libraryUuid,detail.subPartNames?.[0]); }
                catch(error) { errors.push('symbol: '+(error.message||String(error))); }
            }
            if (footprint?.uuid && footprint?.libraryUuid) {
                try { footprintGeometry=await eda.lib_Footprint.getGeometry(footprint.uuid,footprint.libraryUuid); }
                catch(error) { errors.push('footprint: '+(error.message||String(error))); }
            }
            candidates.push({candidate,detail,symbolGeometry,footprintGeometry,errors});
        }
        results.push({query:group.wd,total:group.total,candidates,error:group.error});
    }
    return {schema:'board-shell-control-board/discovery-1',phase:'discover',
        queries:results,scope:'Public system-library read-only discovery; no project written'};
}

if (!['build','variant','inspect'].includes(options.phase)) throw new Error('phase must be discover, build, variant or inspect');
const unwrap=(result,label)=>{
    if(!result || result.ok!==true) throw new Error(label+': '+JSON.stringify(result?.error||result));
    return result.value;
};
async function waitUntil(read,valid,label,budget=20000) {
    const deadline=Date.now()+budget; let value,lastError;
    do {
        try { value=await read(); if(valid(value)) return value; }
        catch(error) {lastError=error.message||String(error);}
        await pause(250);
    } while(Date.now()<deadline);
    throw new Error(label+' did not become ready'+(lastError?': '+lastError:'')+
        '; last snapshot='+JSON.stringify(value).slice(0,1400));
}
async function openReady(id) {
    const tab=await eda.dmt_EditorControl.openDocument(id);
    if(!tab) throw new Error('Document could not be opened: '+id);
    await waitUntil(()=>eda.dmt_EditorControl.waitForDocumentReady(tab,1000),x=>x===true,'document',20000);
    return tab;
}
if(options.phase==='variant'||options.phase==='inspect') {
    const pcbs=await waitUntil(async()=>{
        await eda.dmt_Project.waitForReady(undefined,1000);
        return eda.dmt_Pcb.getAllPcbsInfo();
    },x=>Array.isArray(x)&&x.length>0,'variant PCB list');
    let pcbId=options.pcb_id;
    if(!pcbId) {
        if(pcbs.length!==1) throw new Error('Variant source has multiple PCBs; explicitly select pcb_id');
        pcbId=pcbs[0].uuid;
    }
    if(!pcbs.some(p=>p.uuid===pcbId)) throw new Error('Variant selected PCB is absent');
    await openReady(pcbId);
    async function capture() {
        const components=[],componentPinIds=new Set();
        for(const c of await eda.pcb_PrimitiveComponent.getAll()) {
            const pins=await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId());
            for(const pin of pins||[]) componentPinIds.add(pin.getState_PrimitiveId());
            components.push({ref:c.getState_Designator(),id:c.getState_PrimitiveId(),
                x_mm:c.getState_X()*.0254,y_mm:c.getState_Y()*.0254,rotation_deg:c.getState_Rotation(),
                pins:(pins||[]).map(p=>({id:p.getState_PrimitiveId(),number:p.getState_PadNumber(),net:p.getState_Net(),
                    x_mm:p.getState_X()*.0254,y_mm:p.getState_Y()*.0254,hole:p.getState_Hole(),plated:p.getState_Metallization()}))});
        }
        const standalone=(await eda.pcb_PrimitivePad.getAll()).filter(p=>!componentPinIds.has(p.getState_PrimitiveId())).map(p=>({id:p.getState_PrimitiveId(),name:p.getState_PadNumber(),
            x_mm:p.getState_X()*.0254,y_mm:p.getState_Y()*.0254,hole:p.getState_Hole(),plated:p.getState_Metallization()}));
        const outlines=(await eda.pcb_PrimitivePolyline.getAll(undefined,11)).map(p=>p.getState_Polygon().getSource());
        return {pcb_id:pcbId,components,standalone_pads:standalone,outlines};
    }
    const before=await capture();
    if(options.phase==='inspect') return {schema:'board-shell-control-board/native-inspection-1',snapshot:before};
    const ref=options.component||'J1',matches=before.components.filter(c=>c.ref===ref);
    if(matches.length!==1) throw new Error('Target component designator is not unique: '+ref);
    const target=matches[0];
    const dx=Number(options.dx_mm||0),dy=Number(options.dy_mm||0),delta=Number(options.rotate_deg||0);
    if(![dx,dy,delta].every(Number.isFinite)||!Number.isInteger(delta/90)||(!dx&&!dy&&!delta)) throw new Error('Variant requires a finite translation or a multiple-of-90 EDA rotation');
    const angle=((target.rotation_deg+delta)%360+360)%360;
    const moved=await eda.pcb_PrimitiveComponent.modify(target.id,
        {x:(target.x_mm+dx)/.0254,y:(target.y_mm+dy)/.0254,rotation:angle});
    if(!moved||!(await eda.pcb_Document.save())) throw new Error('Native copied component move/save failed');
    const info=await eda.dmt_Project.getCurrentProjectInfo();
    unwrap(await eda.sch_SourceDocument.waitForPersistReady({projectId:info.uuid,timeoutMs:60000}),'variant persist');
    const after=await capture();
    return {schema:'board-shell-control-board/native-variant-1',phase:'variant',component:ref,
        requested:{dx_mm:dx,dy_mm:dy,eda_rotation_delta_deg:delta},before,after,
        note:'Only the copied PCB component placement was changed; schematic/net identities and original normal project remain untouched.'};
}
const design=options.design;
if(!design || !Array.isArray(design.components) || !design.components.length) throw new Error('Explicit reviewed component design is required');
const project=await waitUntil(()=>eda.dmt_Project.getCurrentProjectInfo(),x=>!!x?.uuid,'local project');
const initialPersistence=unwrap(await eda.sch_SourceDocument.waitForPersistReady({projectId:project.uuid,timeoutMs:30000}),'local project persistence');
if(initialPersistence.notApplicable) throw new Error('Refused a non-folder project: this generator only writes its explicitly opened local eprj3');
// A newly opened empty .eprj3 is asynchronously bootstrapped by the client with
// its default Board/SCH/PCB. Do not race that initialization by creating a
// second schematic. Reuse only the unique documents in our fresh local seed.
const startup=await waitUntil(async()=>{
    await eda.dmt_Project.waitForReady(undefined,1000);
    return {pcbs:await eda.dmt_Pcb.getAllPcbsInfo(),
            schematics:await eda.dmt_Schematic.getAllSchematicsInfo(),
            pages:await eda.dmt_Schematic.getAllSchematicPagesInfo()};
},state=>state?.pcbs?.length===1&&state?.schematics?.length===1&&
    state?.pages?.filter(p=>p.parentSchematicUuid===state.schematics[0].uuid).length===1,
    'new local project default SCH/PCB initialization',30000);
const schematicId=startup.schematics[0].uuid;
const schematic={...startup.schematics[0],page:startup.pages.filter(p=>p.parentSchematicUuid===schematicId)};
const pcbId=startup.pcbs[0].uuid;
let boardName=schematic.parentBoardName;
if(!boardName || boardName!==startup.pcbs[0].parentBoardName) {
    boardName=await eda.dmt_Board.createBoard(schematicId,pcbId);
    if(!boardName) throw new Error('Native schematic/PCB Board association failed');
}
await waitUntil(()=>eda.dmt_Project.waitForReady(project.uuid,1000),x=>x===true,'Board tree');
const identity={projectId:project.uuid,schematicName:schematic.name,pageName:schematic.page[0].name};
const created=[];
const expectedNets=new Map();
const corridors=new Set();
for(let index=0;index<design.components.length;index++) {
    const item=design.components[index];
    if(!item.ref || !item.library?.uuid || !item.library?.libraryUuid || !item.library?.name || !item.pin_nets) {
        throw new Error('Incomplete explicit library identity or pin net mapping for '+item.ref);
    }
    const actual=await eda.lib_Device.get(item.library.uuid,item.library.libraryUuid);
    if(!actual || actual.name!==item.library.name) throw new Error('Library identity no longer matches reviewed part '+item.ref);
    const association=actual.association;
    if(!association?.symbol?.uuid || !association?.footprint?.uuid) throw new Error('Part lacks a real linked symbol or footprint: '+item.ref);
    const symbolGeometry=await eda.lib_Symbol.getGeometry(association.symbol.uuid,association.symbol.libraryUuid,actual.subPartNames?.[0]);
    if(!symbolGeometry?.pins?.length) throw new Error('Part symbol pin geometry unavailable: '+item.ref);
    const placement=item.schematic||{x:300+index*240,y:800,rotation:0};
    const result=unwrap(await eda.sch_SourcePrimitiveComponent.add({...identity,
        libraryUuid:item.library.libraryUuid,name:item.library.name,x:placement.x,y:placement.y,
        designator:item.ref,rotation:placement.rotation||0,mirror:false,
        properties:{Designator:item.ref,Value:item.value||item.library.name}}),'place '+item.ref);
    const pins=unwrap(await eda.sch_SourcePin.getGeometry({...identity,primitiveId:result.primitiveId}),'pin geometry '+item.ref);
    if(pins.length!==Object.keys(item.pin_nets).length) throw new Error('Pin map does not cover every actual symbol pin: '+item.ref);
    for(let pinIndex=0;pinIndex<pins.length;pinIndex++) {
        const pin=pins[pinIndex],net=item.pin_nets[pin.pinNumber];
        if(typeof net!=='string'||!net) throw new Error('Explicit pin net missing: '+item.ref+'.'+pin.pinNumber);
        if(!['left','right','top','bottom'].includes(pin.side)) throw new Error('Pin escape direction needs review: '+item.ref+'.'+pin.pinNumber);
        const box=pin.bodyBBox;
        let x=(pin.side==='left'||pin.side==='bottom')?box.minX-30-pinIndex*5:box.maxX+30+pinIndex*5;
        const sign=(pin.side==='left'||pin.side==='bottom')?-1:1;
        while(corridors.has(x)) x+=sign;
        corridors.add(x);
        const path=[[pin.x,pin.y]];
        if(pin.side==='top'||pin.side==='bottom') {
            const y=pin.side==='top'?box.maxY+30+pinIndex*5:box.minY-30-pinIndex*5;
            path.push([pin.x,y],[x,y]);
        } else path.push([x,pin.y]);
        if(!expectedNets.has(net)) expectedNets.set(net,[]);
        expectedNets.get(net).push({ref:item.ref,pin:pin.pinNumber,x,path});
    }
    created.push({ref:item.ref,schematic_id:result.primitiveId,library: item.library,
        value:item.value,pin_nets:item.pin_nets,symbol_pins:pins,pcb:item.pcb});
}
let netIndex=0,wireGroups=0;
for(const [net,pins] of expectedNets) {
    const y=2000+netIndex++*35;
    const xs=[...new Set(pins.map(p=>p.x))].sort((a,b)=>a-b);
    for(const pin of pins) {
        const points=pin.path.concat([[pin.x,y]]).filter((p,i,a)=>!i||p[0]!==a[i-1][0]||p[1]!==a[i-1][1]);
        unwrap(await eda.sch_SourcePrimitiveWire.add({...identity,line:points,net}),'wire '+pin.ref+'.'+pin.pin);
        wireGroups++;
    }
    if(xs.length>1) {
        unwrap(await eda.sch_SourcePrimitiveWire.add({...identity,line:xs.map(x=>[x,y]),net}),'bus '+net);
        wireGroups++;
    }
}
unwrap(await eda.sch_SourceDocument.waitForPersistReady({projectId:project.uuid,timeoutMs:60000}),'schematic persist');
await openReady(schematic.page[0].uuid);
const consistent=await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:60000});
if(!consistent?.ok) throw new Error('Native schematic did not become consistent after source writes');
if(!(await eda.sch_Document.save())) throw new Error('Native schematic save failed');
const rawNetlist=await eda.sch_Netlist.getNetlist('JLCEDA');
if(typeof rawNetlist!=='string'||!rawNetlist.trim()) throw new Error('Native schematic netlist was empty');
let schematicDrc;
try {schematicDrc={attempted:true,errors:await eda.sch_Drc.check(false,false,true)};}
catch(error) {schematicDrc={attempted:true,error:error.message||String(error)};}

await openReady(pcbId);
if(!(await eda.pcb_Document.importChanges(schematicId,true))) throw new Error('Native schematic-to-PCB import failed');
let pcbComponents=await waitUntil(()=>eda.pcb_PrimitiveComponent.getAll(),x=>x.length===created.length,'imported real PCB components',30000);
const placements=[];
for(const part of created) {
    let component=pcbComponents.find(c=>c.getState_Designator()===part.ref);
    if(!component||!part.pcb?.pin1_mm) throw new Error('Imported component or explicit reference-pin placement missing: '+part.ref);
    const id=component.getState_PrimitiveId();
    const angle=part.pcb.rotation_deg||0;
    if(![0,90,180,270].includes(angle)) throw new Error('Unsupported component rotation in reviewed design');
    component=await eda.pcb_PrimitiveComponent.modify(id,{layer:1,rotation:angle,x:0,y:0});
    if(!component) throw new Error('PCB component rotation failed: '+part.ref);
    let pins=await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id);
    const referenceNumber=String(part.pcb.reference_pin||'1');
    const reference=pins?.find(p=>p.getState_PadNumber()===referenceNumber);
    if(!reference) throw new Error('PCB reference pin unavailable: '+part.ref+'.'+referenceNumber);
    const target=part.pcb.pin1_mm;
    const x=target[0]/.0254-reference.getState_X(),y=target[1]/.0254-reference.getState_Y();
    if(!(await eda.pcb_PrimitiveComponent.modify(id,{x,y}))) throw new Error('PCB placement failed: '+part.ref);
    pins=await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id);
    const actualPins=[];
    for(const pin of pins||[]) {
        const number=pin.getState_PadNumber(),expected=part.pin_nets[number],actual=pin.getState_Net();
        if(expected===undefined||actual!==expected) {
            throw new Error('Real SCH-to-PCB connectivity mismatch: '+part.ref+'.'+number+' expected '+expected+' got '+actual);
        }
        actualPins.push({number,net:actual,x_mm:pin.getState_X()*.0254,y_mm:pin.getState_Y()*.0254,
            hole:pin.getState_Hole(),plated:pin.getState_Metallization()});
    }
    if(actualPins.length!==Object.keys(part.pin_nets).length) throw new Error('PCB pin count mismatch: '+part.ref);
    const actualReference=actualPins.find(p=>p.number===referenceNumber);
    if(Math.abs(actualReference.x_mm-target[0])>.01||Math.abs(actualReference.y_mm-target[1])>.01) throw new Error('PCB reference pin placement readback mismatch: '+part.ref);
    placements.push({ref:part.ref,primitive_id:id,layer:1,rotation_deg:angle,
        reference_pin:referenceNumber,reference_pin_target_mm:target,anchor_mm:[x*.0254,y*.0254],pins:actualPins});
}
if((await eda.pcb_PrimitivePolyline.getAll(undefined,11)).length) throw new Error('Unexpected existing board outline, refused to overwrite');
const mil=mm=>mm/.0254;
const width=design.board?.width_mm||80,height=design.board?.height_mm||60;
const rectangle=eda.pcb_MathPolygon.createPolygon([0,0,'L',mil(width),0,mil(width),mil(height),0,mil(height),0,0]);
const outline=await eda.pcb_PrimitivePolyline.create('',11,rectangle,4,false);
if(!outline?.getState_PrimitiveId()) throw new Error('Original PCB outline creation failed');
const mounting=design.board?.mounting_holes||[
    {name:'H1',x:5,y:5,diameter:3.2},{name:'H2',x:75,y:5,diameter:3.2},
    {name:'H3',x:75,y:55,diameter:3.2},{name:'H4',x:5,y:55,diameter:3.2}
];
const mountIds=[];
for(const hole of mounting) {
    const pad=await eda.pcb_PrimitivePad.create(12,hole.name,mil(hole.x),mil(hole.y),0,
        ['ELLIPSE',mil(hole.diameter),mil(hole.diameter)],'', ['ROUND',mil(hole.diameter)],0,0,0,false,0);
    if(!pad?.getState_PrimitiveId()) throw new Error('Mounting hole creation failed: '+hole.name);
    mountIds.push({name:hole.name,id:pad.getState_PrimitiveId()});
}
if(!(await eda.pcb_Document.save())) throw new Error('Native PCB save failed');
unwrap(await eda.sch_SourceDocument.waitForPersistReady({projectId:project.uuid,timeoutMs:60000}),'complete project persist');
return {schema:'board-shell-control-board/native-build-1',phase:'build',
    project_id:project.uuid,schematic_id:schematicId,schematic_name:schematic.name,
    schematic_page_id:schematic.page[0].uuid,pcb_id:pcbId,board_name:boardName,
    component_count:placements.length,components:placements,mounting_holes:mountIds,
    net_count:expectedNets.size,wire_groups:wireGroups,
    schematic_netlist:JSON.parse(rawNetlist),schematic_drc:schematicDrc,
    real_schematic_to_pcb_pin_nets_verified:true,
    routing_status:'Not routed: logical PCB pad nets verified, no copper routing or manufacturing signoff claimed',
    electrical_status:'Not simulated or powered; frequency is a datasheet calculation, not a measurement',
    local_native_project_saved:true};
