"""[Owner: Role A] R045 覆盖型号明确列出：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def doc(fields, **kwargs):
    return mf.panel("doc-1", fields, kind="document", **kwargs)


def judge(task, pages):
    return helpers.run("R045", task, pages)


def check(test, result, label, code):
    test.assertEqual(result["label"], label)
    test.assertEqual(result["applicability"], "applicable")
    test.assertEqual(result["reason_code"], code)
    if result["applicability"] == "applicable":
        test.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


class R045Test(unittest.TestCase):
    def test_pass(self):
        task, pages = mf.build_unit(document_panels=[doc([mf.field("材料编号", "QLAB-753826"), mf.field("覆盖型号", "EDU-753"),
         mf.field("有效起始日", mf.VALID_FROM), mf.field("有效截止日", mf.VALID_TO)])])
        check(self, judge(task, pages), "pass", "all_checks_passed")

    def test_reject_wildcard(self):
        panels = [doc([mf.field("材料编号", "QLAB-753826"), mf.field("覆盖型号", "EDU-*")])]
        task, pages = mf.build_unit(document_panels=panels)
        check(self, judge(task, pages), "reject", "COVERS_NOT_EXPLICIT")

    def test_reject_series_name(self):
        panels = [doc([mf.field("材料编号", "QLAB-753826"), mf.field("覆盖型号", "EDU 系列")])]
        task, pages = mf.build_unit(document_panels=panels)
        check(self, judge(task, pages), "reject", "COVERS_NOT_EXPLICIT")

    def test_reject_not_include(self):
        panels = [doc([mf.field("材料编号", "QLAB-753826"), mf.field("覆盖型号", "EDU-999")])]
        task, pages = mf.build_unit(document_panels=panels)
        check(self, judge(task, pages), "reject", "COVERS_NOT_INCLUDE")

    def test_ambiguous_unreadable(self):
        panels = [doc([mf.field("材料编号", "QLAB-753826"), mf.field("覆盖型号", None, "unreadable")])]
        task, pages = mf.build_unit(document_panels=panels)
        check(self, judge(task, pages), "ambiguous", "COVERS_UNREADABLE")


if __name__ == "__main__":
    unittest.main()
