"""Standalone EasyEDA OBJ and zipped assembly tests do not require EDA."""
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile

from board_shell.core import ValidationError
from board_shell.retro_input import native, read_board
from board_shell.retro_print import circle,solid

RIM = [[0,0],[80,0],[80,60],[0,60]]


def model(*,component=True):
    # Intentionally duplicate vertices as many CAD exports do. Vary normals
    # independently of coordinates and do not rely on material names.
    text=["# Designed by EasyEDA Pro","mtllib sample.mtl"]
    def add(rings,thickness,z):
        text.append("usemtl pcb")
        data=solid(rings,thickness)
        for pos in range(84,len(data),50):
            for j in range(3):
                x,y,h=struct.unpack_from("<fff",data,pos+12*(1+j))
                text.append(f"v {x} {y} {h+z:.5f}")
            text.append("f -3//1 -2//1 -1//1")
    if component:
        add([[[20,10],[28,10],[28,14],[20,14]]],7.5,-1.)
    add([RIM,circle(5,5,3.2),circle(75,55,3.2),circle(40,20,1.)],1.6,-1.6)
    return "\n".join(text)+"\n"


class EdaObjTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.obj=self.root/"装配.obj"
        self.obj.write_text(model(),"utf8")
        self.zip=self.root/"装配.zip"
        with zipfile.ZipFile(self.zip,"w") as z:
            z.writestr("demo/main.obj",model())
            z.writestr("demo/sample.mtl","newmtl pcb")

    def test_standalone_uses_exported_z_and_only_explicit_bores(self):
        a=read_board(self.zip)
        self.assertEqual(a.holes,[])
        self.assertEqual(len(a.items),2)
        self.assertAlmostEqual(a.pcb["box"][5],9.6,places=4)
        self.assertEqual(a.items[1]["ref"],"M01")
        b=read_board(self.obj,z=12,mount_diameter=3.2)
        self.assertEqual(len(b.holes),2)
        self.assertAlmostEqual(b.items[1]["box"][2],12.6,places=4)
        self.assertAlmostEqual(b.items[1]["box"][5],20.1,places=4)
        with self.assertRaises(ValidationError):
            read_board(self.obj,mount_diameter=4.2)
        self.assertFalse((self.root/"demo").exists())

    def test_match_native_identifiers_and_reject_mixed_exports(self):
        holes=[dict(id=str(i),x=x,y=y,diameter=d) for i,(x,y,d) in
               enumerate([(5,5,3.2),(75,55,3.2),(40,20,1.)])]
        pcb=dict(outline=RIM+RIM[:1],components=[dict(ref="U1",x=24.,y=12.)],holes=holes)
        # Component/profile pairing uses all measured holes. No hole was
        # selected for mounting in this synthetic project.
        data=native(pcb,self.zip)
        self.assertEqual(data.items[1]["ref"],"U1")
        self.assertFalse(data.missing)
        PCB2=dict(pcb,components=pcb["components"]+[dict(ref="X1",x=65,y=10)])
        self.assertEqual(native(PCB2,self.obj).missing,("X1",))
        with self.assertRaises(ValidationError):
            native(pcb,self.obj,thickness=2.)
        with self.assertRaises(ValidationError):
            native(dict(pcb,outline=[[0,0],[80,0],[80,50],[30,60],[0,60],[0,0]]),self.obj)
        with self.assertRaises(ValidationError):
            native(dict(pcb,components=[dict(ref="U1",x=60,y=44)]),self.obj)
        holes[-1]["x"]+=3
        with self.assertRaises(ValidationError):
            native(pcb,self.zip)

    def test_malformed_archives_and_flat_stl(self):
        for text in [model()+"f 0 4 9",model()+"l 9 10","v 1 inf 2","v nan -1 0","f 3 4 5"]:
            self.obj.write_text(text,"utf8")
            with self.assertRaises(ValidationError):
                read_board(self.obj)
        with zipfile.ZipFile(self.zip,"a") as z:
            z.writestr("second.obj",model())
        with self.assertRaises(ValidationError):
            read_board(self.zip)
        self.zip.write_bytes(b"PK-not-valid")
        with self.assertRaises(ValidationError):
            read_board(self.zip)
        stl=self.root/"板.stl"
        stl.write_bytes(solid([RIM,circle(5,5,3.2)],1.6))
        data=read_board(stl,mount_diameter=3.2)
        self.assertEqual(len(data.items),1)
        self.assertEqual(len(data.holes),1)
        self.assertIn("裸板","".join(data.notes))

    def test_cli_model_routes_and_rejects_unused_mount_diameter(self):
        import contextlib
        from board_shell.retro_cli import main
        root=Path(__file__).resolve().parents[1]
        run=["run","--board",str(self.zip),"--stl",str(root/"samples/curved/dome.stl"),
             "--z","11","--mount-diameter","3.2","--mode","center","--output",str(self.root/"new")]
        import io
        from json import loads
        with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            self.assertIn(main(run,root),(0,3))
            self.assertEqual(main(["run","--sample","rect","--mount-diameter","3.2",
                                   "--output",str(self.root/"bad")],root),2)
        self.assertFalse((self.root/"bad").exists())
        doc=loads((self.root/"new/retrofit.json").read_text("utf8"))
        self.assertEqual(doc["input"]["items"][0]["box"][2],11.)
        self.assertEqual(len(doc["input"]["holes"]),2)
