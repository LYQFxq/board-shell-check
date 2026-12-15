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
                for version in ("0.7.0","0.8.0"):
                    f.write_text(json.dumps(dict(record,version=version)),"utf8")
                    self.assertEqual(calculate(),record)
                for bad in (dict(version="87.2"),dict(version="0.7.0",physical_test="printed")):
                    f.write_text(json.dumps({**record,**bad}),"utf8")
                    self.assertRaises(ValidationError,calculate)
