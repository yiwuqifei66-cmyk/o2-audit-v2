"""[Owner: Role C] 安全相对路径解析、防重复键严格 JSON 读取、临时文件原子写入。"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable


def resolve_safe_material(data_root: Path, relative_path: str) -> Path:
    """校验并解析任务材料安全相对路径，拦截越界与符号链接。"""
    raise NotImplementedError("TODO(Role C): 实现材料路径安全校验")


def atomic_write_jsonl(path: Path, rows: Iterable[dict]) -> None:
    """UTF-8 无 NaN 原子写出 JSONL 文件。"""
    raise NotImplementedError("TODO(Role C): 实现 JSONL 原子写入")
