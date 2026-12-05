"""[Owner: Role A] R039 范围包含申报值：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages):
    return helpers.run("R039", task, pages)


class R039Test(unittest.TestCase):
    def test_pass(self):
        task, pages = mf.build_unit(declared={"declared_height_cm":45},package_panels=[mf.panel("p1",[mf.field("可调高度","30-60 cm")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_pass_endpoint(self):
        task, pages = mf.build_unit(declared={"declared_height_cm":45},package_panels=[mf.panel("p1",[mf.field("可调高度","30-45 cm")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_pass_mm_unit(self):
        task, pages = mf.build_unit(declared={"declared_height_cm":45},package_panels=[mf.panel("p1",[mf.field("可调高度","300-600 mm")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_not_contain(self):
        task, pages = mf.build_unit(declared={"declared_height_cm":45},package_panels=[mf.panel("p1",[mf.field("可调高度","50-60 cm")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "RANGE_NOT_CONTAIN")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_ambiguous_unreadable(self):
        task, pages = mf.build_unit(declared={"declared_height_cm":45},package_panels=[mf.panel("p1",[mf.field("可调高度",None,"unreadable")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "FIELD_UNREADABLE")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


if __name__ == "__main__":
    unittest.main()
