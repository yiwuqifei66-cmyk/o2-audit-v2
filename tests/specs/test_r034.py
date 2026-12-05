"""[Owner: Role A] R034 例外场景说明：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages, version="3.0"):
    return helpers.run("R034", task, pages, version)


class R034Test(unittest.TestCase):
    def test_pass(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("说明","使用时不可拆卸"),mf.field("说明","收纳时可拆卸")])], declared={"scenario":{"can_disassemble_in_storage":True}})
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_missing(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("说明","使用时不可拆卸")])], declared={"scenario":{"can_disassemble_in_storage":True}})
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "DETACH_PAIR_MISSING")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_ambiguous_unknown_applicability(self):
        task, pages = mf.build_unit(declared={"scenario":{}})
        result = judge(task, pages)
        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["applicability"], "unknown")
        self.assertEqual(result["reason_code"], "unknown_applicability")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


if __name__ == "__main__":
    unittest.main()
