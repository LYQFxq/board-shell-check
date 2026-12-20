"""Recompute the previous release's geometries without accepting stale content."""
from pathlib import Path
import json
import tempfile
import unittest
from board_shell.curve_study import analyse,replay
from board_shell.core import ValidationError
from board_shell.trial import inspect_part
from board_shell.trial_link import design
from board_shell.trial_export import replay as replay_trial

ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/"samples/curved/dome-clear.stl"


class Compatibility(unittest.TestCase):
    def test_only_the_previous_label_can_differ(self):
        study=analyse(SRC,"mm",review=ROOT/"samples/layout/dual")
        part=inspect_part(SRC,"mm")
        trial=design(part,"crop",box=[27.,-20.,2.,56.,10.,31.],allow_split=False)
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/"previous.json"
            pairs=((study.report,lambda:replay(SRC,f,ROOT/"samples/layout/dual").report),
                   (trial.report,lambda:replay_trial(part,f).report))
            for record,calculate in pairs:
                for version in ("0.7.0","0.8.0","0.8.1","0.9.0","0.9.1","0.9.2"):
                    f.write_text(json.dumps(dict(record,version=version)),"utf8")
                    self.assertEqual(calculate(),record)
                for bad in (dict(version="87.2"),dict(version="0.9.0",extra=True),dict(version="0.7.0",physical_test="printed")):
                    f.write_text(json.dumps({**record,**bad}),"utf8")
                    self.assertRaises(ValidationError,calculate)

    def test_old_service_rebuilds_all_files_and_rejects_false_results(self):
        from board_shell.service_project import plan, demo_zones, fingerprint
        from board_shell.service_export import save, replay as repeat, _previous_record
        review=ROOT/"samples/layout/dual"
        study=analyse(SRC,"mm",review=review)
        with tempfile.TemporaryDirectory() as tmp:
            work=Path(tmp)
            job=plan(study,"J1",work,zones=[demo_zones(SRC.parent)[-1]])
            for version in ("0.8.1","0.9.0","0.9.1","0.9.2"):
                with self.subTest(version=version):
                    old=_previous_record(job,version)
                    files=save(old,work/version)
                    path=files["record"]
                    original=path.read_bytes()
                    rebuilt=repeat(SRC,path,work,review=review)
                    self.assertEqual(rebuilt.stamp,old.stamp)
                    self.assertEqual(rebuilt.shell,job.shell)
                    self.assertEqual(path.read_bytes(),original)
                    self.assertEqual(rebuilt.report["physical_test"],"pending")
                    for edit in (dict(version="9.0.0"),dict(physical_test="printed")):
                        bad=json.loads(original)
                        bad["result"].update(edit)
                        bad["stamp"]=fingerprint(bad["result"])
                        path.write_text(json.dumps(bad),"utf8")
                        self.assertRaises(ValidationError,repeat,SRC,path,work,review=review)
                    path.write_bytes(original)
                    files["dxf"].write_bytes(b"changed")
                    self.assertRaises(ValidationError,repeat,SRC,path,work,review=review)
