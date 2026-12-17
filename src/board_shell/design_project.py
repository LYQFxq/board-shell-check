"""Portable, editable design state. Only the four reviewed A/B inputs may be embedded."""
from contextlib import ExitStack
from dataclasses import dataclass, field
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
import os
import zlib

from .core import ValidationError
from .input_guard import read_object
from .layout import FACES
from .layout_project import as_bytes, assess, assert_current, baseline, decode, open_plan
from .layout_reuse import DEFAULTS
from .layout_scene import manual_scene, review_scene
from .module_library import fields

SCHEMA = "board-shell/design-1"
PROOFS = ("review.json", "after-A/检查结果.json", "after-B/检查结果.json", "revised-tray.stl")
INDEX = "design.json"
MAX_INDEX = 8 << 20
MAX_FILE = 64 << 20
MAX_TOTAL = 100 << 20


@dataclass
class Project:
    scene: dict
    plan: dict | None
    selected: str
    face: str
    token: str
    _resources: ExitStack = field(repr=False)

    def close(self):
        self._resources.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def _view(plan, selected, face):
    if not isinstance(face, str) or face not in FACES:
        raise ValidationError("工程安装面无效。")
    ids = [row["id"] for row in plan["placements"]] if plan else []
    if not isinstance(selected, str) or selected and selected not in ids:
        raise ValidationError("工程选中件不在当前排布中。")
    return selected or (ids[0] if ids else ""), face


def _read(path):
    with path.open("rb") as stream:
        raw = stream.read(MAX_TOTAL + 1)
    if len(raw) > MAX_TOTAL:
        raise ValidationError("工程超过 100 MiB，请分开保存。")
    return raw


def _unpack(raw, resources, scratch):
    with ZipFile(BytesIO(raw)) as archive:
        items = archive.infolist()
        names = {e.filename for e in items}
        if (len(items) != len(names) or names not in ({INDEX}, {INDEX, *PROOFS})
                or sum(e.file_size for e in items) > MAX_TOTAL
                or any(e.compress_type not in (ZIP_STORED, ZIP_DEFLATED) or e.flag_bits & 1
                       or e.file_size > (MAX_INDEX if e.filename == INDEX else MAX_FILE)
                       for e in items)):
            raise ValidationError("工程文件清单不符、容量过大或压缩方式不受支持。")
        doc = read_object(archive.read(INDEX), "设计工程")
        keys = ("schema", "units", "space", "sources", "plan", "selected", "face")
        fields(doc, keys)
        if set(doc) != set(keys) or doc["schema"] != SCHEMA or doc["units"] != "mm":
            raise ValidationError("请选择本版毫米设计工程。")
        review = None
        if doc["space"] == "dual":
            if names != {INDEX, *PROOFS} or not isinstance(doc["sources"], dict) or set(doc["sources"]) != set(PROOFS):
                raise ValidationError("工程缺少完整的 A/B 复核资料。")
            review = Path(resources.enter_context(TemporaryDirectory(prefix=".bsc-", dir=scratch)))
            # Never use archive filenames as output paths.
            for name in PROOFS:
                content = archive.read(name)
                if sha256(content).hexdigest() != doc["sources"][name]:
                    raise ValidationError("工程内的 A/B 复核资料已变化。请重新保存。")
                dest = review / name
                dest.parent.mkdir(exist_ok=True)
                dest.write_bytes(content)
        elif names != {INDEX} or doc["sources"] != {}:
            raise ValidationError("自由内腔不能包含未关联的共壳复核资料。")
        plan = doc["plan"]
        if plan is not None:
            if (not isinstance(plan, dict) or "parts" not in plan or plan.get("space") != doc["space"]
                    or plan.get("sources") != doc["sources"]):
                raise ValidationError("工程中的排布与内腔、复核来源不一致。")
            scene, plan = decode(plan, {}, review)
            assess(scene, plan)
        else:
            scene = review_scene(review) if review else manual_scene(doc["space"])
        if scene["sources"] != doc["sources"]:
            raise ValidationError("工程内的复核来源不一致。")
        selected, face = _view(plan, doc["selected"], doc["face"])
        return scene, plan, selected, face


def open_project(path, *, scratch=None):
    """Own the extracted proof tree until the caller closes the project."""
    path = Path(path)
    raw = _read(path)
    with ExitStack() as resources:
        try:
            data = _unpack(raw, resources, scratch or path.parent)
        except (BadZipFile, EOFError, zlib.error, UnicodeError, RecursionError, NotImplementedError) as exc:
            raise ValidationError("设计工程损坏或版本不受支持，请换用完整的 .bscproj 文件。") from exc
        return Project(*data, sha256(raw).hexdigest(), resources.pop_all())


def old_panel(scene, plan, path):
    """Register actual installed geometry, never the older baseline nested inside it."""
    assert_current(scene)
    source = Path(path)
    if source.suffix.lower() == ".bscproj":
        with open_project(source) as doc:
            prior = doc.plan
    else:
        review = scene.proof.path.parent if scene["kind"] == "dual" else None
        _, prior = open_plan(source, {}, review)
    if not prior:
        raise ValidationError("所选旧工程没有安装元件，请选择已装配的工程。")
    if prior["space"] != plan["space"] or prior["sources"] != plan["sources"]:
        raise ValidationError("内腔尺寸或共壳复核来源不同。请先核对两版装配基准。")
    proposed = dict(plan, baseline=baseline(prior), reuse=dict(plan.get("reuse", DEFAULTS)))
    assess(scene, proposed)
    return proposed


def _require_revision(path, expected):
    if expected is None:
        if os.path.lexists(path):
            raise ValidationError("文件已存在，请另存为新工程。")
    elif (not isinstance(expected, str) or not path.is_file() or path.is_symlink()
          or sha256(_read(path)).hexdigest() != expected):
        raise ValidationError("工程已在其他位置变化或被删除，请另存为新工程。")


def save_project(path, scene, plan, *, selected="", face="top", expected=None):
    """Check an independent read-back before atomically publishing this local revision."""
    path = Path(path)
    if path.suffix.lower() != ".bscproj":
        raise ValidationError("工程请保存为 .bscproj。")
    _require_revision(path, expected)
    assert_current(scene)
    if plan is not None:
        assess(scene, plan)
    selected, face = _view(plan, selected, face)
    dual = scene["kind"] == "dual"
    doc = dict(schema=SCHEMA, units="mm", space="dual" if dual else scene["box"][3:],
               sources=scene["sources"], plan=plan, selected=selected, face=face)
    index = as_bytes(doc)
    if len(index) > MAX_INDEX:
        raise ValidationError("工程参数超过 8 MiB，请精简元件快照。")
    with TemporaryDirectory(dir=path.parent, prefix=".saving-") as tmp:
        draft = Path(tmp)/"design.bscproj"
        with ZipFile(draft, "x", compression=ZIP_DEFLATED) as archive:
            archive.writestr(INDEX, index)
            if dual:
                for name in PROOFS:
                    data = _read(scene.proof.path.parent/name)
                    if sha256(data).hexdigest() != scene["sources"].get(name):
                        raise ValidationError("共壳数据已变化，请重新复核后保存。")
                    archive.writestr(name, data)
        with open_project(draft, scratch=tmp) as copy:
            if copy.scene != scene or copy.plan != plan:
                raise ValidationError("工程回读不一致，原文件保持不变。")
            token = copy.token
        assert_current(scene)
        _require_revision(path, expected)
        if expected is not None:
            draft.replace(path)
        elif os.name == "nt":
            draft.rename(path)
        else:
            os.link(draft, path)
        return token
