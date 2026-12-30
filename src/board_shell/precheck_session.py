"""Bounded, in-memory reuse of validated EDA reads in one desktop session."""
from collections import OrderedDict
from pathlib import Path

from . import eda
from .input_guard import check_destination
from .rear_map import from_native


def _tool(cli):
    try:
        exe = Path(cli).resolve(strict=True)
        info = exe.stat()
        return (exe, info.st_ino, info.st_size, info.st_mtime_ns) if exe.is_file() else None
    except (OSError, RuntimeError, ValueError):
        return None


class NativeReads:
    """One worker at a time. Never retain editable mounting or thermal data."""

    def __init__(self):
        self.reused = False
        self._boards = OrderedDict()

    def read(self, path, cli, work, ident):
        self.reused = False
        check_destination(work, [path])
        key = (Path(path).absolute(), ident)
        tool = _tool(cli)
        prior = self._boards.pop(key, None)
        if prior and tool and prior[0] == tool and not Path(path).is_symlink():
            if eda.project_matches_snapshot(path, prior[1]):
                self._boards[key] = prior
                self.reused = True
                return prior[2]
        data = eda.read_project(cli, path, ident, work, read_single=True, rear_envelopes=True)
        if not data.get("outline"):
            return data.get("pcbs", [])
        board = from_native(data)
        if (tool and tool == _tool(cli) and board.digest and data.get("source_files")
                and not any("未确认关闭" in s for s in data.get("warnings", ()))):
            proof = dict(source_files=dict(data["source_files"]), source_sha256=board.digest)
            self._boards[key] = (tool, proof, board)
            while len(self._boards) > 3:
                self._boards.popitem(last=False)
        return board
