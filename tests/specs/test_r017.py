"""[Owner: Role A] R017 日期区间有序：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages):
    return helpers.run("R017", task, pages)


class R017Test(unittest.TestCase):
    def test_pass(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("启用日","2026-01-01"),mf.field("截止日","2026-12-31")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_order(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("启用日","2026-12-31"),mf.field("截止日","2026-01-01")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "DATE_ORDER_BAD")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_one_end(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("启用日","2026-01-01")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "DATE_PAIR_INCOMPLETE")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_invalid_date(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("启用日","2026-02-30"),mf.field("截止日","2026-12-31")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "DATE_INVALID")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_ambiguous_unreadable(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("启用日","2026-01-01"),mf.field("截止日",None,"unreadable")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "DATE_UNREADABLE")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


if __name__ == "__main__":
    unittest.main()
