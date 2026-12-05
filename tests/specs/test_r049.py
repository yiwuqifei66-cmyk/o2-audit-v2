"""[Owner: Role A] R049 材料编号跨源一致：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def doc(fields, **kwargs):
    return mf.panel("doc-1", fields, kind="document", **kwargs)


def judge(task, pages):
    return helpers.run("R049", task, pages)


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


class R049Test(unittest.TestCase):
    def test_pass(self):
        task, pages = mf.build_unit(declared={"declared_material_number": "QLAB-753826"})
        check(self, judge(task, pages), "pass", "all_checks_passed")

    def test_reject_mismatch(self):
        task, pages = mf.build_unit(declared={"declared_material_number": "QLAB-111111"})
        check(self, judge(task, pages), "reject", "TRIPLE_NUMBER_MISMATCH")

    def test_reject_doc_missing_number(self):
        panels = [doc([mf.field("覆盖型号", "EDU-753")])]
        task, pages = mf.build_unit(document_panels=panels,
                                    declared={"declared_material_number": "QLAB-753826"})
        check(self, judge(task, pages), "reject", "DOC_NUMBER_MISSING")

    def test_ambiguous_declared_missing(self):
        task, pages = mf.build_unit()
        check(self, judge(task, pages), "ambiguous", "DECLARED_NUMBER_MISSING")


if __name__ == "__main__":
    unittest.main()
