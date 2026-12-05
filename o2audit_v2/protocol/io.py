"""[Owner: Role C] 安全相对路径解析、防重复键严格 JSON 读取、临时文件原子写入与 Schema 校验。"""

from __future__ import annotations

import json
import os
import tempfile
from functools import cache
from pathlib import Path, PurePosixPath
from typing import Iterable

from jsonschema import Draft202012Validator

from ..official.contracts import safe_relative, strict_loads

SCHEMAS_DIR = Path(__file__).resolve().parent.parent / "official" / "schemas"


@cache
def validator(name: str) -> Draft202012Validator:
    """加载并缓存官方 1.3.1 JSON Schema 校验器。"""
    path = SCHEMAS_DIR / f"{name}.schema.json"
    return Draft202012Validator(read_json(path))


def read_json(path: Path) -> dict:
    """严格读取 JSON 对象（拒绝重复 key、NaN/Infinity 与非法 JSON）。"""
    value = strict_loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"期望 JSON 对象：{path}")
    return value


def json_string(value: object, *, pretty: bool = False) -> str:
    """序列化为合法严格 JSON 字符串（禁止 NaN/Infinity）。"""
    return json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2 if pretty else None)


def atomic_write_text(path: Path, lines: Iterable[str]) -> None:
    """通过同目录临时文件 + os.replace 原子发布文本文件，防止写半截损坏旧文件。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.writelines(lines)
        os.replace(tmp_name, target)
    finally:
        Path(tmp_name).unlink(missing_ok=True)


def atomic_write_json(path: Path, value: object) -> None:
    """原子写出格式化 JSON 文件。"""
    atomic_write_text(path, [json_string(value, pretty=True) + "\n"])


def atomic_write_jsonl(path: Path, rows: Iterable[dict]) -> None:
    """UTF-8 无 NaN 原子写出 JSONL 文件。"""
    atomic_write_text(path, (json_string(row) + "\n" for row in rows))


def resolve_safe_material(data_root: Path, relative_path: str) -> Path:
    """校验并解析任务材料安全相对路径，拦截越界、反斜杠、符号链接与 Windows Junction。"""
    if not safe_relative(relative_path):
        raise ValueError(f"材料路径不是安全的相对路径：{relative_path}")
    root = Path(data_root).resolve(strict=True)
    current = root
    for part in PurePosixPath(relative_path).parts:
        current = current / part
        if current.is_symlink() or (hasattr(current, "is_junction") and current.is_junction()):
            raise ValueError(f"材料路径包含符号链接或目录联接：{relative_path}")
    resolved = current.resolve(strict=True)
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise ValueError(f"材料路径无法定位到数据根目录内的常规文件：{relative_path}")
    return resolved
