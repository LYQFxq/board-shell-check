"""STL format, topology, section and approximation regression (no CAD/EDA)."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import struct
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from board_shell.core import ValidationError
from board_shell.stl import read_stl,slice_stl
spec=importlib.util.spec_from_file_location("original_stl_generator",ROOT/"scripts"/"create_stl_samples.py")
generator=importlib.util.module_from_spec(spec)
spec.loader.exec_module(generator)
plate_triangles,write_stl,create_samples=generator.plate_triangles,generator.write_stl,generator.create_samples


class StlTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.folder=Path(self.tmp.name)
    def tearDown(self):self.tmp.cleanup()
    def mesh(self,**options):
        path=self.folder/"plate.stl"
        write_stl(path,plate_triangles(**options))
        return read_stl(path,"mm")

    def test_closed_fans_match_full_diagnostics_on_shells_and_damaged_meshes(self):
        import random
        from board_shell.stl import _quality, _full_quality, _closed_quality
        rng = random.Random(1842)
        def tetra(x, sign):
            a,b,c,d = (x,0,0),(x+sign,0,0),(x,sign,0),(x,0,sign)
            return [(a,c,b),(a,b,d),(a,d,c),(b,c,d)]
        base = tetra(0,1)
        cases = [base, base + tetra(5,1), base + tetra(0,-1), base[:-1],
                 base + [base[0]], [base[0],base[0][::-1]], base + base,
                 [base[0][::-1]]+base[1:], base + [((0,0,0),)*3],
                 [((0,0,0),(1,0,0),(2,0,0))]]
        for _ in range(48):
            row = (base+tetra(0,-1)+tetra(4,1)).copy()
            rng.shuffle(row)
            row = row[:rng.randrange(1,len(row)+1)]
            cases.append([t[::-1] if rng.random()<.3 else t for t in row])
        bounds = dict(min=[-1.]*3,max=[6.]*3)
        for j, data in enumerate(cases):
            rng.shuffle(data)
            normals = [(0.,0.,1.) if k%2 else (0.,0.,0.) for k in range(len(data))]
            expected = _full_quality(data,normals,bounds)
            self.assertEqual(_quality(data,normals,bounds), expected, j)
            if j < 2:
                self.assertEqual(_closed_quality(data,normals,bounds), expected)
            if j == 2:
                self.assertEqual(expected["nonmanifold_vertices"],1)

    def test_normal_closed_plate_and_holes(self):
        mesh=self.mesh()
        self.assertEqual(mesh["quality"]["status"],"topology-clean")
        self.assertEqual(mesh["quality"]["boundary_edges"],0)
        self.assertEqual(mesh["quality"]["nonmanifold_vertices"],0)
        self.assertEqual(mesh["bounds_mm"],{"min":[18.,18.,-3.],"max":[102.,82.,0.]})
        panel=slice_stl(mesh,"z",-1.5)
        self.assertEqual(panel["areas"][0]["points"],[[18.,18.],[102.,18.],[102.,82.],[18.,82.]])
        self.assertEqual(panel["mesh_metadata"]["basis"],{"normal":"Z","u":"X","v":"Y"})
        self.assertEqual(len(panel["holes"]),4)
        for hole,xy in zip(panel["holes"],[(25,25),(95,25),(25,75),(95,75)]):
            self.assertAlmostEqual(hole["x"],xy[0],places=5)
            self.assertAlmostEqual(hole["y"],xy[1],places=5)
            self.assertAlmostEqual(hole["diameter"],3.2,places=5)
            self.assertEqual(hole["quality"],"fine")
            self.assertGreater(hole["approximation_mm"],.0018)
            self.assertLess(hole["approximation_mm"],.0021)
        self.assertEqual(panel["holes"][3]["layer"],"S4")
        self.assertEqual(panel["unsupported_features"],[])
        self.assertNotIn("triangles_mm",json.dumps(panel["mesh_metadata"]))
        self.assertFalse(panel["mesh_metadata"]["through_holes_verified"])

    def test_ascii_and_binary_same_geometry(self):
        geometry=plate_triangles()
        for name,binary in [("a",False),("b",True)]:
            write_stl(self.folder/(name+".stl"),geometry,binary=binary)
        a,b=[read_stl(self.folder/(name+".stl"),"mm") for name in ("a","b")]
        self.assertEqual(a["triangles_mm"],b["triangles_mm"])
        pa,pb=[slice_stl(m,"z",-1.5) for m in (a,b)]
        self.assertEqual(pa["areas"],pb["areas"])
        self.assertEqual(pa["holes"],pb["holes"])
        self.assertNotEqual(a["source_sha256"],b["source_sha256"])

    def test_units_explicit_and_conversion(self):
        geometry=plate_triangles()
        path=self.folder/"inch.stl"
        write_stl(path,geometry,coordinate_scale=25.4)
        for units in (None,"","in","millimetres",True):
            with self.subTest(units=units),self.assertRaises(ValidationError):read_stl(path,units)
        for unit,scale in [("mm",1),("cm",10),("m",1000),("inch",25.4)]:
            m=read_stl(path,unit)
            self.assertAlmostEqual(m["bounds_mm"]["max"][0],102/25.4*scale,places=4)
        panel=slice_stl(read_stl(path,"inch"),"z",-1.5)
        self.assertAlmostEqual(panel["holes"][0]["x"],25,places=4)

    def test_binary_solid_header_is_not_ascii(self):
        p=self.folder/"ambiguous.stl"
        write_stl(p,plate_triangles(),binary_header=b"solid actually_binary")
        self.assertEqual(read_stl(p,"mm")["format"],"binary-stl")

    def test_truncation_extra_bytes_nan_empty_and_bad_ascii_rejected(self):
        p=self.folder/"bad.stl"
        write_stl(p,plate_triangles())
        raw=p.read_bytes()
        bads=[raw[:-1],raw+b"extra",raw[:84]+struct.pack("<f",float("nan"))+raw[88:],
              bytes(80)+struct.pack("<I",0),b"solid bad\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nendsolid bad\n"]
        for i,data in enumerate(bads):
            p.write_bytes(data)
            with self.subTest(case=i),self.assertRaises(ValidationError):read_stl(p,"mm")

    def test_open_duplicate_degenerate_winding_and_nonmanifold_rejected(self):
        triangles=plate_triangles()
        cases=[triangles[1:],triangles+[triangles[0]],triangles+[([0,0,0],[0,0,0],[1,0,0])],
               [tuple(reversed(triangles[0]))]+triangles[1:],triangles+triangles[:2]]
        p=self.folder/"badmesh.stl"
        for i,geometry in enumerate(cases):
            if i==2:
                # Use binary directly; normal generation is undefined for a zero-area face.
                write_stl(p,triangles)
                raw=bytearray(p.read_bytes());n=struct.unpack_from("<I",raw,80)[0]
                struct.pack_into("<I",raw,80,n+1)
                raw.extend(struct.pack("<12fH",*(0.,)*12,0));p.write_bytes(raw)
            else:write_stl(p,geometry)
            mesh=read_stl(p,"mm")
            self.assertEqual(mesh["quality"]["status"],"invalid-topology")
            with self.subTest(case=i),self.assertRaises(ValidationError):slice_stl(mesh,"z",-1.5)

    def test_coarse_polygon_not_precision_circle_even_near_zero_residual(self):
        panel=slice_stl(self.mesh(segments=8),"z",-1.5)
        self.assertEqual(len(panel["holes"]),4)
        for h in panel["holes"]:
            self.assertEqual(h["quality"],"coarse")
            self.assertLess(h["fit_residual_mm"],1e-5)
            self.assertGreater(h["max_chord_error_mm"],.12)
            self.assertGreater(h["approximation_mm"],.12)
        self.assertTrue(any("粗网格" in w for w in panel["warnings"]))

    def test_offset_and_narrow_do_not_fit(self):
        a=slice_stl(self.mesh(),"z",-1.5)
        b=slice_stl(self.mesh(h3_dx=2),"z",-1.5)
        for i in range(3):self.assertAlmostEqual(a["holes"][i]["x"],b["holes"][i]["x"],places=4)
        self.assertAlmostEqual(b["holes"][3]["x"]-a["holes"][3]["x"],2,places=4)
        narrow=slice_stl(self.mesh(right=99),"z",-1.5)
        self.assertEqual(max(p[0] for p in narrow["areas"][0]["points"]),99)

    def test_nonround_loop_retained_as_unsupported(self):
        p=slice_stl(self.mesh(hole_shape="ellipse"),"z",-1.5)
        self.assertEqual(len(p["holes"]),3)
        self.assertEqual(len(p["unsupported_features"]),1)
        self.assertGreater(len(p["unsupported_features"][0]["points"]),30)

    def test_nonrect_outer_not_replaced_by_bbox(self):
        p=slice_stl(self.mesh(nonrect=True),"z",-1.5)
        pts=p["areas"][0]["points"]
        self.assertEqual(len(pts),4)
        self.assertNotEqual(pts[0][0],pts[-1][0])
        self.assertTrue(p["unsupported_features"]) # sheared circles are ellipses

    def test_slice_boundary_vertex_outside_invalid_axis_and_limit_rejected(self):
        m=self.mesh()
        for axis,level,error in [("z",0,.02),("z",-3,.02),("z",10,.02),("a",-1,.02),("z",-1,0),("z",float("nan"),.02)]:
            with self.subTest(axis=axis,level=level),self.assertRaises(ValidationError):slice_stl(m,axis,level,error)
        with self.assertRaisesRegex(ValidationError,"顶点|多义"):slice_stl(m,"x",60)

    def test_axis_basis_uses_actual_projection(self):
        m=self.mesh()
        for axis,level,basis in [("x",40.123,{"normal":"X","u":"Y","v":"Z"}),
                                 ("y",40.123,{"normal":"Y","u":"Z","v":"X"})]:
            p=slice_stl(m,axis,level)
            self.assertEqual(p["mesh_metadata"]["basis"],basis)
            self.assertEqual(len(p["areas"]),1)
            self.assertEqual(len(p["holes"]),0)
            self.assertEqual(len(p["areas"][0]["points"]),4)

    def test_no_source_or_input_mutation_and_stable_ids(self):
        m=self.mesh();before=copy.deepcopy(m)
        source=self.folder/"plate.stl";sha=hashlib.sha256(source.read_bytes()).hexdigest()
        a=slice_stl(m,"z",-1.5);b=slice_stl(m,"z",-1.5)
        self.assertEqual(a,b);self.assertEqual(m,before)
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),sha)
        self.assertEqual(m["source_sha256"],sha)

    def test_generator_records_inputs_not_passed_results(self):
        target=self.folder/"samples"
        spec=create_samples(target)
        self.assertEqual(spec["explicit_normal_pairing"]["H3"],"S4")
        self.assertNotIn("passed",json.dumps(spec))
        self.assertEqual(len(spec["files"]),8)
        with self.assertRaisesRegex(ValueError,"empty"):create_samples(target)

    def test_multiple_shells_remain_readable_but_section_is_refused(self):
        geometry=plate_triangles()
        translated=[tuple(tuple(p[i]+(200 if i==0 else 0) for i in range(3)) for p in t) for t in geometry]
        path=self.folder/"two.stl";write_stl(path,geometry+translated)
        m=read_stl(path,"mm")
        self.assertEqual(m["quality"]["connected_surface_shells"],2)
        self.assertEqual(m["quality"]["status"],"topology-clean")
        self.assertEqual(len(m["triangles_mm"]),len(geometry)*2)
        with self.assertRaisesRegex(ValidationError,"多个.*壳.*拆分"):
            slice_stl(m,"z",-1.5)

    def test_topology_clean_overlapping_shell_section_rejected(self):
        geometry=plate_triangles()
        translated=[tuple((p[0]+30.321,p[1]+10.123,p[2]) for p in t) for t in geometry]
        path=self.folder/"intersecting.stl";write_stl(path,geometry+translated)
        mesh=read_stl(path,"mm")
        self.assertEqual(mesh["quality"]["status"],"topology-clean")
        self.assertEqual(mesh["quality"]["self_intersection_check"],"not-performed")
        with self.assertRaisesRegex(ValidationError,"多个.*壳.*拆分"):slice_stl(mesh,"z",-1.5)

    def test_nested_closed_solid_cannot_become_a_false_round_hole(self):
        # The plate already contains material at (60,50). A second outward
        # closed SOLID cylinder entirely inside that material is not a void.
        # Its nested section loop previously became a fine circle candidate.
        geometry=plate_triangles()
        points=[(60+1.6*math.cos(2*math.pi*i/64),50+1.6*math.sin(2*math.pi*i/64)) for i in range(64)]
        cylinder=[]
        for a,b in zip(points,points[1:]+points[:1]):
            at,bt=(a[0],a[1],-.5),(b[0],b[1],-.5)
            ab,bb=(a[0],a[1],-2.5),(b[0],b[1],-2.5)
            cylinder.extend([((60,50,-.5),at,bt),((60,50,-2.5),bb,ab),
                             (at,ab,bb),(at,bb,bt)])
        path=self.folder/"nested-solid.stl"
        write_stl(path,geometry+cylinder)
        mesh=read_stl(path,"mm")
        self.assertEqual(mesh["quality"]["status"],"topology-clean")
        self.assertEqual(mesh["quality"]["connected_surface_shells"],2)
        self.assertEqual(mesh["quality"]["boundary_edges"],0)
        self.assertEqual(mesh["quality"]["nonmanifold_edges"],0)
        self.assertEqual(len(mesh["triangles_mm"]),len(geometry)+len(cylinder))
        with self.assertRaisesRegex(ValidationError,"多个.*壳.*拆分"):
            slice_stl(mesh,"z",-1.5)

    def test_h3_only_ellipse_and_threshold_variant(self):
        p=slice_stl(self.mesh(hole_shape="ellipse",ellipse_hole="H3"),"z",-1.5)
        self.assertEqual(len(p["holes"]),3)
        self.assertEqual(len(p["unsupported_features"]),1)
        self.assertTrue(all(not(abs(h["x"]-95)<.1 and abs(h["y"]-75)<.1) for h in p["holes"]))
        near=slice_stl(self.mesh(h3_dx=.3),"z",-1.5)
        h3=near["holes"][3]
        # An explicit 0.300 mm nominal distance straddles that tolerance
        # once this mesh-to-circle approximation margin is accounted for.
        distance=math.hypot(h3["x"]-95,h3["y"]-75)
        self.assertLess(distance-h3["approximation_mm"],.3)
        self.assertGreater(distance+h3["approximation_mm"],.3)


if __name__=="__main__":unittest.main()
