"""[Owner: Role A] R041 双面数值容差：pass / reject / ambiguous 三分测试（手写 facts，不读标准答案）。"""

from __future__ import annotations

import unittest

from tests.specs import helpers, mock_facts as mf


def judge(task, pages):
    return helpers.run("R041", task, pages)


class R041Test(unittest.TestCase):
    def test_pass_one_percent(self):
        task, pages = (mf.task(),[mf.page("m-front",[mf.panel("p1",[mf.field("标称重量","750 g")])],face_id="front"),mf.page("m-back",[mf.panel("p2",[mf.field("标称重量","742.5 g")])],face_id="back")])
        result = judge(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_reject_exceeds(self):
        task, pages = (mf.task(),[mf.page("m-front",[mf.panel("p1",[mf.field("标称重量","750 g")])],face_id="front"),mf.page("m-back",[mf.panel("p2",[mf.field("标称重量","775 g")])],face_id="back")])
        result = judge(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "WEIGHT_DIFF_EXCEEDS")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")

    def test_ambiguous_one_face(self):
        task, pages = (mf.task(),[mf.page("m-front",[mf.panel("p1",[mf.field("标称重量",None,"unreadable")])],face_id="front"),mf.page("m-back",[mf.panel("p2",[mf.field("标称重量","750 g")])],face_id="back")])
        result = judge(task, pages)
        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "WEIGHT_UNREADABLE")
        if "applicable" == "applicable":
            self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")


if __name__ == "__main__":
    unittest.main()
