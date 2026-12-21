"""Exercise the signed feed, byte checks, extraction and fallback offline."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless


class UpdateTests(TestCase):
    @skipUnless(sys.platform=="win32","CNG is supplied by Windows")
    def test_windows_accepts_publisher_signature_only_for_original_bytes(self):
        import base64
        from board_shell.update_signature import valid
        signed=b"BoardShell public update signature self-test"
        proof=base64.b64decode("IphWmxeOYT8osx3OfbYt85+jWxZzVNK0ONpdwI6caHes8/9Pv+zIqnJyiI0GYln82KOxJ24wOUoBNAZqlnKGD+WmYyQ/xfpXTqxiDO2OT+zn5t/5cLKfx/yZika1OrDK8w/NUY4jiLuPvu3BEz7p5Zv72yw0tn6RJzkdd9COmrvsqipuOW47oMsvOlRuDjO42KH6lAFetCVy8B0mecpkx/daQ7ouYtaL2KBJtMGtUR0Jcl23Xj6u4CPoirEUOKu2AIpAvxW0+OEvylvdB0Jm05NbJMBg8NmdQ3dwfTLDp7Ph3N0BLB3DuvyZGjuJZ7jpYPy1ec1ARuIdfCnI9CU1ucSC675tqAVoy0KIJU2zEjzYhM0nCH7TD65hDA4q4c6WzMhL0vPHrOZdEUx5SwiIg5f/ie2mBx8GYyrpY6KXboFYsm6hmxq7QUOc52ptaBaKCotT6LutvPohmSdhXMtMn+jMB4a7Nu5ZEXM8+FtJ7znsDeL4L0+TiaiGK/5kj3V+")
        self.assertTrue(valid(signed,proof))
        self.assertFalse(valid(signed+b"!",proof))
        self.assertFalse(valid(signed,proof[:80]))

    def test_download_isolated_install_and_fallback(self):
        import io,json,zipfile,base64,hashlib
        from unittest.mock import patch
        from board_shell.windows_update import check, current, rollback, tree_digest, APP, CLI
        with TemporaryDirectory() as folder:
            home=Path(folder)/"old"
            new=Path(folder)/"new"
            for root in (home,new):
                root.mkdir()
                for name in (APP,CLI,"_internal/tcl.dll"):
                    (root/name).parent.mkdir(exist_ok=True)
                    (root/name).write_bytes(root.name.encode())
            original=home/".runtime"/"keep.bscproj"
            original.parent.mkdir()
            original.write_bytes(b"unsaved")
            zipdata=io.BytesIO()
            with zipfile.ZipFile(zipdata,"w") as z:
                for f in new.rglob("*"):
                    if f.is_file():
                        z.write(f,"BoardShellCheck/"+f.relative_to(new).as_posix())
            raw=zipdata.getvalue()
            body=dict(schema="board-shell/windows-1",version="1.2.3",size=len(raw),
                      sha256=hashlib.sha256(raw).hexdigest(),tree=tree_digest(new))
            envelope=json.dumps(dict(body=base64.b64encode(json.dumps(body).encode()).decode(),
                                     signature="AAAA")).encode()
            def download(name,limit):
                return envelope if name=="latest.json" else raw
            with patch("board_shell.update_signature.valid",return_value=True):
                r=check(home,"1.2.1",download=download)
                self.assertEqual(r["state"],"ready")
                path=current(home,"1.2.1")
                self.assertTrue(path.is_relative_to(home/".updates"))
                self.assertEqual((path/APP).read_bytes(),b"new")
                self.assertIsNone(current(home,"1.2.3"))
                self.assertEqual(check(home,"1.2.3",download=download)["state"],"current")
                (path/CLI).write_bytes(b"damaged")
                self.assertIsNone(current(home,"1.2.1"))
                rollback(home)
                self.assertIsNone(current(home,"1.2.1"))
                self.assertEqual((home/APP).read_bytes(),b"old")
                self.assertEqual(original.read_bytes(),b"unsaved")

    def test_invalid_archives_inactive_updates_and_no_downgrade(self):
        import io,zipfile
        from board_shell.windows_update import _unpack, due, configure, rollback, remember, automatic, home_for
        with TemporaryDirectory() as folder:
            home=Path(folder)/"BoardShellCheck"
            home.mkdir()
            for name in ("BoardShellCheck/../wrong.txt","other/x","BoardShellCheck/C:/X",
                         "BoardShellCheck/.runtime/preferences.json","BoardShellCheck/NUL"):
                stream=io.BytesIO()
                with zipfile.ZipFile(stream,"w") as z:
                    z.writestr(name,b"x")
                with self.assertRaises(ValueError):
                    _unpack(stream.getvalue(),home)
            self.assertFalse((home/"wrong.txt").exists())
            self.assertTrue(due(home))
            remember(home,"current","1.0.0")
            self.assertFalse(due(home))
            configure(home,False)
            self.assertFalse(automatic(home))
            configure(home,True)
            self.assertTrue(automatic(home))
            rollback(home)
            self.assertFalse(due(home))
            target=home/".updates"/"v1.2.3-abcd01234567"/"BoardShellCheck"
            self.assertEqual(home_for(target),home)
