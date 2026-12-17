"""Local, portable user library. The bundled catalogue is immutable."""
from datetime import datetime
from pathlib import Path
import hashlib
import json
import os
import sys
import uuid

from .core import ValidationError
from .input_guard import read_object
from .module_library import pattern, catalog, read_catalog


def default_folder():
    override=os.environ.get("BOARDSHELL_LIBRARY")
    if override:
        return Path(override).resolve()
    if sys.platform=="win32" and Path("D:/").is_dir():
        return Path("D:/板壳校核/我的元件库")
    parent=Path(sys.executable).parent if getattr(sys,"frozen",False) else Path.cwd()
    return parent/"我的元件库"


def document(parts):
    return dict(schema="board-shell/modules-1",units="mm",parts=[parts[k] for k in sorted(parts)])


def encoded(parts):
    return (json.dumps(document(parts),ensure_ascii=False,allow_nan=False,indent=2)+"\n").encode("utf-8")


def _snapshot(path):
    if not path.exists():
        return None,b""
    if path.is_symlink() or not path.is_file() or path.stat().st_size>8*1024**2:
        raise ValidationError("自建元件库路径异常或超过 8 MiB，请检查目录。")
    raw=path.read_bytes()
    return hashlib.sha256(raw).hexdigest(),raw


class Shelf:
    def __init__(self,builtin,folder=None,*,allow_offline=False):
        self.folder=Path(folder) if folder is not None else default_folder()
        self.path=self.folder/"自建元件.json"
        self.builtin=read_catalog(builtin)
        try:
            self.reload()
        except (ValueError,OSError):
            if not allow_offline:
                raise
            # An unreadable user library must not prevent recovery of independent snapshots.
            self.unavailable=True
            self.users,self.all,self.sha={},dict(self.builtin),None

    def reload(self):
        sha,raw=_snapshot(self.path)
        items={}
        if sha is not None:
            data=read_object(raw,"自建元件库")
            if data!=document({}):
                items=catalog(data)
        self._check_ids(items)
        self.users=items
        self.all={**self.builtin,**items}
        self.sha=sha
        self.unavailable=False

    def _check_ids(self,items):
        ids=[key.upper() for key in (*self.builtin,*items)]
        if len(ids)!=len(set(ids)):
            raise ValidationError("元件编号已被使用，请换个编号。")

    def verify(self):
        if self.unavailable:
            raise ValidationError("自建元件库未载入。请先核对文件，再刷新元件库。")
        if self.sha!=_snapshot(self.path)[0]:
            raise ValidationError("元件库已由其他窗口修改，请先刷新元件库再复核。")

    def save(self,item,editing=None):
        p=pattern(item)
        key=p["id"]
        if editing is not None:
            if editing not in self.users or key!=editing:
                raise ValidationError("内置元件只读。另存为新件时请使用新编号。")
        elif key in self.all:
            raise ValidationError("编号已用。请改用新编号或选择编辑原件。")
        self._replace({**self.users,key:p})

    def archive(self,key):
        if key not in self.users:
            raise ValidationError("仅可归档自建元件。")
        self._replace({k:p for k,p in self.users.items() if k!=key})

    def merge(self,path):
        updates=read_catalog(path)
        conflicts=[k for k,v in updates.items() if k in self.all and v!=self.all[k]]
        if conflicts:
            raise ValidationError("库中已有不同尺寸或来源的编号 "+"、".join(conflicts[:6])+"，请先区分版本。")
        new={k:p for k,p in updates.items() if k not in self.all}
        if new:
            self._replace({**self.users,**new})
        return len(new)

    def export(self,path):
        self.verify()
        if not self.users:
            raise ValidationError("还没有可导出的自建元件。")
        if Path(path).suffix.lower()!=".json":
            raise ValidationError("元件库需保存为 .json。")
        with Path(path).open("xb") as f:
            f.write(encoded(self.users))

    def _replace(self,items):
        self._check_ids(items)
        if items:
            catalog(document(items))
        data=encoded(items)
        if len(data)>8*1024**2:
            raise ValidationError("自建元件超过 8 MiB，请换用独立库。")
        self.folder.mkdir(exist_ok=True,parents=True)
        lock=self.folder/".editing"
        tmp=self.folder/("write-"+uuid.uuid4().hex+".tmp")
        try:
            handle=lock.open("xb")
        except FileExistsError:
            raise ValidationError("元件库正在写入。异常退出后请核对库目录的 .editing 标记。") from None
        try:
            with handle:
                self.verify()
                raw=_snapshot(self.path)[1]
                if raw:
                    backups=self.folder/"历史"
                    backups.mkdir(exist_ok=True)
                    name=datetime.now().strftime("%Y%m%d-%H%M%S-%f")+"-"+self.sha[:10]+".json"
                    with (backups/name).open("xb") as f:
                        f.write(raw)
                with tmp.open("xb") as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
                self.verify()
                os.replace(tmp,self.path)
                self.reload()
        finally:
            tmp.unlink(missing_ok=True)
            lock.unlink(missing_ok=True)
