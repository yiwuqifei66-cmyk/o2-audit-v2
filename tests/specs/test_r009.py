"""[Owner: Role A] R009 序列号唯一性：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages, version="3.0"):
    return helpers.run("R009", task, pages, version)


class R009Test(unittest.TestCase):
    def test_pass(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("序列号","SN-001"),mf.field("序列号","SN-002"),mf.field("序列号","SN-003")])], declared={"declared_quantity":3})
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_missing(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("序列号","SN-001"),mf.field("序列号","SN-002")])], declared={"declared_quantity":3})
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "SERIAL_MISSING")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_duplicate(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("序列号","SN-001"),mf.field("序列号","SN-001")])], declared={"declared_quantity":2})
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "SERIAL_DUPLICATE")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_ambiguous_unreadable(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("序列号","SN-001"),mf.field("序列号",None,"unreadable")])], declared={"declared_quantity":2})
        result = judge(task, pages)
        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "SERIAL_UNREADABLE")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


if __name__ == "__main__":
    unittest.main()
