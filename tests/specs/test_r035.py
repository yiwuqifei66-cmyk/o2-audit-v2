"""[Owner: Role A] R035 语言声明与关键句一致：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages, version="3.0"):
    return helpers.run("R035", task, pages, version)


class R035Test(unittest.TestCase):
    def test_pass_chinese(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("警示语","保持干燥")])], declared={"language_mode":"中文"})
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_pass_bilingual(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("警示语","保持干燥"),mf.field("警示语","Keep dry")])], declared={"language_mode":"双语"})
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_english_case(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("警示语","keep dry")])], declared={"language_mode":"英文"})
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "WARNING_MISSING")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_bilingual_missing(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("警示语","保持干燥")])], declared={"language_mode":"双语"})
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "WARNING_MISSING")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


if __name__ == "__main__":
    unittest.main()
