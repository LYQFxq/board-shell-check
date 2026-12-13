"""Development-only PE/ICO fidelity verification using installed pefile/Pillow.

Reads files only; never loads an EXE as code, starts a process, changes an ICO,
resizes/sharpens an image, or claims Windows Explorer's visible result. These
verification libraries are development tools, not application dependencies.
"""
from __future__ import annotations
import argparse
from datetime import datetime
import hashlib
import io
import json
from pathlib import Path
import struct

ROOT=Path(__file__).resolve().parents[1]


def digest(data):return hashlib.sha256(data).hexdigest()
def require(condition,message):
    if not condition:raise ValueError(message)


def rgba_record(payload,entry):
    from PIL import Image
    width,height,colors,reserved,planes,bits=entry[:6]
    one=struct.pack('<HHH',0,1,1)+struct.pack('<BBBBHHII',width,height,colors,reserved,planes,bits,len(payload),22)+payload
    with Image.open(io.BytesIO(one)) as image:
        converted=image.convert('RGBA')
        return {'decoded_px':list(converted.size),'rgba_sha256':digest(converted.tobytes())}


def ico_frames(data):
    require(len(data)>=6,'ICO header is truncated')
    reserved,kind,count=struct.unpack_from('<HHH',data)
    require(reserved==0 and kind==1 and len(data)>=6+16*count,'Invalid ICO directory')
    frames={}
    for index in range(count):
        entry=struct.unpack_from('<BBBBHHII',data,6+16*index)
        width,height=entry[0] or 256,entry[1] or 256
        size,offset=entry[6:]
        require(size>0 and offset>=6+16*count and offset+size<=len(data),'ICO frame is outside its source file')
        require((width,height) not in frames,'Duplicate ICO dimensions need a more explicit comparison')
        payload=data[offset:offset+size]
        decoded=rgba_record(payload,entry)
        require(decoded['decoded_px']==[width,height],'ICO directory and actual decoded pixels differ')
        frames[width,height]={'size_px':[width,height],'bytes':size,'raw_sha256':digest(payload),**decoded}
    return frames


def resource_data(pe,entry):
    data=entry.data.struct
    payload=pe.get_data(data.OffsetToData,data.Size)
    require(len(payload)==data.Size,'PE resource is truncated')
    return payload


def verify(exe,ico):
    import pefile
    source,application=ico.read_bytes(),exe.read_bytes()
    original=ico_frames(source)
    require(set(original)=={(size,size) for size in (16,20,24,32,40,48,64,128,256)},'Original ICO must contain all nine known brand frames')
    pe=pefile.PE(data=application,fast_load=True)
    try:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_RESOURCE']])
        require(hasattr(pe,'DIRECTORY_ENTRY_RESOURCE'),'EXE has no PE resources')
        icons={};groups=[]
        for kind in pe.DIRECTORY_ENTRY_RESOURCE.entries:
            if kind.id not in (3,14):continue  # RT_ICON / RT_GROUP_ICON
            for name in kind.directory.entries:
                label=str(name.name) if name.name is not None else name.id
                for language in name.directory.entries:
                    payload=resource_data(pe,language)
                    if kind.id==3:icons.setdefault(label,[]).append((language.id,payload))
                    else:groups.append((label,language.id,payload))
        require(groups,'EXE contains no RT_GROUP_ICON')
        compared=[]
        for label,language,data in groups:
            require(len(data)>=6,'PE icon group is truncated')
            reserved,kind,count=struct.unpack_from('<HHH',data)
            require(reserved==0 and kind==1 and len(data)>=6+14*count,'Invalid PE icon group')
            rows=[]
            for index in range(count):
                entry=struct.unpack_from('<BBBBHHIH',data,6+14*index)
                dimensions=(entry[0] or 256,entry[1] or 256)
                expected=original.get(dimensions)
                variants=icons.get(entry[7],[])
                require(variants,'Icon group references a missing RT_ICON')
                records=[]
                for variant_language,payload in variants:
                    decoded=rgba_record(payload,entry)
                    records.append({'language':variant_language,'resource_bytes':len(payload),'group_declared_bytes':entry[6],
                        'raw_sha256':digest(payload),**decoded,
                        'raw_frame_bytes_match_original':expected is not None and digest(payload)==expected['raw_sha256'],
                        'rgba_pixels_match_original':expected is not None and decoded=={key:expected[key] for key in ('decoded_px','rgba_sha256')},
                        'resource_length_matches_group':len(payload)==entry[6]})
                rows.append({'size_px':list(dimensions),'resource_id':entry[7],'variants':records})
            dimensions=[tuple(row['size_px']) for row in rows]
            complete=count==len(original) and len(set(dimensions))==count and set(dimensions)==set(original)
            exact=all(record['raw_frame_bytes_match_original'] and record['rgba_pixels_match_original'] and record['resource_length_matches_group']
                      for row in rows for record in row['variants'])
            compared.append({'group':label,'language':language,'frames':count,'contains_all_nine_dimensions':complete,
                             'every_frame_bytes_and_rgba_match_original':exact,'passed':complete and exact,'entries':rows})
        unchanged=source==ico.read_bytes() and application==exe.read_bytes()
        return {'passed':unchanged and all(group['passed'] for group in compared),'executable_name':exe.name,
            'executable_sha256':digest(application),'source_ico_name':ico.name,'source_ico_sha256':digest(source),
            'original_frames':list(original.values()),'pe_icon_groups':compared,
            'all_pe_groups_preserve_original_nine_frames':all(group['passed'] for group in compared),
            'original_256_frame_preserved':all(any(row['size_px']==[256,256] and all(item['raw_frame_bytes_match_original'] and item['rgba_pixels_match_original'] for item in row['variants'])
                                                   for row in group['entries']) for group in compared),
            'input_files_unchanged':unchanged}
    finally:pe.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe',type=Path,default=ROOT/'dist-v040/BoardShellCheck/板壳校核.exe')
    parser.add_argument('--ico',type=Path,default=ROOT/'assets/workbench.ico')
    parser.add_argument('--output',type=Path,default=ROOT/'evidence/v0.4.0-exe-icon-resources.json')
    args=parser.parse_args()
    record={'schema':'board-shell-exe-icon-resource-fidelity/1','version':'0.4.0','passed':False,
            'checked_local':datetime.now().astimezone().isoformat(timespec='seconds'),
            'scope':'Static PE RT_GROUP_ICON/RT_ICON and original ICO byte/RGBA comparison only; not visible Explorer/window acceptance',
            'application_launched':False,'raster_resized_or_edited':False}
    try:record.update(verify(args.exe,args.ico))
    except Exception as error:record.update(error_type=type(error).__name__,error=str(error))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({key:record.get(key) for key in ('passed','executable_sha256','all_pe_groups_preserve_original_nine_frames','original_256_frame_preserved','input_files_unchanged','error')},ensure_ascii=False,indent=2))
    return 0 if record['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
