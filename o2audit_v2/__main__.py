"""[Owner: Role C] 官方五类 CLI 命令 (build/infer/annotate/iterate/evaluate) 与本地工作台 serve 统一入口。"""

from __future__ import annotations

import argparse
import sys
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
    subparsers.add_parser("plugins", help="列出已注册的只读评估插件")
    deliver = subparsers.add_parser("deliver", help="生成纯净官方交付目录")
    deliver.add_argument("--package-root", type=Path)
    deliver.add_argument("--out", type=Path, required=True)
    return parser


def _dispatch(args) -> int:
    if args.command == "plugins":
        import json
        from .plugins.runner import plugin_registry

        print(json.dumps(plugin_registry(), ensure_ascii=False, indent=2))
        return 0

    if args.command == "deliver":
        import json
        import os
        from .build.delivery import run_delivery

        package_root = args.package_root or os.environ.get("O2_PACKAGE_ROOT")
        if not package_root:
            raise ValueError("请设置 O2_PACKAGE_ROOT 或传入 --package-root")
        print(json.dumps(run_delivery(Path(package_root), args.out), ensure_ascii=False, indent=2))
        return 0

    if args.command == "build":
        from .build.builder import run_build

        report = run_build(args.rules, args.config, args.out)
        print(
            f"构建完成：{len(report['entries'])} 条规则版本（复用 {report['reused']} 条），"
            f"失败或坏行 {len(report['errors'])} 条，目录 SHA-256：{report['artifact_sha256']}"
        )
        return int(bool(report["errors"]))

    if args.command == "infer":
        from .build.pipeline import run_infer

        results = run_infer(args.input, args.artifacts, args.out)
        err_count = sum(1 for row in results if row["execution_status"] == "error")
        print(f"推理完成：{len(results)} 条单元，执行错误 {err_count} 条")
        return 0

    if args.command == "annotate":
        from .build.pipeline import run_annotate

        rows = run_annotate(args.input, args.targets, args.artifacts, args.out)
        print(f"标注完成：产出 {len(rows)} 条标注记录")
        return 0

    if args.command == "iterate":
        from .iterate.runner import run_iterate

        report = run_iterate(args.base, args.feedback, args.input, args.out)
        print(f"迭代完成：action={report['action']}，决策 {len(report['decisions'])} 条")
        return 0

    if args.command == "evaluate":
        from .plugins.runner import evaluate_cli

        evaluate_cli(args.plugin, args.inputs, args.outputs, args.references, args.out)
        return 0

    if args.command == "serve":
        import uvicorn

        from .workbench.app import create_app

        uvicorn.run(create_app(args.runtime), host="127.0.0.1", port=args.port)
        return 0

    return 2


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return _dispatch(args)
    except KeyboardInterrupt:
        print("已中断", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001 - CLI 顶层兜底：一行错误而非 traceback
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
