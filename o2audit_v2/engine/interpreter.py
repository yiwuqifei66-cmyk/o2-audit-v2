"""[Owner: Role A] 通用五步优先级判定状态机：适用性 -> 作废隔离 -> 特别冲突/缺口 -> 已证实不满足 -> 未知/通过。"""

from __future__ import annotations


def check_applicability_gate(metadata: dict, frozen_rule: dict) -> dict | None:
    """前置适用性判断；已知不适用时直接短路返回，无需读取图片。"""
    raise NotImplementedError("TODO(Role A): 实现适用性短路与未知判断")


def evaluate_unit(task: dict, page_facts_list: list[dict], frozen_rule: dict) -> dict:
    """消费客观 PageFacts 与规则产物，输出三态 label、applicability 与引用证据列表。"""
    raise NotImplementedError("TODO(Role A): 实现五步三值收敛解释器")
