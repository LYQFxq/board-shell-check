"""Strict recalculation for the two unchanged curve and print document formats."""
import json
from . import __version__


def same_geometry(fresh,saved):
    """An explicitly reviewed version change may be the sole difference."""
    if saved.get("version") in ("0.7.0","0.8.0","0.8.1","0.9.0","0.9.1","0.9.2") and __version__=="0.9.3" and fresh["schema"] in (
            "board-shell/trial-1","board-shell/curve-fit-1"):
        saved=dict(saved,version=__version__)
    def canonical(v):
        return json.dumps(v,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(",",":"))
    return canonical(fresh)==canonical(saved)
