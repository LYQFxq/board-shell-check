"""Deliver complete report pairs and keep interactive export history local."""
from datetime import datetime
from pathlib import Path
import os
import shutil
import tempfile
import uuid


REPORT_NAMES = {"html": "检查报告.html", "json": "检查结果.json"}


def publish_report_pair(target_dir, render):
    """Render in isolation, then publish; roll back ordinary replacement errors.

    A new destination is published with a directory rename. Existing destinations
    retain fixed filenames for CLI compatibility; their two-file replacement is
    recoverable on normal exceptions, not a crash-atomic filesystem transaction.
    """
    target = Path(target_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    pending = Path(tempfile.mkdtemp(prefix=".board-shell-report-", dir=target.parent))
    cleanup = True
    try:
        rendered = pending / "complete"
        rendered.mkdir()
        render(rendered)
        for filename in REPORT_NAMES.values():
            if not (rendered / filename).is_file():
                raise OSError(f"报告未完整生成：{filename}")
        if not target.exists():
            os.rename(rendered, target)
        else:
            if not target.is_dir():
                raise NotADirectoryError(str(target))
            backup = pending / "previous"
            backup.mkdir()
            for filename in REPORT_NAMES.values():
                original = target / filename
                if original.exists():
                    shutil.copy2(original, backup / filename)
            replaced = []
            try:
                for filename in REPORT_NAMES.values():
                    os.replace(rendered / filename, target / filename)
                    replaced.append(filename)
            except OSError as exc:
                recovery_errors = []
                for filename in reversed(replaced):
                    try:
                        previous = backup / filename
                        if previous.exists():
                            os.replace(previous, target / filename)
                        else:
                            (target / filename).unlink()
                    except OSError as recovery_exc:
                        recovery_errors.append(str(recovery_exc))
                if recovery_errors:
                    cleanup = False
                    raise OSError(f"报告写入中断且恢复失败；旧文件备份保留在 {backup}。" + "；".join(recovery_errors)) from exc
                raise
        return {key: str(target / name) for key, name in REPORT_NAMES.items()}
    finally:
        if cleanup:
            shutil.rmtree(pending)


def export_report_batch(parent_dir, export):
    """Give one GUI export its own directory without overwriting earlier pairs."""
    parent = Path(parent_dir)
    parent.mkdir(parents=True, exist_ok=True)
    while True:
        suffix = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:8]
        target = parent / ("板壳校核报告_" + suffix)
        if not target.exists():
            return export(target)
