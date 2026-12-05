"""[Owner: Role A] R048 撤回日期边界：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def doc(fields, **kwargs):
    return mf.panel("doc-1", fields, kind="document", **kwargs)


def judge(task, pages):
    return helpers.run("R048", task, pages)


def check(test, result, label, code):
    test.assertEqual(result["label"], label)
    test.assertEqual(result["applicability"], "applicable")
    test.assertEqual(result["reason_code"], code)
    if result["applicability"] == "applicable":
        test.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


class R048Test(unittest.TestCase):
    def test_pass_before_withdrawal(self):
        task, pages = mf.build_unit(review_date="2029-07-01",
                                    declared={"withdrawal_date": "2029-07-12"})
        check(self, judge(task, pages), "pass", "all_checks_passed")

    def test_reject_on_withdrawal_day(self):
        task, pages = mf.build_unit(review_date="2029-07-12",
                                    declared={"withdrawal_date": "2029-07-12"})
        check(self, judge(task, pages), "reject", "DOC_WITHDRAWN")

    def test_reject_after_withdrawal(self):
        task, pages = mf.build_unit(review_date="2029-07-20",
                                    declared={"withdrawal_date": "2029-07-12"})
        check(self, judge(task, pages), "reject", "DOC_WITHDRAWN")

    def test_ambiguous_withdrawal_before_issue(self):
        panels = [doc([mf.field("材料编号", "QLAB-753826"), mf.field("签发日", "2029-07-10")])]
        task, pages = mf.build_unit(document_panels=panels, review_date="2029-07-01",
                                    declared={"withdrawal_date": "2029-07-05"})
        check(self, judge(task, pages), "ambiguous", "WITHDRAWAL_BEFORE_ISSUE")


if __name__ == "__main__":
    unittest.main()
