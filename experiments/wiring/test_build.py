"""Observable data shared by the drawing, geometry engine and review export."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def run_build(*args, success=True):
    """Use the same entry point as a user, even when invoked from the repo root."""
    proc = subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', str(HERE / 'build.py'), *args],
                          capture_output=True, encoding='utf-8', timeout=120)
    if success:
        proc.check_returncode()
    return proc


def load_snapshot(data):
    line = data.decode('utf-8').splitlines()[0]
    return json.loads(line.removeprefix('globalThis.CableScene = ').removesuffix(';'))


class SourceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        run_build()
        cls.data = (HERE / 'scene.js').read_bytes().replace(b'\r\n', b'\n')
        cls.scene = load_snapshot(cls.data)

    def assert_protected(self, flag, path):
        before = path.read_bytes()
        proc = run_build(flag, str(path), success=False)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('FileExistsError', proc.stderr)
        self.assertEqual(path.read_bytes(), before)

    def test_use_both_actual_revisions_and_same_hole_datum(self):
        scene = self.scene
        self.assertEqual(scene['shell'], [18, 18, 0, 102, 82, 32])
        self.assertEqual(scene['camera']['box'], [38, 37, 0, 82, 63, 7])
        self.assertEqual(scene['camera']['cuts'], [[63, 50, 12]])
        pcbs = sorted((k['board'], k['box'][2]) for k in scene['fixed'] if k['ref'] == 'PCB')
        self.assertEqual(pcbs, [('A', 8), ('B', 8)])
        self.assertEqual(scene['gap'], 1)
        self.assertEqual(len(scene['sources']), 4)
        self.assertEqual(len(scene['fixed']), 39)

    def test_exits_and_rotation_distinguish_holes_from_new_clearances(self):
        c = self.scene['cases']
        self.assertTrue(c['C00']['passed'] and c['C03']['passed'])
        self.assertEqual(c['C03']['changes'], 0)
        self.assertEqual([i['board'] for i in c['C01']['issues']], ['A', 'B'])
        self.assertAlmostEqual(c['C01']['issues'][0]['actual'], .4)
        self.assertAlmostEqual(c['C02']['issues'][1]['actual'], -.2)
        self.assertEqual(c['A01']['changes'], 4)
        self.assertTrue(c['A01']['same_holes'])
        self.assertEqual(c['A02']['movement'], [-6, 0])
        self.assertTrue(c['A02']['same_holes'])
        self.assertEqual(c['A03']['movement'], [.25, 0])
        self.assertTrue(all(k['same_holes'] for k in c.values()))

    def test_user_file_is_never_overwritten_and_export_is_reproducible(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'scene.js'
            run_build('--snapshot', str(path))
            before = path.read_bytes()
            self.assertEqual(before, self.data)
            self.assertIn(b'after-A', before)
            self.assertNotIn(str(ROOT).encode(), before)
            self.assert_protected('--snapshot', path)

    def test_portable_file_runs_from_its_own_directory(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / '部署测试.html'
            run_build('--output', str(out))
            data = out.read_text('utf-8')
            self.assertIn('data:image/png;base64,', data)
            self.assertIn('折返', data)
            self.assertNotIn('<script src=', data)
            self.assertNotIn('../../assets/', data)
            self.assertNotIn('href="style.css"', data)
            self.assert_protected('--output', out)
