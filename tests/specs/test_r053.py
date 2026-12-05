"""[Owner: Role A] R053 证明附图文字锚点匹配：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def doc(fields, **kwargs):
    return mf.panel("doc-1", fields, kind="document", **kwargs)


def judge(task, pages):
    return helpers.run("R053", task, pages)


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


class R053Test(unittest.TestCase):
    def test_pass(self):
        panels = [doc([mf.field("型号", "EDU-753"), mf.field("材料编号", "QLAB-753826")])]
        task, pages = mf.build_unit(document_panels=panels)
        check(self, judge(task, pages), "pass", "all_checks_passed")

    def test_reject_model_mismatch(self):
        panels = [doc([mf.field("型号", "EDU-999"), mf.field("材料编号", "QLAB-753826")])]
        task, pages = mf.build_unit(document_panels=panels)
        check(self, judge(task, pages), "reject", "ANCHOR_MISMATCH")

    def test_ambiguous_unreadable(self):
        panels = [doc([mf.field("型号", "EDU-753"), mf.field("材料编号", None, "unreadable")])]
        task, pages = mf.build_unit(document_panels=panels)
        check(self, judge(task, pages), "ambiguous", "ANCHOR_UNREADABLE")

    def test_ambiguous_field_missing(self):
        panels = [doc([mf.field("材料编号", "QLAB-753826")])]
        task, pages = mf.build_unit(document_panels=panels)
        check(self, judge(task, pages), "ambiguous", "ANCHOR_FIELD_MISSING")


if __name__ == "__main__":
    unittest.main()
