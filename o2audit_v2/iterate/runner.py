"""[Owner: Role C] 校验基线目录树哈希、隔离构建 candidate 并生成 iteration_report.json。"""

from __future__ import annotations

from pathlib import Path


def run_iterate(base_dir: Path, feedback_path: Path, repair_input_path: Path, out_dir: Path) -> dict:
    raise NotImplementedError("TODO(Role C): 实现安全迭代流程并调用 engine.feedback_guard")
