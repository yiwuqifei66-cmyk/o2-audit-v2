"""[Owner: Role A] R057 两种方案择一完整满足：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages):
    return helpers.run("R057", task, pages)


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


class R057Test(unittest.TestCase):
    def test_pass_printed(self):
        task, pages = mf.build_unit()
        check(self, judge(task, pages), "pass", "all_checks_passed")

    def test_pass_tag_connected(self):
        panels = [mf.panel("pkg-label-1", [mf.field("型号", "EDU-753"),
                                           mf.field("材料编号", "QLAB-753826")],
                           carrier_type="tag", connection_visible=True)]
        task, pages = mf.build_unit(package_panels=panels)
        check(self, judge(task, pages), "pass", "all_checks_passed")

    def test_reject_tag_not_connected(self):
        panels = [mf.panel("pkg-label-1", [mf.field("型号", "EDU-753"),
                                           mf.field("材料编号", "QLAB-753826")],
                           carrier_type="tag", connection_visible=False)]
        task, pages = mf.build_unit(package_panels=panels)
        check(self, judge(task, pages), "reject", "TAG_NOT_CONNECTED")

    def test_ambiguous_tag_connection_unknown(self):
        panels = [mf.panel("pkg-label-1", [mf.field("型号", "EDU-753"),
                                           mf.field("材料编号", "QLAB-753826")],
                           carrier_type="tag", connection_visible=None)]
        task, pages = mf.build_unit(package_panels=panels)
        check(self, judge(task, pages), "ambiguous", "TAG_CONNECTION_UNKNOWN")


if __name__ == "__main__":
    unittest.main()
