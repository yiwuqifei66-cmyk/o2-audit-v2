"""[Owner: Role A] R007 包装型号与申报匹配：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages, version="3.0"):
    return helpers.run("R007", task, pages, version)


class R007Test(unittest.TestCase):
    def test_pass(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("型号","EDU-753")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_mismatch(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("型号","EDU-999")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "MODEL_MISMATCH")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_missing(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("材料编号","QLAB-753826")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "FIELD_MISSING")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_ambiguous_unreadable(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("型号",None,"unreadable")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "MODEL_UNREADABLE")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


if __name__ == "__main__":
    unittest.main()
