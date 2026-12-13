"""Fingerprint the exact 0.4.0 local frozen build; does not assert acceptance."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.4.0"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_fingerprints(root=ROOT):
    source = {p.relative_to(root).as_posix(): sha(p) for p in sorted((root / "src").rglob("*"))
              if p.is_file() and p.suffix in {".py", ".js"}}
    return {"application_source_files": source, "entry_sha256": sha(root / "run.py"),
            "build_inputs": {relative: sha(root / relative) for relative in
                             ("BoardShell.spec", "assets/workbench.ico", "assets/BoardShell.manifest")}}


def main():
    runtime = ROOT / "dist-v040" / "BoardShellCheck"
    binaries = {name: sha(runtime / name) for name in ("板壳校核.exe", "BoardShellCLI.exe")}
    observed = subprocess.check_output([str(runtime / "BoardShellCLI.exe"), "--version"], cwd=runtime,
        text=True, encoding="utf-8-sig", timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).strip()
    if observed != VERSION:
        raise ValueError("Frozen CLI version differs from expected " + VERSION)
    record = {"schema": "board-shell-build/3", "version": VERSION,
              "recorded_local": datetime.now().astimezone().isoformat(timespec="seconds"),
              "implementation_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
              **source_fingerprints(), "executables": binaries, "frozen_cli_version_observed": observed,
              "python": platform.python_version() + " x64", "pyinstaller": "6.17.0",
              "platform_tested": platform.platform(), "native_eda_tested": "4.1.126.e878aa07",
              "runtime": "Bundled independent CPython/Tcl/Tk; external EDA required and not redistributed",
              "scope": "Exact build fingerprints only; native, package, live GUI and video acceptance remain separate records. Local only."}
    target = ROOT / "evidence/v0.4.0-build-info.json"
    if target.exists():
        raise ValueError("Preserve prior build evidence before recording another build")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print(json.dumps({"version": VERSION, "executables": binaries}, ensure_ascii=False))


if __name__ == "__main__":
    main()
