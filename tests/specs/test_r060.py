"""[Owner: Role A] R060 未定义阈值处理：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages):
    return helpers.run("R060", task, pages)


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


class R060Test(unittest.TestCase):
    def test_pass_model_on_package(self):
        task, pages = mf.build_unit(declared={"scenario": {"is_practice_box": True}, "declared_color_version": "红版"})
        check(self, judge(task, pages), "pass", "all_checks_passed")

    def test_ambiguous_tag_with_size(self):
        panels = [mf.panel("pkg-label-1", [mf.field("型号", "EDU-753")],
                           carrier_type="tag", connection_visible=True)]
        task, pages = mf.build_unit(package_panels=panels,
                                    declared={"scenario": {"is_practice_box": True},
                                              "package_longest_edge_mm": 35})
        check(self, judge(task, pages), "ambiguous", "SIZE_THRESHOLD_UNDEFINED")

    def test_reject_tag_not_connected(self):
        panels = [mf.panel("pkg-label-1", [mf.field("型号", "EDU-753")],
                           carrier_type="tag", connection_visible=False)]
        task, pages = mf.build_unit(package_panels=panels,
                                    declared={"scenario": {"is_practice_box": True}})
        check(self, judge(task, pages), "reject", "TAG_NOT_CONNECTED")

    def test_not_applicable_not_practice(self):
        task, pages = mf.build_unit(declared={"scenario": {"is_practice_box": False}})
        result = judge(task, pages)
        check(self, result, "pass", "rule_not_applicable", "not_applicable")


if __name__ == "__main__":
    unittest.main()
