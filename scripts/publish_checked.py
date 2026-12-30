"""Check the exact local main commit, then optionally fast-forward our public source branch.

No watchers, credential handling, staging, signing or implicit commits. Run from an
already reviewed working copy. A source update does not change the Windows feed.
"""
import argparse
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
URL = "https://github.com/LYQFxq/board-shell-check.git"
REF = "refs/heads/main"


def validate_destination(branch, fetch, push):
    if branch != "main" or fetch != [URL] or push != [URL]:
        raise ValueError("请先核对 main 分支和 origin 唯一的公开仓库地址。")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, timeout=180)


def local():
    validate_destination(git("branch", "--show-current").decode().strip(),
                         git("remote", "get-url", "--all", "origin").decode().splitlines(),
                         git("remote", "get-url", "--push", "--all", "origin").decode().splitlines())
    return git("rev-parse", "HEAD").decode().strip()


def remote():
    line = git("ls-remote", "--exit-code", "--heads", "origin", REF).decode().split()
    if len(line) != 2 or line[1] != REF:
        raise ValueError("不能唯一确定远端 main。")
    return line[0]


def verify(commit, full):
    env = {k: v for k, v in os.environ.items() if k.upper() not in {"PYTHONPATH", "PYTHONHOME"}}
    with tempfile.TemporaryDirectory(prefix="hesun-main-") as name:
        stage = Path(name) / "source"
        stage.mkdir()
        with tarfile.open(fileobj=io.BytesIO(git("archive", "--format=tar", commit))) as tree:
            if any(not (m.isfile() or m.isdir()) for m in tree):
                raise ValueError("请复核快照中的特殊文件。")
            tree.extractall(stage, filter="data")
        if len(list(p for p in stage.rglob("*") if p.is_file())) != len(
                git("ls-tree", "-rz", "--name-only", commit).rstrip(b"\0").split(b"\0")):
            raise ValueError("归档与提交文件数量不符。")
        env["PYTHONPATH"] = str(stage / "src")
        checks = [["scripts/audit_candidate.py", "--root", ".", "--output", "../audit.json"],
                  ["scripts/check_submission.py"],
                  ["-m", "unittest", "discover", "-s", "tests"]]
        if not full:
            checks[-1].extend(["-p", "test_submission.py"])
            checks.append(["-m", "unittest", "discover", "-s", "tests", "-p", "test_trial_examples.py"])
            for pattern in ("test_desktop_dispatch.py", "test_insertion.py",
                            "test_temperature_compare.py", "test_field_check.py"):
                checks.append(["-m", "unittest", "discover", "-s", "tests", "-p", pattern])
        for check in checks:
            subprocess.run([sys.executable, "-B", "-X", "utf8", *check],
                           check=True, cwd=stage, env=env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--push", action="store_true", help="验证后仅推送核对过的 main 提交")
    parser.add_argument("--full", action="store_true", help="运行全部 Python 测试")
    args = parser.parse_args()
    commit = local()
    print(f"核对本地提交 {commit}，不纳入工作区中的未提交文件。", flush=True)
    if args.push:
        before = remote()
        git("merge-base", "--is-ancestor", before, commit)
        git("diff", "--check", before, commit)
        print(git("-c", "core.quotePath=false", "diff", "--stat", before, commit).decode("utf8"))
    verify(commit, args.full)
    if not args.push:
        print("已验证本地提交，未推送。")
        return
    if local() != commit or remote() != before:
        raise ValueError("检查期间提交发生了变化，请核对新差异。")
    if before != commit:
        git("push", "origin", f"{commit}:{REF}")
    if remote() != commit:
        raise ValueError("远端提交号与核对结果不同，请确认。")
    print("已核实 https://github.com/LYQFxq/board-shell-check/commit/" + commit)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as error:
        print(f"发布核对未完成。{error}", file=sys.stderr)
        raise SystemExit(1)
