"""[Owner: Role B] 解析标注指令 target，定位文本行或矩阵格 bbox，并结合整单结论生成标注记录。"""

from __future__ import annotations


def locate_target(page_facts: dict, target_instruction: str, rule_params: dict) -> tuple[str | None, str, list[float]]:
    """返回 (value, status, bbox)，其中 status 为 value / unreadable / invalid_value。"""
    raise NotImplementedError("TODO(Role B): 实现通用标注指令定位（可联动 LLM Gateway 解析复杂句式）")
