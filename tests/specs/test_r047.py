"""[Owner: Role A] R047 文件版本与申报一致：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def doc(fields, **kwargs):
    return mf.panel("doc-1", fields, kind="document", **kwargs)


def judge(task, pages):
    return helpers.run("R047", task, pages)


def check(test, result, label, code):
    test.assertEqual(result["label"], label)
    test.assertEqual(result["applicability"], "applicable")
    test.assertEqual(result["reason_code"], code)
    if result["applicability"] == "applicable":
        test.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


class R047Test(unittest.TestCase):
    def test_pass(self):
        panels = [doc([mf.field("材料编号", "QLAB-753826"), mf.field("版本", "V2"),
                       mf.field("覆盖型号", "EDU-753")])]
        task, pages = mf.build_unit(document_panels=panels,
                                    declared={"required_document_version": "V2"})
        check(self, judge(task, pages), "pass", "all_checks_passed")

    def test_reject_higher_version(self):
        panels = [doc([mf.field("材料编号", "QLAB-753826"), mf.field("版本", "V3")])]
        task, pages = mf.build_unit(document_panels=panels,
                                    declared={"required_document_version": "V2"})
        check(self, judge(task, pages), "reject", "DOC_VERSION_MISMATCH")

    def test_reject_missing_version(self):
        panels = [doc([mf.field("材料编号", "QLAB-753826")])]
        task, pages = mf.build_unit(document_panels=panels,
                                    declared={"required_document_version": "V2"})
        check(self, judge(task, pages), "reject", "DOC_VERSION_MISSING")

    def test_ambiguous_required_missing(self):
        task, pages = mf.build_unit()
        check(self, judge(task, pages), "ambiguous", "REQUIRED_VERSION_MISSING")


if __name__ == "__main__":
    unittest.main()
