"""[Owner: Role C] 子进程超时/崩溃隔离、输入快照防篡改校验，以及 conclusion / evidence / compare 插件入口。"""

from __future__ import annotations

from pathlib import Path


def evaluate_cli(plugin_id: str, inputs: Path, outputs: Path, references: Path, out: Path) -> dict:
    raise NotImplementedError("TODO(Role C): 实现独立子进程评估插件调度")
