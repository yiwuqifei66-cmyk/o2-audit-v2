"""F01/F04/F05 规则共用的用例驱动器。"""
from __future__ import annotations

import unittest

from tests.specs import helpers
from tests.specs.visual_cases import CASES


class VisualCase(unittest.TestCase):
    RULE = ""

    def test_cases(self):
        if not self.RULE:
            self.skipTest("基类，不直接执行")
        cases = CASES.get(self.RULE)
        self.assertTrue(cases, f"{self.RULE} 没有用例")
        labels = {case[3] for case in cases}
        self.assertIn("pass", labels)
        self.assertIn("reject", labels)
        for name, task, pages, label, applicability in cases:
            with self.subTest(case=name):
                result = helpers.run(self.RULE, task, pages)
                self.assertEqual(result["label"], label, f"{name}: reason={result['reason']}")
                self.assertEqual(result["applicability"], applicability, name)
                self.assertTrue(str(result["reason"]).strip(), f"{name}: reason 不能为空")
                if label in {"pass", "reject"}:
                    self.assertTrue(result["evidence"], f"{name}: 结论必须引用材料")
