"""[Owner: Role A] R010 主型号与兼容型号分离：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages, version="3.0"):
    return helpers.run("R010", task, pages, version)


class R010Test(unittest.TestCase):
    def test_pass(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("主型号","EDU-753"),mf.field("兼容型号","EDU-268")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_primary_mismatch(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("主型号","EDU-268"),mf.field("兼容型号","EDU-753")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "MODEL_MISMATCH")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_only_compatible(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("兼容型号","EDU-268、EDU-753")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "MODEL_ONLY_COMPATIBLE")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_ambiguous_unreadable(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("主型号",None,"unreadable"),mf.field("兼容型号","EDU-268")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "MODEL_UNREADABLE")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


if __name__ == "__main__":
    unittest.main()
