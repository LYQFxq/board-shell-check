"""Publish once into a new directory. Replay regenerates bytes from the original cover."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile

from .core import ValidationError
from .curve_study import _read
from .input_guard import check_destination
from .retro_input import dimensions_template, from_snapshot, snapshot
from .retrofit import study
from .retro_print import BACK_FILES

RECORD="retrofit.json"
REPORT="换板报告.html"
KNOWN_FILES=frozenset(BACK_FILES).union({
    "gauge.stl","mockup.stl","cover.stl","section-before.stl","section-after.stl",
    "contact-gauge.stl","sink-gauge.stl","frame.stl","frame.dxf","frame-profile.dxf",
    "adapter.stl","spacer.stl","board.json","dimensions.csv",RECORD,REPORT,
})


def _digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def _json(doc):
    return (json.dumps(doc,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode("utf8")


def _files(result,*,legacy=False):
    from .retro_report import html
    files={**result.files,"board.json":_json(snapshot(result.board))}
    if result.report.get("frame",{}).get("supports"):
        from .frame_drawing import drawing
        files["frame.dxf"]=drawing(result.report["frame"])
        files["frame-profile.dxf"]=drawing(result.report["frame"],profile=True)
    if result.board.missing:
        try:
            refs=[r["ref"] for r in result.board.items[1:]]+list(result.board.missing)
            files["dimensions.csv"]=dimensions_template(refs)
        except ValidationError:
            pass
    files[REPORT]=html(result,legacy=legacy).encode("utf8")
    files[RECORD]=_json(dict(result.report,
        files={k:hashlib.sha256(v).hexdigest() for k,v in sorted(files.items())}))
    return files


def publish(result,source,folder):
    dest=Path(folder).absolute()
    if dest.exists() or dest.is_symlink():
        raise ValidationError("目标已存在，请改用新的方案目录，旧结果会保留。")
    check_destination(dest,[source])
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fit-",dir=dest.parent) as tmp:
        stage=Path(tmp)/"new"
        stage.mkdir()
        for name,data in _files(result).items():
            if name not in KNOWN_FILES:
                raise ValidationError("出现未定义的导出内容。")
            file=stage/name
            file.write_bytes(data)
            if _digest(file)!=hashlib.sha256(data).hexdigest():
                raise ValidationError("写入后内容不一致，请检查目标磁盘。")
        if _digest(source)!=result.report["before"]["source_sha256"]:
            raise ValidationError("原壳已改变。已取消导出，请重新计算。")
        stage.rename(dest)
    return dest/REPORT


def replay(source,folder,progress=None):
    dest=Path(folder)
    if dest.name==RECORD and dest.is_file():
        dest=dest.parent
    doc=_read(dest/RECORD,"换板记录")
    if doc.get("schema")!="board-shell/retrofit-1" or not isinstance(doc.get("options"),dict):
        raise ValidationError("请选择由旧壳换板生成的 retrofit.json。")
    options=doc["options"]
    if set(options)-{"drop","frame","avoid","sink_size","pad","sink_rotation"}!={"part","units","mode","gap","wall","allow","module","power","rise","flow","hot"}:
        raise ValidationError("输入参数不完整，请恢复原换板记录。")
    if not isinstance(doc.get("before"),dict) or _digest(source)!=doc["before"].get("source_sha256"):
        raise ValidationError("请选择当时使用的原壳 STL。")
    original=doc["before"].get("source")
    if (not isinstance(original,str) or not original or len(original)>255 or
            Path(original).name!=original or any(ord(c)<32 for c in original)):
        raise ValidationError("复查记录中的原始显示文件名无效。")
    result=study(source,from_snapshot(doc.get("input")),progress=progress,**options)
    # Regenerate labels exactly as exported. The recorded basename is display
    # text only, never a path to open. Geometry must match the trusted input.
    if result.report["before"]["source_sha256"]!=doc["before"]["source_sha256"]:
        raise ValidationError("复核期间原壳内容已变化，请重试。")
    for step in ("before","after"):
        row=result.report[step]
        if row["source_sha256"]==doc["before"]["source_sha256"]:
            row["source"]=original
    expected=_files(result)
    # Archived reports keep their original wording. Accept only an exact
    # re-render of the older format, including the corresponding manifest.
    if not isinstance(doc.get("files"),dict):
        raise ValidationError("缺少原始文件清单，请恢复换板记录。")
    if doc["files"].get(REPORT)!=hashlib.sha256(expected[REPORT]).hexdigest():
        old=_files(result,legacy=True)
        if doc.get("files",{}).get(REPORT)==hashlib.sha256(old[REPORT]).hexdigest():
            expected=old
    # A carried-over gauge could be mistaken for an approved part. Keep
    # user notes/photos untouched and reject only our reserved filenames.
    for entry in dest.iterdir():
        if entry.name.casefold() in KNOWN_FILES and entry.name not in expected:
            raise ValidationError(f"目录混有非本次导出文件 {entry.name}，请将其另存后再复核。")
    for name,raw in expected.items():
        path=dest/name
        if (path.is_symlink() or not path.is_file() or path.stat().st_size!=len(raw) or
                _digest(path)!=hashlib.sha256(raw).hexdigest()):
            raise ValidationError(f"{name} 与重新生成的结果不一致，请从原始工程重新导出。")
    return result
