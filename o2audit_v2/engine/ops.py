"""[Owner: Role A] 与规则 ID 完全解耦的共享原子算子库（NFKC/型号归一、格式、公历日期、Decimal 换算、集合映射）。"""

from __future__ import annotations


def normalize_model_key(value: str) -> str:
    """总则型号归一化（保留 0/O 与 1/I 区分）。"""
    raise NotImplementedError("TODO(Role A): 实现原子算子库")
