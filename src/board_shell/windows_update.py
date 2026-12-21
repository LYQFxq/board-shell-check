"""Signed, versioned Windows portable installs. No in-place replacement or project upload."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import time
import uuid
import zipfile

from . import update_signature
from .core import ValidationError
from .input_guard import read_object

APP,CLI="板壳校核.exe","BoardShellCLI.exe"
BASE="BoardShellCheck"
REPOSITORY="LYQFxq/board-shell-check"
BRANCH="windows"
MAX_ZIP=92*1024**2
MAX_TREE=400*1024**2
LIMIT=12288


def _version(value):
    if not isinstance(value,str) or not re.fullmatch(r"(?:0|[1-9]\d{0,4})(?:\.(?:0|[1-9]\d{0,4})){2}",value,re.ASCII):
        raise ValidationError("更新版本格式不受支持。")
    return tuple(map(int,value.split(".")))


def manifest(raw):
    if len(raw)>LIMIT:
        raise ValidationError("更新清单过大。")
    doc=read_object(raw,"发布清单")
    if set(doc)!={"body","signature"} or not all(isinstance(v,str) for v in doc.values()):
        raise ValidationError("更新清单不完整。")
    body=base64.b64decode(doc["body"],validate=True)
    if not update_signature.valid(body,base64.b64decode(doc["signature"],validate=True)):
        raise ValidationError("更新签名无效，已保留本机版本。")
    value=read_object(body,"发布版本")
    if set(value)!={"schema","size","tree","sha256","version"} or value["schema"]!="board-shell/windows-1":
        raise ValidationError("不支持的发布格式。")
    _version(value["version"])
    if type(value["size"]) is not int or not 1<=value["size"]<=MAX_ZIP:
        raise ValidationError("包大小不在便携版允许范围内。")
    for key in ("tree","sha256"):
        if not isinstance(value[key],str) or not re.fullmatch("[a-f0-9]{64}",value[key]):
            raise ValidationError("缺少安装文件摘要。")
    return value


def _link(path):
    return path.is_symlink() or (path.exists() and
           bool(getattr(path.lstat(),"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT))


def _area(home):
    folder=Path(home)/".updates"
    if _link(folder):
        raise ValidationError("更新目录不能指向外部位置。")
    return folder


def home_for(path):
    """Keep settings in the original app, including after launching an installed version."""
    path=Path(path)
    if (path.name==BASE and path.parent.parent.name==".updates" and
            re.fullmatch(r"v\d+\.\d+\.\d+-[0-9a-f]{12}",path.parent.name)):
        return path.parents[2]
    return path


def tree_digest(folder):
    """Bind every installed filename and byte, and reject links before traversal."""
    root=Path(folder)
    if _link(root) or not root.is_dir():
        raise ValidationError("安装目录无效。")
    rows=[]
    total=0
    todo=[root]
    while todo:
        for path in todo.pop().iterdir():
            if _link(path):
                raise ValidationError("安装包不允许链接或目录联接。")
            if path.is_dir():
                todo.append(path)
                continue
            if not path.is_file():
                raise ValidationError("安装包含非普通文件。")
            total+=path.stat().st_size
            if total>MAX_TREE or len(rows)>=6000:
                raise ValidationError("安装文件过多或过大。")
            with path.open("rb") as f:
                rows.append((path.relative_to(root).as_posix(),hashlib.file_digest(f,"sha256").hexdigest()))
    return hashlib.sha256(json.dumps(sorted(rows),ensure_ascii=False,separators=(",",":")).encode()).hexdigest()


def _unpack(raw,folder):
    seen=set()
    total=0
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if len(z.infolist())>6000:
            raise ValidationError("压缩包条目过多。")
        for item in z.infolist():
            parts=item.filename.rstrip("/").split("/")
            if (not parts or parts[0]!=BASE or item.orig_filename!=item.filename or
                    item.flag_bits&1 or stat.S_ISLNK(item.external_attr>>16) or
                    any(p in ("",".","..") or p[-1] in " ." or
                        re.search(r'[\\:<>|?*"\x00-\x1f]',p) or Path(p).is_reserved() for p in parts)
                    or (len(parts)>1 and parts[1].casefold() in (".runtime",".updates"))):
                raise ValidationError("更新包含不支持的目录或文件名。")
            key="/".join(parts).casefold()
            if key in seen:
                raise ValidationError("更新包存在同名文件。")
            seen.add(key)
            total+=item.file_size
            if total>MAX_TREE:
                raise ValidationError("更新解压体积过大。")
            target=folder.joinpath(*parts)
            if item.is_dir():
                target.mkdir(parents=True,exist_ok=True)
                continue
            target.parent.mkdir(parents=True,exist_ok=True)
            with z.open(item) as source,target.open("xb") as dest:
                left=item.file_size
                while left:
                    part=source.read(min(left,1024*1024))
                    if not part:
                        raise ValidationError("压缩内容不完整。")
                    dest.write(part)
                    left-=len(part)
    target=folder/BASE
    if not all((target/name).is_file() for name in (APP,CLI)):
        raise ValidationError("更新包缺少桌面程序或命令行入口。")
    return target


def _write(file,data):
    file.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.NamedTemporaryFile(dir=file.parent,delete=False) as f:
        f.write(json.dumps(data,ensure_ascii=False).encode())
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name,file)


def _read(file,limit=LIMIT*2):
    if _link(file) or not file.is_file():
        return {}
    with file.open("rb") as f:
        raw=f.read(limit+1)
    if len(raw)>limit:
        raise ValidationError("更新记录过长。")
    return read_object(raw,"更新记录")


def current(home,running):
    """Check the signature, version and the *installed* tree on every redirection."""
    try:
        area=_area(home)
        state=_read(area/"active.json")
        if not state:
            return None
        body=manifest(base64.b64decode(state["feed"],validate=True))
        v=body["version"]
        if _version(v)<=_version(running) or not re.fullmatch("v"+re.escape(v)+"-[0-9a-f]{12}",state["slot"]):
            return None
        slot=area/state["slot"]
        target=slot/BASE
        if _link(slot) or tree_digest(target)!=body["tree"]:
            return None
        return target
    except (OSError,ValueError,KeyError,TypeError,ValidationError):
        return None


def configure(home,enabled):
    _write(_area(home)/"settings.json",dict(auto=bool(enabled)))


def automatic(home):
    try:
        return _read(_area(home)/"settings.json").get("auto",True) is True
    except (ValidationError,OSError):
        return False


def rollback(home):
    configure(home,False)
    _write(_area(home)/"active.json",{})


def fetch(name,limit):
    import urllib.request
    import urllib.error
    import urllib.parse
    if name!="latest.json" and not re.fullmatch(r"BoardShellCheck-\d+\.\d+\.\d+\.zip",name):
        raise ValidationError("不支持的更新文件名。")
    urls=[f"https://raw.githubusercontent.com/{REPOSITORY}/{BRANCH}/{name}",
          f"https://api.github.com/repos/{REPOSITORY}/contents/{name}?ref={BRANCH}"]
    for url in urls:
        req=urllib.request.Request(url,headers={"User-Agent":"BoardShellCheck-Windows",
                                                "Accept":"application/vnd.github.raw+json"})
        try:
            with urllib.request.urlopen(req,timeout=12) as res:
                final=urllib.parse.urlsplit(res.geturl())
                if final.scheme!="https" or final.hostname not in ("raw.githubusercontent.com","api.github.com"):
                    raise ValidationError("更新地址不匹配。")
                data=res.read(limit+1)
                if len(data)>limit:
                    raise ValidationError("下载超出清单规定大小。")
                return data
        except (urllib.error.URLError,OSError,TimeoutError):
            continue
    raise ValidationError("暂时无法连接 GitHub，当前版本可继续使用。")


def check(home,running,*,install=True,download=fetch,background=False,progress=None):
    progress=progress or (lambda _:None)
    progress("正在读取 GitHub 更新清单…")
    feed=download("latest.json",LIMIT)
    release=manifest(feed)
    new=release["version"]
    if _version(new)<=_version(running):
        return dict(state="current",version=running)
    if not install:
        return dict(state="available",version=new)
    area=_area(home)
    old=current(home,running)
    if old and _version(old.parent.name[1:].split("-")[0])>=_version(new):
        return dict(state="ready",version=old.parent.name[1:].split("-")[0])
    progress(f"正在下载 {new}，原版本将保留…")
    raw=download(f"BoardShellCheck-{new}.zip",release["size"])
    if len(raw)!=release["size"] or hashlib.sha256(raw).hexdigest()!=release["sha256"]:
        raise ValidationError("下载内容与签名清单不一致，已停止切换。")
    area.mkdir(exist_ok=True)
    progress("正在解压并核对所有程序文件…")
    with tempfile.TemporaryDirectory(prefix="prepare-",dir=area) as tmp:
        target=_unpack(raw,Path(tmp))
        if tree_digest(target)!=release["tree"]:
            raise ValidationError("安装结果校验失败，已保留旧版。")
        if background and not automatic(home):
            return dict(state="paused",version=running)
        slot="v"+new+"-"+uuid.uuid4().hex[:12]
        (area/slot).mkdir()
        target.rename(area/slot/BASE)
        _write(area/"active.json",dict(slot=slot,feed=base64.b64encode(feed).decode()))
    return dict(state="ready",version=new)

def remember(home,state,version):
    _write(_area(home)/"last.json",dict(time=time.time(),state=state,version=version))


def due(home):
    if not automatic(home):
        return False
    try:
        seen=_read(_area(home)/"last.json")
        elapsed=time.time()-float(seen.get("time",0))
        interval=1800 if seen.get("state")=="error" else 12*3600
        return not 0<=elapsed<interval
    except (OSError,ValueError,TypeError):
        return True


def redirect(root,running,args):
    """Called by the frozen launcher. All new processes have a fresh PyInstaller runtime."""
    import subprocess
    import sys
    if home_for(root)!=root or args[:1]==["update"] and args[1:2]==["rollback"]:
        return None
    target=current(root,running)
    if target is None:
        return None
    is_cli=Path(sys.executable).name.casefold()==CLI.casefold()
    exe=target/(CLI if is_cli else APP)
    try:
        child=subprocess.Popen([str(exe),*args],env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT="1"))
        return child.wait() if is_cli else 0
    except OSError:
        return None


def command(args,root,running):
    import argparse
    import sys
    parser=argparse.ArgumentParser(prog="BoardShellCLI update",description="Windows 便携版更新")
    parser.add_argument("action",choices=("status","check","install","enable","disable","rollback"))
    a=parser.parse_args(args)
    for stream in (sys.stdout,sys.stderr):
        if hasattr(stream,"reconfigure"):
            stream.reconfigure(encoding="utf8")
    home=home_for(root)
    try:
        if a.action in ("enable","disable","install","rollback") and not getattr(sys,"frozen",False):
            raise ValidationError("更新安装与开关仅用于 Windows 便携版。")
        info=dict(state="status",version=running)
        if a.action=="rollback":
            rollback(home)
            info.update(state="rollback")
        elif a.action in ("enable","disable"):
            configure(home,a.action=="enable")
        elif a.action in ("check","install"):
            info=check(home,running,install=a.action=="install")
            if a.action=="install":
                remember(home,info["state"],info["version"])
        info["auto"]=automatic(home)
        print(json.dumps(info,ensure_ascii=False))
        return 0
    except (OSError,ValueError,RuntimeError,zipfile.BadZipFile) as e:
        print(str(e),file=sys.stderr)
        return 2
