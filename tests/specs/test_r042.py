"""[Owner: Role A] R042 日期加天数有效期：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages):
    return helpers.run("R042", task, pages)


class R042Test(unittest.TestCase):
    def test_pass(self):
        task, pages = mf.build_unit(declared={"production_date":"2026-06-01"},review_date="2026-06-15")
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_pass_last_day(self):
        task, pages = mf.build_unit(declared={"production_date":"2026-06-01"},review_date="2026-07-01")
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_too_late(self):
        task, pages = mf.build_unit(declared={"production_date":"2026-05-01"},review_date="2026-06-15")
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "REVIEW_TOO_LATE")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_before_production(self):
        task, pages = mf.build_unit(declared={"production_date":"2026-07-01"},review_date="2026-06-15")
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "REVIEW_BEFORE_PRODUCTION")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_ambiguous_missing(self):
        task, pages = mf.build_unit(declared={"production_date":None},review_date="2026-06-15")
        result = judge(task, pages)
        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "PRODUCTION_DATE_MISSING")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


if __name__ == "__main__":
    unittest.main()
