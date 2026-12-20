"""Repeatable CPU-only benchmark for the disposable STL preview renderer."""
from __future__ import annotations

import argparse
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from board_shell.stl import read_stl
from board_shell.ui_mesh import prepare_preview, preview_request


class _Flag:
    def __init__(self, value=False):
        self.value = value

    def get(self):
        return self.value


def benchmark(path: Path, width: int, height: int, wireframe: bool) -> dict:
    started = time.perf_counter()
    model = read_stl(path, "mm")
    loaded = time.perf_counter()
    app = SimpleNamespace(stl_model=model, model_turn=0, _px=lambda value: value,
                          wireframe=_Flag(wireframe))
    request = preview_request(app, width, height)
    requested = time.perf_counter()
    frame = prepare_preview(request, threading.Event())
    rendered = time.perf_counter()
    return {
        "file": str(path),
        "file_bytes": path.stat().st_size,
        "triangles": len(model["triangles_mm"]),
        "preview_faces": frame["face_count"],
        "wireframe": wireframe,
        "raster": f'{frame["width"]}x{frame["height"]}',
        "image_bytes_base64": len(frame["png_b64"]),
        "read_seconds": round(loaded-started, 4),
        "request_setup_seconds": round(requested-loaded, 4),
        "worker_render_seconds": round(rendered-requested, 4),
        "total_seconds": round(rendered-started, 4),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("stl", nargs="+", type=Path)
    parser.add_argument("--size", nargs=2, type=int, default=(710, 420))
    parser.add_argument("--wireframe", action="store_true")
    args = parser.parse_args()
    for path in args.stl:
        print(benchmark(path, *args.size, args.wireframe))


if __name__ == "__main__":
    main()
