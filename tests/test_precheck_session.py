"""Repeated board reads must not skip the original saved-project checks."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from board_shell import eda


def fixture(path, ident=None):
    return dict(source_sha256=eda.project_fingerprint(path), source_files=eda._file_hashes(path),
                source_name=path.name, outline=[(0,0),(0,50),(80,50),(80,0)], holes=[],
                pcbs=[{"id":ident or "main"}], pcb_id=ident or "main", warnings=[])


class ReadAgain(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.path=self.root/"main.eprj3"
        self.path.write_text("sample", encoding="utf8")
        self.cli=self.root/"test-cli.exe"
        self.cli.write_bytes(b"sample")
        self.pcb=self.root/"pcb"/"test.epcb2"
        self.pcb.parent.mkdir()
        self.pcb.write_bytes(b"plate-v1")

    def test_verify_bytes_including_pcb_before_reusing_a_native_read(self):
        from board_shell.precheck_session import NativeReads
        cache=NativeReads()
        def call():
            return cache.read(self.path,self.cli,self.root,None)
        with patch.object(eda,"read_project",side_effect=lambda *a,**k:fixture(self.path)) as reader:
            first=call()
            self.assertIs(first,call())
            self.assertEqual(reader.call_count,1)
            stamp=self.pcb.stat()
            self.pcb.write_bytes(b"plate-v2")
            os.utime(self.pcb,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
            changed=call()
            self.assertIsNot(changed,first)
            self.assertNotEqual(first.digest,changed.digest)
            self.assertIs(changed,call())
            self.assertEqual(reader.call_count,2)

    def test_same_name_separate_roots_different_pcb_and_library_changes(self):
        from board_shell.precheck_session import NativeReads
        cache=NativeReads()
        other=self.root/"other"/self.path.name
        other.parent.mkdir()
        other.write_bytes(self.path.read_bytes())
        def fresh(cli,path,ident,work,**kw):
            return fixture(path,ident)
        def load(path=self.path,ident=None):
            return cache.read(path,self.cli,self.root,ident)
        with patch.object(eda,"read_project",side_effect=fresh) as reader:
            a=load()
            self.assertIsNot(a,load(other))
            self.assertIsNot(a,load(self.path,"second"))
            self.assertIs(a,load())
            self.assertEqual(reader.call_count,3)
            local=self.root/"part.efoo2"
            local.write_bytes(b"footprint")
            amended=load()
            self.assertNotEqual(amended.digest,a.digest)
            local.unlink()
            self.assertEqual(load().digest,a.digest)
            self.cli.write_bytes(b"new CLI version")
            load()
            self.assertFalse(cache.reused)
            self.assertEqual(reader.call_count,6)
            for ident in ("1","2","3"):
                load(ident=ident)
            load()
            self.assertFalse(cache.reused)
            self.assertEqual(reader.call_count,10)

    def test_dont_cache_chooser_or_fall_back_to_old_data_on_read_error(self):
        from board_shell.precheck_session import NativeReads
        from board_shell.core import ValidationError
        cache=NativeReads()
        def load():
            return cache.read(self.path,self.cli,self.root,None)
        pick=[{"id":"first"},{"id":"second"}]
        with patch.object(eda,"read_project",side_effect=[
                dict(pcbs=pick),fixture(self.path),ValidationError("关联文件已变"),fixture(self.path)]) as reader:
            self.assertEqual(load(),pick)
            before=load()
            self.pcb.write_bytes(b"different")
            with self.assertRaisesRegex(ValidationError,"已变"):
                load()
            self.assertFalse(cache.reused)
            self.pcb.write_bytes(b"plate-v1")
            self.assertIsNot(load(),before)
            self.assertEqual(reader.call_count,4)
