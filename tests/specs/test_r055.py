"""[Owner: Role A] R055 充电品类条件触发：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages):
    return helpers.run("R055", task, pages)


def check(test, result, label, code, applicability="applicable"):
    test.assertEqual(result["label"], label)
    test.assertEqual(result["applicability"], applicability)
    if code is not None:
        test.assertEqual(result["reason_code"], code)
    if applicability == "applicable" and label != "ambiguous":
        test.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


def add_text(pages, text, page_index=0):
    pages[page_index]["lines"] = [
        {"line_id": "l1", "text": text, "bbox": [0.2, 0.2, 0.6, 0.25], "status": "value"}
    ]


class R055Test(unittest.TestCase):
    def test_pass(self):
        task, pages = mf.build_unit()
        add_text(pages, "充电前阅读说明")
        check(self, judge(task, pages), "pass", "all_checks_passed")

    def test_reject_missing_text(self):
        task, pages = mf.build_unit()
        check(self, judge(task, pages), "reject", "TEXT_MISSING")

    def test_not_applicable_other_power(self):
        task, pages = mf.build_unit(declared={"power_mode": "插电式"})
        result = judge(task, pages)
        check(self, result, "pass", "rule_not_applicable", "not_applicable")

    def test_ambiguous_missing_power(self):
        task, pages = mf.build_unit(declared={"power_mode": None})
        result = judge(task, pages)
        check(self, result, "ambiguous", "unknown_applicability", "unknown")


if __name__ == "__main__":
    unittest.main()
