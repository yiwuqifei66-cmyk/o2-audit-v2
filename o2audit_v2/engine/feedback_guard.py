"""Teacher feedback guard: reject advice that has no support in the frozen rule text.

Implements the `review_feedback_item` interface declared in
`docs/ARCHITECTURE.md` (Role A owns it).  Every decision carries a reason and
the citations that could be located verbatim in the frozen rule text, so the
iteration report is auditable (B-ITER-02 / B-ITER-03).
"""

from __future__ import annotations

import re
from typing import Any

# 尺寸/比例类阈值：建议里出现、原文里没有，就说明在凭空造规则。
_DIMENSION_PATTERN = re.compile(r"(\d+(?:\.\d+)?)\s*(mm|cm|mL|ml|g|kg|%)")
# “把不可读改成 reject”这类建议违反总则与口径补充。
_UNREADABLE_REWRITE = re.compile(r"(不可读|看不清|无法辨认).{0,16}(判|改|定).{0,8}(reject|拒绝|违规|不符合)")


def _flat(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def review_feedback_item(
    feedback_item: dict[str, Any],
    frozen_rule: dict[str, Any],
    baseline_result: dict[str, Any] | None,
) -> dict[str, Any]:
    """Return an iteration decision: accept / reject / defer, with reason."""
    proposal = str(feedback_item.get("teacher_proposal") or "").strip()
    source = str(feedback_item.get("teacher_source") or "").strip()
    rule_text = str((frozen_rule or {}).get("rule_text") or "")
    sha = str((frozen_rule or {}).get("rule_text_sha256") or "")

    record: dict[str, Any] = {
        "packet_id": feedback_item.get("packet_id"),
        "decision": "defer",
        "reason": "",
        "rule_citations": [],
    }

    if not proposal:
        record["decision"] = "reject"
        record["reason"] = "建议为空，无法核对。"
        return record

    if not rule_text:
        record["reason"] = "缺少规则原文，暂缓判断。"
        return record

    flat_rule = _flat(rule_text)
    for number, unit in _DIMENSION_PATTERN.findall(proposal):
        literal = f"{number}{unit}"
        if literal not in flat_rule:
            record["decision"] = "reject"
            record["reason"] = f"建议引入原文未定义的 {literal}，不得用常识补规则。"
            return record

    if _UNREADABLE_REWRITE.search(proposal):
        record["decision"] = "reject"
        record["reason"] = "原文要求不可读按证据不足处理，不得改为确定违规。"
        return record

    citations = [c for c in (feedback_item.get("teacher_citations") or []) if c and c in rule_text]
    record["rule_citations"] = citations

    if source and not citations:
        record["decision"] = "reject"
        record["reason"] = "建议未给出可在规则原文中定位的引用。"
        return record

    if baseline_result and baseline_result.get("execution_status") == "error":
        record["reason"] = "baseline 执行失败，建议需先恢复执行后再评估。"
        return record

    record["decision"] = "accept"
    record["reason"] = f"建议与规则原文一致（原文 SHA {sha[:8] or 'unknown'}）。"
    return record
