"""[Owner: Role A] R050 套装组件逐项对应：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def doc(fields, **kwargs):
    return mf.panel("doc-1", fields, kind="document", **kwargs)


def judge(task, pages):
    return helpers.run("R050", task, pages)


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


class R050Test(unittest.TestCase):
    DECLARED = {"declared_components": [
        {"component_id": "a", "model": "EDU-753"},
        {"component_id": "b", "model": "EDU-268"},
    ]}

    def test_pass(self):
        task, pages = mf.build_unit(declared=self.DECLARED)
        put_grid(pages, [("a", "EDU-753", "present"), ("b", "EDU-268", "present")],
                 ["a", "b"], ["EDU-753", "EDU-268"])
        check(self, judge(task, pages), "pass", "all_checks_passed")

    def test_reject_pairing_swapped(self):
        task, pages = mf.build_unit(declared=self.DECLARED)
        put_grid(pages, [("a", "EDU-268", "present"), ("b", "EDU-753", "present")],
                 ["a", "b"], ["EDU-753", "EDU-268"])
        check(self, judge(task, pages), "reject", "COMPONENT_PAIR_MISMATCH")

    def test_reject_set_mismatch(self):
        task, pages = mf.build_unit(declared=self.DECLARED)
        put_grid(pages, [("a", "EDU-753", "present")], ["a"], ["EDU-753"])
        check(self, judge(task, pages), "reject", "COMPONENT_SET_MISMATCH")

    def test_ambiguous_cell_unreadable(self):
        task, pages = mf.build_unit(declared=self.DECLARED)
        put_grid(pages, [("a", "EDU-753", "present"), ("b", "EDU-268", "unreadable")],
                 ["a", "b"], ["EDU-753", "EDU-268"])
        check(self, judge(task, pages), "ambiguous", "COMPONENT_CELL_UNREADABLE")

    def test_ambiguous_declared_missing(self):
        task, pages = mf.build_unit()
        put_grid(pages, [("a", "EDU-753", "present")], ["a"], ["EDU-753"])
        check(self, judge(task, pages), "ambiguous", "COMPONENTS_UNDECLARED")


if __name__ == "__main__":
    unittest.main()
