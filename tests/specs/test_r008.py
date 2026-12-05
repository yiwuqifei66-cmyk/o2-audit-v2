"""[Owner: Role A] R008 套装型号覆盖：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages, version="3.0"):
    return helpers.run("R008", task, pages, version)


class R008Test(unittest.TestCase):
    def test_pass(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("组件型号","EDU-101、EDU-202")])], declared={"scenario":{"is_multi_pack":True},"declared_component_models":[{"component_id":"a","model":"EDU-101"},{"component_id":"b","model":"EDU-202"}]})
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_mismatch(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("组件型号","EDU-101、EDU-999")])], declared={"scenario":{"is_multi_pack":True},"declared_component_models":[{"component_id":"a","model":"EDU-101"},{"component_id":"b","model":"EDU-202"}]})
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "COMPONENT_SET_MISMATCH")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_ambiguous_unreadable(self):
        task, pages = mf.build_unit(package_panels=[mf.panel("p1",[mf.field("组件型号",None,"unreadable")])], declared={"scenario":{"is_multi_pack":True},"declared_component_models":[{"component_id":"a","model":"EDU-101"}]})
        result = judge(task, pages)
        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "COMPONENT_LIST_UNREADABLE")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_ambiguous_unknown_applicability(self):
        task, pages = mf.build_unit(declared={"scenario":{},"declared_component_models":[{"component_id":"a","model":"EDU-101"}]})
        result = judge(task, pages)
        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["applicability"], "unknown")
        self.assertEqual(result["reason_code"], "unknown_applicability")
        if result["applicability"] == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


if __name__ == "__main__":
    unittest.main()
