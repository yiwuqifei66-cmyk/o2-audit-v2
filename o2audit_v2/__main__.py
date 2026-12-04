"""[Owner: Role C] 官方五类 CLI 命令 (build/infer/annotate/iterate/evaluate) 与本地工作台 serve 统一入口。"""

from __future__ import annotations

import argparse
from pathlib import Path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m o2audit_v2", description="SHEIN O2 商品审核系统 (v2)")
    subparsers = parser.add_subparsers(dest="command", required=True)

    cmd_map = {
        "build": ("rules", "config", "out"),
        "infer": ("input", "artifacts", "out"),
        "annotate": ("input", "targets", "artifacts", "out"),
        "iterate": ("base", "feedback", "input", "out"),
        "evaluate": ("plugin", "inputs", "outputs", "references", "out"),
    }
    for name, flags in cmd_map.items():
        sub = subparsers.add_parser(name)
        for flag in flags:
            sub.add_argument(f"--{flag}", type=str if flag == "plugin" else Path, required=True)

    serve = subparsers.add_parser("serve", help="启动本地可视化工作台")
    serve.add_argument("--port", type=int, default=8876)
    serve.add_argument("--runtime", type=Path, default=Path("runtime"))
    return parser


def main() -> int:
    _args = build_parser().parse_args()
    raise NotImplementedError("TODO(Role C): 连接各子模块 CLI 分支入口")


if __name__ == "__main__":
    raise SystemExit(main())
