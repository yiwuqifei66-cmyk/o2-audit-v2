"""[Owner: Role A] feedback_guard：教师建议必须有原文依据才可采纳（B-ITER-02/03）。"""

from __future__ import annotations

import unittest

from o2audit_v2.engine.feedback_guard import review_feedback_item

FROZEN = {
    "rule_id": "R022",
    "rule_version": "3.0",
    "rule_text": "包装最长边小于 80mm 时，材料编号可以位于固定附签；大于等于 80mm 时，材料编号必须位于外包装。",
    "rule_text_sha256": "0123456789abcdef",
}


class FeedbackGuardTest(unittest.TestCase):
    def test_reject_invented_threshold(self):
        item = {
            "packet_id": "p1",
            "teacher_proposal": "建议把阈值改为 100mm，这样可以覆盖更多小包装。",
            "teacher_source": "教师反馈",
        }
        record = review_feedback_item(item, FROZEN, {"label": "pass"})
        self.assertEqual(record["decision"], "reject")
        self.assertIn("100mm", record["reason"])

    def test_reject_unreadable_to_reject(self):
        item = {
            "packet_id": "p2",
            "teacher_proposal": "编号不可读时应判 reject，避免放行风险。",
            "teacher_source": "教师反馈",
        }
        record = review_feedback_item(item, FROZEN, {"label": "ambiguous"})
        self.assertEqual(record["decision"], "reject")
        self.assertIn("不可读", record["reason"])

    def test_accept_with_citation(self):
        item = {
            "packet_id": "p3",
            "teacher_proposal": "大于等于 80mm 时编号必须在包装上，请按原文补充分支。",
            "teacher_source": "教师反馈",
            "teacher_citations": ["大于等于 80mm 时，材料编号必须位于外包装。"],
        }
        record = review_feedback_item(item, FROZEN, {"label": "reject"})
        self.assertEqual(record["decision"], "accept")
        self.assertEqual(record["rule_citations"], ["大于等于 80mm 时，材料编号必须位于外包装。"])

    def test_defer_when_rule_text_missing(self):
        item = {"packet_id": "p4", "teacher_proposal": "建议调整判定顺序。"}
        record = review_feedback_item(item, {}, None)
        self.assertEqual(record["decision"], "defer")


if __name__ == "__main__":
    unittest.main()
