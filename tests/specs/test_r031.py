"""[Owner: Role A] R031 固定警示完整出现：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages, version="3.0"):
    return helpers.run("R031", task, pages, version)


class R031Test(unittest.TestCase):
    def test_pass(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("警示语","仅供练习使用")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_pass_with_linebreak(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("警示语","仅供练习\n使用")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_partial(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("警示语","仅供练习用")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "TEXT_INCOMPLETE")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_ambiguous_unreadable(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("警示语",None,"unreadable")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "TEXT_UNREADABLE")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


if __name__ == "__main__":
    unittest.main()
