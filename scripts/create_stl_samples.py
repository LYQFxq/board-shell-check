"""Generate original closed mesh plates without CAD or third-party packages.

This writes independent STL fixtures, never modifies existing EDA/DXF samples.
The manifest records design parameters/expectations, not test results.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import struct


def _cross(a,b,c):
    return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])


def _patch(left,bottom,right,top,cx,cy,radius,segments):
    """Zipper a rectangle to one circular hole, sharing exact cell corners."""
    corners=[(left,bottom),(right,bottom),(right,top),(left,top)]
    # Fixed edge subdivisions match neighbouring patches exactly, including
    # shifted holes. They also keep all zipper triangles visible from the hole.
    outer=[(a[0]+(b[0]-a[0])*k/16,a[1]+(b[1]-a[1])*k/16)
           for a,b in zip(corners,corners[1:]+corners[:1]) for k in range(16)]
    start=math.atan2(bottom-cy,left-cx)
    outer_angles=[(math.atan2(y-cy,x-cx)-start)%(2*math.pi) for x,y in outer]
    outer_angles[0]=0.
    inner=[(cx+radius*math.cos(start+2*math.pi*i/segments),
            cy+radius*math.sin(start+2*math.pi*i/segments)) for i in range(segments)]
    triangles=[]
    oi=ii=0
    while oi<len(outer) or ii<segments:
        o,inner_point=outer[oi%len(outer)],inner[ii%segments]
        oa=outer_angles[oi+1] if oi+1<len(outer) else 2*math.pi
        ia=2*math.pi*(ii+1)/segments
        if oi>=len(outer):oa=float("inf")
        if ii>=segments:ia=float("inf")
        if abs(oa-ia)<1e-12:
            no,ni=outer[(oi+1)%len(outer)],inner[(ii+1)%segments]
            triangles.extend([(o,no,ni),(o,ni,inner_point)])
            oi+=1;ii+=1
        elif oa<ia:
            triangles.append((o,outer[(oi+1)%len(outer)],inner_point));oi+=1
        else:
            triangles.append((o,inner[(ii+1)%segments],inner_point));ii+=1
    for tri in triangles:
        if _cross(*tri)<=1e-10:
            raise ValueError("Original patch triangulation is not a positive nondegenerate face")
    return triangles


def plate_triangles(*,right=102.,segments=64,h3_dx=0.,hole_shape="circle",ellipse_hole="H1",nonrect=False):
    left,bottom,top=18.,18.,82.
    centers=[(25.,25.),(95.,25.),(95.+h3_dx,75.),(25.,75.)]
    cells=[(left,bottom,60.,50.),(60.,bottom,right,50.),(60.,50.,right,top),(left,50.,60.,top)]
    top_faces=[]
    for cell,(cx,cy) in zip(cells,centers):
        top_faces.extend(_patch(*cell,cx,cy,1.6,segments))
    if hole_shape=="ellipse":
        # Alter only the named circular wall and matching face vertices.
        ex,ey=centers[int(ellipse_hole[1:])-1]
        top_faces=[tuple((ex+(x-ex)*1.6,y) if math.hypot(x-ex,y-ey)<2. else (x,y)
                         for x,y in tri) for tri in top_faces]
    if nonrect:
        # A continuous shear makes a valid parallelogram, not its bbox.
        top_faces=[tuple((x+.125*(y-18.),y) for x,y in tri) for tri in top_faces]
    counts=defaultdict(list)
    for face in top_faces:
        for a,b in zip(face,face[1:]+face[:1]):
            counts[tuple(sorted((a,b)))].append((a,b))
    result=[]
    z0,z1=-3.,0.
    def at(p,z):return (p[0],p[1],z)
    for face in top_faces:
        result.append(tuple(at(p,z1) for p in face))
        result.append(tuple(at(p,z0) for p in reversed(face)))
    for uses in counts.values():
        if len(uses)==1:
            a,b=uses[0]
            result.extend([(at(a,z1),at(a,z0),at(b,z0)),
                           (at(a,z1),at(b,z0),at(b,z1))])
        elif len(uses)!=2 or uses[0]!=tuple(reversed(uses[1])):
            raise ValueError("Original top mesh has an unmatched/intersecting patch edge")
    return result


def _normal(triangle):
    a,b,c=triangle
    u=[b[i]-a[i] for i in range(3)];v=[c[i]-a[i] for i in range(3)]
    n=(u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0])
    length=math.sqrt(sum(x*x for x in n))
    return tuple(x/length for x in n)


def write_stl(path,triangles,*,binary=True,coordinate_scale=1.,binary_header=None):
    """Serialize the same float32 vertices to ASCII/binary for parity tests."""
    def float32(value):return struct.unpack("<f",struct.pack("<f",value))[0]
    geometry=[tuple(tuple(float32(v/coordinate_scale) for v in p) for p in t) for t in triangles]
    if binary:
        header=binary_header or b"Original BoardShell mesh fixture; explicit millimetre manifest; no CAD module"
        data=bytearray(header[:80].ljust(80,b"\0"))+struct.pack("<I",len(geometry))
        for tri in geometry:
            data.extend(struct.pack("<12fH",*(_normal(tri)+tuple(v for p in tri for v in p)),0))
        Path(path).write_bytes(data)
    else:
        out=["solid original_board_shell_plate"]
        for tri in geometry:
            out.append("  facet normal "+" ".join(format(v,".9g") for v in _normal(tri)))
            out.append("    outer loop")
            out.extend("      vertex "+" ".join(format(v,".17g") for v in p) for p in tri)
            out.extend(["    endloop","  endfacet"])
        out.extend(["endsolid original_board_shell_plate",""])
        Path(path).write_text("\n".join(out),encoding="ascii")


def create_samples(output):
    output=Path(output)
    output.mkdir(parents=True,exist_ok=True)
    if any(output.iterdir()):
        raise ValueError("Output directory must be empty; existing samples will not be overwritten")
    specifications=[
        ("normal-binary.stl",{},True,"normal-mesh-section"),
        ("normal-ascii.stl",{},False,"same-geometry-as-normal-binary"),
        ("h3-plus2x-binary.stl",{"h3_dx":2.},True,"H3-center-X-plus2"),
        ("narrow-right-binary.stl",{"right":99.},True,"right-boundary-X99"),
        ("coarse8-binary.stl",{"segments":8},True,"round-candidates-coarse-at-0.02mm"),
        ("nonrect-outer-binary.stl",{"nonrect":True},True,"parallelogram-not-bounding-box"),
        ("nonround-inner-binary.stl",{"hole_shape":"ellipse"},True,"nonround-inner-unsupported"),
    ]
    entries=[]
    for name,options,binary,expected in specifications:
        triangles=plate_triangles(**options)
        write_stl(output/name,triangles,binary=binary)
        entries.append({"file":name,"encoding":"binary" if binary else "ascii","units":"mm",
                        "parameters":options,"triangles":len(triangles),"expected_property":expected,
                        "sha256":hashlib.sha256((output/name).read_bytes()).hexdigest()})
    triangles=plate_triangles()
    write_stl(output/"open-mesh-binary.stl",triangles[1:])
    entries.append({"file":"open-mesh-binary.stl","encoding":"binary","units":"mm",
                    "parameters":{"remove_triangle_index":0},"triangles":len(triangles)-1,
                    "expected_property":"boundary-edges-slice-rejected",
                    "sha256":hashlib.sha256((output/"open-mesh-binary.stl").read_bytes()).hexdigest()})
    spec={"schema":"board-shell-stl-original-samples/1","status":"original-design-inputs-not-test-results",
          "creator":"Independent board-shell fixture generator; Python standard library only",
          "units":"mm","default_parameters":{"outer_bounds":[18,18,102,82],"z_range":[-3,0],
              "hole_centers":{"H1":[25,25],"H2":[95,25],"H3":[95,75],"H4":[25,75]},
              "hole_diameter_mm":3.2,"circle_segments":64},
          "section":{"axis":"z","level_mm":-1.5,"max_chord_error_mm":.02,
                     "basis":{"normal":"Z","u":"X","v":"Y"}},
          "explicit_normal_pairing":{"H1":"S1","H2":"S2","H3":"S4","H4":"S3"},
          "normal_pairing_note":"STL candidate order is U/V sort by V then U, so upper left is S3; confirm roles explicitly.",
          "geometry_scope":"selected-section-only; no general 3D collision, original CAD or manufacturing accuracy claim",
          "serialization":"Coordinates quantized once to IEEE754 float32 before both serializers; ASCII stores their exact round-trip values.",
          "files":entries}
    (output/"mesh_sample_spec.json").write_text(json.dumps(spec,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    (output/"README.md").write_text("# 原创 STL 截面样件\n\n"
        "这些是独立标准库生成的数字设计输入，不是用户模型或实体测量。每份长度单位由清单明确为毫米。\n\n"
        "用 read_stl(file, 'mm') 后选择 axis='z'、level_mm=-1.5、max_chord_error_mm=0.02。"
        "原生 H1/H2/H3/H4 对应 S1/S2/S4/S3，需显式确认，不能按数组顺序配对。\n\n"
        "正常二进制与ASCII包含完全相同的float32顶点。其余例是独立变体：H3右移2、右界99、"
        "八段粗圆、剪切平行四边形、椭圆内环、删除一个面形成开边。"
        "manifest记录原始参数与预期性质，不写passed。运行输出另存evidence，不能据此文件称已验收。\n\n"
        "只验证所选截面；不证明孔贯穿、整体三维干涉、原CAD公差、制造或实体可装配。\n",
        encoding="utf-8")
    return spec


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=Path(__file__).resolve().parents[1]/"samples"/"stl-original")
    parser.add_argument("--extra-variants",action="store_true",help="Add new independently named fixtures only; never overwrite original eight or their manifest")
    parser.add_argument("--multishell-refusal",action="store_true",help="Generate the independently named nested solid-shell refusal fixture; do not overwrite any original input")
    args=parser.parse_args()
    if args.extra_variants and args.multishell_refusal:
        parser.error("Choose only one independent generation mode")
    result=(create_multishell_sample(args.output) if args.multishell_refusal else
            create_extra_samples(args.output) if args.extra_variants else create_samples(args.output))
    print(json.dumps({"output":str(args.output),"files":len(result["files"]),"status":"generated-inputs"},ensure_ascii=False))


def create_extra_samples(output):
    output=Path(output)
    output.mkdir(parents=True,exist_ok=True)
    definitions=[("h3-nonround-inner-binary.stl",{"hole_shape":"ellipse","ellipse_hole":"H3"},"H3-ellipse-unsupported-other-three-circles-remain"),
                 ("h3-plus0p3x-binary.stl",{"h3_dx":.3},"near-0.3mm-tolerance-approximation-interval-straddles-boundary")]
    targets=[output/name for name,_,_ in definitions]+[output/"mesh_extra_spec.json"]
    if any(p.exists() for p in targets):
        raise ValueError("Extra fixture target already exists; no source sample will be overwritten")
    entries=[]
    for name,options,expected in definitions:
        geometry=plate_triangles(**options)
        write_stl(output/name,geometry)
        entries.append({"file":name,"units":"mm","encoding":"binary","parameters":options,
                        "triangles":len(geometry),"expected_property":expected,
                        "sha256":hashlib.sha256((output/name).read_bytes()).hexdigest()})
    result={"schema":"board-shell-stl-original-extras/1","status":"original-design-inputs-not-test-results",
            "base_spec":"mesh_sample_spec.json","section":{"axis":"z","level_mm":-1.5,"max_chord_error_mm":.02},
            "files":entries}
    (output/"mesh_extra_spec.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return result


def create_multishell_sample(output):
    """An extra outward SOLID inside plate material is not a circular void."""
    output=Path(output)
    output.mkdir(parents=True,exist_ok=True)
    path=output/"multishell-solid-pillar-binary.stl"
    spec_path=output/"mesh_multishell_spec.json"
    if path.exists() or spec_path.exists():
        raise ValueError("Multi-shell fixture target already exists; no existing sample will be overwritten")
    geometry=plate_triangles()
    points=[(60+1.6*math.cos(2*math.pi*i/64),50+1.6*math.sin(2*math.pi*i/64)) for i in range(64)]
    cylinder=[]
    for a,b in zip(points,points[1:]+points[:1]):
        at,bt=(a[0],a[1],-.5),(b[0],b[1],-.5)
        ab,bb=(a[0],a[1],-2.5),(b[0],b[1],-2.5)
        cylinder.extend([((60,50,-.5),at,bt),((60,50,-2.5),bb,ab),(at,ab,bb),(at,bb,bt)])
    write_stl(path,geometry+cylinder)
    result={"schema":"board-shell-stl-multishell-refusal/1",
            "status":"original-design-input-not-test-result","base_spec":"mesh_sample_spec.json",
            "units":"mm","section":{"axis":"z","level_mm":-1.5,"max_chord_error_mm":.02},
            "extra_solid":{"shape":"closed outward cylinder shell","center_xy_mm":[60,50],
                           "radius_mm":1.6,"z_range_mm":[-2.5,-.5],"circle_segments":64,
                           "meaning":"solid material entirely inside existing plate material, not an empty hole"},
            "expected_property":"read-only mesh geometry remains available; section rejects multiple surface shells before creating any hole candidates and asks for independently exported single-shell parts",
            "expected_surface_shells":2,
            "files":[{"file":path.name,"encoding":"binary","units":"mm","triangles":len(geometry)+len(cylinder),
                      "sha256":hashlib.sha256(path.read_bytes()).hexdigest()}]}
    spec_path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return result


if __name__=="__main__":
    main()
