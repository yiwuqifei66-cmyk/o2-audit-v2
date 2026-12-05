"""[Owner: Role A] R037 容量单位换算一致：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages):
    return helpers.run("R037", task, pages)


class R037Test(unittest.TestCase):
    def test_pass_litre(self):
        task, pages = mf.build_unit(declared={"declared_capacity_ml":1000},package_panels=[mf.panel("p1",[mf.field("容量","1 L")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_mismatch(self):
        task, pages = mf.build_unit(declared={"declared_capacity_ml":1000},package_panels=[mf.panel("p1",[mf.field("容量","1.5 L")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "CAPACITY_MISMATCH")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_other_unit(self):
        task, pages = mf.build_unit(declared={"declared_capacity_ml":1000},package_panels=[mf.panel("p1",[mf.field("容量","500 cl")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "CAPACITY_FORMAT_INVALID")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_ambiguous_unreadable(self):
        task, pages = mf.build_unit(declared={"declared_capacity_ml":1000},package_panels=[mf.panel("p1",[mf.field("容量",None,"unreadable")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "FIELD_UNREADABLE")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


if __name__ == "__main__":
    unittest.main()
