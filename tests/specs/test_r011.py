"""[Owner: Role A] R011 新旧型号映射核验：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages, version="3.0"):
    return helpers.run("R011", task, pages, version)


class R011Test(unittest.TestCase):
    def test_pass(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("型号","OLD-753")])], document_panels=[mf.document_panel(covers="OLD-753→EDU-753")], declared={"old_model":"OLD-753"})
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_pass_not_using_old_model(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("型号","EDU-753")])], declared={"old_model":"OLD-753"})
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_no_relation(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("型号","OLD-753")])], document_panels=[mf.document_panel(covers="OLD-753、EDU-753")], declared={"old_model":"OLD-753"})
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "REPLACEMENT_NO_RELATION")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_incomplete(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("型号","OLD-753")])], document_panels=[mf.document_panel(covers="EDU-753")], declared={"old_model":"OLD-753"})
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "REPLACEMENT_INCOMPLETE")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


if __name__ == "__main__":
    unittest.main()
