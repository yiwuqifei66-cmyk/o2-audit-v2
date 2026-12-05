"""[Owner: Role A] R058 生产日期决定版本：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages):
    return helpers.run("R058", task, pages)


def check(test, result, label, code, applicability="applicable"):
    test.assertEqual(result["label"], label)
    test.assertEqual(result["applicability"], applicability)
    if code is not None:
        test.assertEqual(result["reason_code"], code)
    if applicability == "applicable" and label != "ambiguous":
        test.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


def add_text(pages, text, page_index=0):
    pages[page_index]["lines"] = [
        {"line_id": "l1", "text": text, "bbox": [0.2, 0.2, 0.6, 0.25], "status": "value"}
    ]


class R058Test(unittest.TestCase):
    def test_pass_old_prefix(self):
        panels = [mf.panel("pkg-label-1", [mf.field("型号", "OLD-100"),
                                           mf.field("材料编号", "QLAB-753826")])]
        task, pages = mf.build_unit(package_panels=panels,
                                    declared={"production_date": "2025-05-01",
                                              "declared_model": "OLD-100"})
        check(self, judge(task, pages), "pass", "all_checks_passed")

    def test_pass_new_prefix_on_boundary(self):
        panels = [mf.panel("pkg-label-1", [mf.field("型号", "NEW-100"),
                                           mf.field("材料编号", "QLAB-753826")])]
        task, pages = mf.build_unit(package_panels=panels,
                                    declared={"production_date": "2026-01-01",
                                              "declared_model": "NEW-100"})
        check(self, judge(task, pages), "pass", "all_checks_passed")

    def test_reject_wrong_prefix(self):
        panels = [mf.panel("pkg-label-1", [mf.field("型号", "OLD-100"),
                                           mf.field("材料编号", "QLAB-753826")])]
        task, pages = mf.build_unit(package_panels=panels,
                                    declared={"production_date": "2026-05-01",
                                              "declared_model": "OLD-100"})
        check(self, judge(task, pages), "reject", "MODEL_PREFIX_MISMATCH")

    def test_reject_lowercase_prefix(self):
        panels = [mf.panel("pkg-label-1", [mf.field("型号", "old-100"),
                                           mf.field("材料编号", "QLAB-753826")])]
        task, pages = mf.build_unit(package_panels=panels,
                                    declared={"production_date": "2025-05-01",
                                              "declared_model": "old-100"})
        check(self, judge(task, pages), "reject", "MODEL_PREFIX_MISMATCH")

    def test_ambiguous_no_production_date(self):
        task, pages = mf.build_unit()
        check(self, judge(task, pages), "ambiguous", "PRODUCTION_DATE_MISSING")


if __name__ == "__main__":
    unittest.main()
