"""合榫 · read-only local MCP process. No GUI or HTTP listener."""
import argparse
from pathlib import Path
import sys

FROZEN = getattr(sys, "frozen", False)
if not FROZEN:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from board_shell.mcp_server import serve
from board_shell.mcp_tools import Files


def main():
    parser = argparse.ArgumentParser(description="合榫本机 MCP 工具，使用标准输入输出。")
    parser.add_argument("--records", type=Path, help="仅读此目录下的合榫预检记录")
    args = parser.parse_args()
    home = Path(sys.executable).parent if FROZEN else Path(__file__).resolve().parents[1]
    samples = (Path(sys._MEIPASS) if FROZEN else home) / "samples" / "hesun-mcp"
    serve(Files(samples, args.records or home / "我的预检"), sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    main()
