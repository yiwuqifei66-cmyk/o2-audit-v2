"""[Owner: Role A] R059 同级冲突条款处理：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages):
    return helpers.run("R059", task, pages)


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


class R059Test(unittest.TestCase):
    def test_pass_circle(self):
        task, pages = mf.build_unit(declared={"scenario": {"is_practice_box": True}, "declared_color_version": "红版"})
        pages[0]["marks"] = [{"shape": "circle", "bbox": [0.2, 0.2, 0.3, 0.3],
                              "count": 1, "outline_only": True, "inner_text": False, "color": None}]
        check(self, judge(task, pages), "pass", "all_checks_passed")

    def test_reject_no_circle(self):
        task, pages = mf.build_unit(declared={"scenario": {"is_practice_box": True}, "declared_color_version": "红版"})
        pages[0]["marks"] = [{"shape": "star", "bbox": [0.2, 0.2, 0.3, 0.3],
                              "count": 3, "outline_only": False, "inner_text": False, "color": None}]
        check(self, judge(task, pages), "reject", "CIRCLE_MISSING")

    def test_ambiguous_blue_conflict(self):
        task, pages = mf.build_unit(declared={"scenario": {"is_practice_box": True},
                                              "declared_color_version": "蓝版"})
        check(self, judge(task, pages), "ambiguous", "PRACTICE_CIRCLE_CONFLICT")

    def test_not_applicable_not_practice(self):
        task, pages = mf.build_unit(declared={"scenario": {"is_practice_box": False}})
        result = judge(task, pages)
        check(self, result, "pass", "rule_not_applicable", "not_applicable")


if __name__ == "__main__":
    unittest.main()
