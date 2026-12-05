"""[Owner: Role A] R054 共同编号不同主体冲突：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def doc(fields, **kwargs):
    return mf.panel("doc-1", fields, kind="document", **kwargs)


def judge(task, pages):
    return helpers.run("R054", task, pages)


def check(test, result, label, code):
    test.assertEqual(result["label"], label)
    test.assertEqual(result["applicability"], "applicable")
    test.assertEqual(result["reason_code"], code)
    if result["applicability"] == "applicable":
        test.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


def put_grid(pages, cells, rows, cols):
    pages[1]["grid"] = {
        "row_ids": rows,
        "col_ids": cols,
        "cells": [
            {"row_id": row, "col_id": col, "state": state, "bbox": [0.2, 0.3, 0.3, 0.4]}
            for row, col, state in cells
        ],
    }


class R054Test(unittest.TestCase):
    def test_pass_single_document(self):
        task, pages = mf.build_unit(document_panels=[doc([mf.field("材料编号", "QLAB-753826"), mf.field("覆盖型号", "EDU-753"),
         mf.field("有效起始日", mf.VALID_FROM), mf.field("有效截止日", mf.VALID_TO)])])
        check(self, judge(task, pages), "pass", "all_checks_passed")

    def test_ambiguous_conflict(self):
        panels = [
            doc([mf.field("材料编号", "QLAB-753826"), mf.field("联系方名称", "甲公司")]),
            mf.panel("doc-2", [mf.field("材料编号", "QLAB-753826"),
                               mf.field("联系方名称", "乙公司")], kind="document"),
        ]
        task, pages = mf.build_unit(document_panels=panels)
        check(self, judge(task, pages), "ambiguous", "CONTACT_CONFLICT")

    def test_pass_same_contact(self):
        panels = [
            doc([mf.field("材料编号", "QLAB-753826"), mf.field("联系方名称", "甲公司")]),
            mf.panel("doc-2", [mf.field("材料编号", "QLAB-753826"),
                               mf.field("联系方名称", "甲公司")], kind="document"),
        ]
        task, pages = mf.build_unit(document_panels=panels)
        check(self, judge(task, pages), "pass", "all_checks_passed")


if __name__ == "__main__":
    unittest.main()
