"""[Owner: Role A] R056 多件装数量条件触发：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages):
    return helpers.run("R056", task, pages)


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


class R056Test(unittest.TestCase):
    def test_pass_multi_pack(self):
        task, pages = mf.build_unit(declared={"declared_quantity": 3})
        add_text(pages, "内含物：灯体 x2、说明书 x1")
        check(self, judge(task, pages), "pass", "all_checks_passed")

    def test_reject_multi_pack_without_list(self):
        task, pages = mf.build_unit(declared={"declared_quantity": 3})
        check(self, judge(task, pages), "reject", "TEXT_MISSING")

    def test_not_applicable_single(self):
        task, pages = mf.build_unit(declared={"declared_quantity": 1})
        result = judge(task, pages)
        check(self, result, "pass", "rule_not_applicable", "not_applicable")

    def test_ambiguous_quantity_missing(self):
        task, pages = mf.build_unit(declared={"declared_quantity": None})
        result = judge(task, pages)
        check(self, result, "ambiguous", "unknown_applicability", "unknown")

    def test_ambiguous_quantity_not_integer(self):
        task, pages = mf.build_unit(declared={"declared_quantity": "两件"})
        result = judge(task, pages)
        check(self, result, "ambiguous", "unknown_applicability", "unknown")


if __name__ == "__main__":
    unittest.main()
