"""Build the exact portable archive after a clean dependency and privacy audit."""
from __future__ import annotations

import argparse
from pathlib import Path
import hashlib
import json
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from board_shell import DESKTOP_BUILD
from board_shell.windows_update import BASE,CLI,_unpack,tree_digest,MAX_ZIP


def package(folder,audit,dest):
    if folder.name!=BASE or not folder.is_dir() or dest.exists():
        raise ValueError("请提供完成审核的 BoardShellCheck 和全新的保存目录。")
    result=json.loads(audit.read_bytes())
    if result.get("status")!="pass" or not result.get("scan_complete",result.get("summary",{}).get("scan_complete")):
        raise ValueError("缺少完整的通过记录。")
    known={it["path"]:it["sha256"] for it in result["manifest"]}
    original=tree_digest(folder)
    files=sorted(f for f in folder.rglob("*") if f.is_file())
    if len(known)!=len(files) or any(
            known.get(f.relative_to(folder).as_posix())!=hashlib.sha256(f.read_bytes()).hexdigest()
            for f in files):
        raise ValueError("与审核清单不一致。")
    version=subprocess.check_output([str(folder/CLI),"--version"],timeout=25).decode("ascii").strip()
    if version!=DESKTOP_BUILD:
        raise ValueError("源码版本与程序版本不一致。")
    dest.mkdir(parents=True)
    output=dest/f"BoardShellCheck-{version}.zip"
    with zipfile.ZipFile(output,"x",zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
        for path in files:
            archive.write(path,BASE+"/"+path.relative_to(folder).as_posix())
    if output.stat().st_size>MAX_ZIP:
        raise ValueError("便携包过大。")
    with tempfile.TemporaryDirectory() as tmp:
        if tree_digest(_unpack(output.read_bytes(),Path(tmp)))!=original:
            raise ValueError("可安装文件与目录快照不一致。")
    body=dict(schema="board-shell/windows-1",version=version,size=output.stat().st_size,
              sha256=hashlib.sha256(output.read_bytes()).hexdigest(),tree=original)
    (dest/"payload.json").write_bytes(json.dumps(body,sort_keys=True,separators=(",",":")).encode())
    print(json.dumps(body))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for name in ("app","audit","out"):
        parser.add_argument("--"+name,type=Path,required=True)
    args=parser.parse_args()
    package(args.app.resolve(),args.audit,args.out)
