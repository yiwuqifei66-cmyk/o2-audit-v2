"""[Owner: Role A] R018 双语字段成对：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages):
    return helpers.run("R018", task, pages)


class R018Test(unittest.TestCase):
    def test_pass(self):
        task, pages = mf.build_unit(declared={"language_mode":"双语"},package_panels=[mf.panel("p1",[mf.field("产品名称","练习台灯"),mf.field("Product Name","Practice Lamp")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_missing_english(self):
        task, pages = mf.build_unit(declared={"language_mode":"双语"},package_panels=[mf.panel("p1",[mf.field("产品名称","练习台灯")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "BILINGUAL_FIELD_MISSING")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_ambiguous_unreadable(self):
        task, pages = mf.build_unit(declared={"language_mode":"双语"},package_panels=[mf.panel("p1",[mf.field("产品名称","练习台灯"),mf.field("Product Name",None,"unreadable")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "BILINGUAL_FIELD_UNREADABLE")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_not_applicable_cn(self):
        task, pages = mf.build_unit(declared={"language_mode":"中文"},package_panels=[mf.panel("p1",[mf.field("产品名称","练习台灯")])])
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "not_applicable")
        self.assertEqual(result["reason_code"], "rule_not_applicable")
        if "not_applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


if __name__ == "__main__":
    unittest.main()
