"""[Owner: Role A] B001 两版本的决策测试：只用手写 facts，不读 references/。

断言同时检查 label 与 applicability（评审 A-REUSE-01 / B-SOP-04 的硬要求）。
"""

from __future__ import annotations

import unittest

from o2audit_v2.engine import compiler, interpreter
from tests.specs import mock_facts as mf

RULE_TEXT = {
    "3.0": "B001（测试用规则正文）：市场 Q、桌面灯、可充电的单件商品须提交包装实拍图与关联证明文件；"
           "包装最长边不小于 100mm 时标签须印制或粘贴在外包装上。",
    "3.1": "B001（测试用规则正文）：市场 Q、桌面灯、可充电的单件商品须提交包装实拍图与关联证明文件；"
           "包装最长边不小于 80mm 时标签须印制或粘贴在外包装上。",
}


def frozen(version: str = "3.0") -> dict:
    return compiler.compile_rule(
        {"rule_id": "B001", "rule_version": version, "rule_text": RULE_TEXT[version]},
        {"artifact_version": "test-v1"},
    )


def run(task: dict, pages: list[dict], version: str = "3.0") -> dict:
    return interpreter.evaluate_unit(task, pages, frozen(version))


class PassCaseTest(unittest.TestCase):
    def test_pass_has_label_and_evidence(self):
        task, pages = mf.build_unit()
        result = run(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "all_checks_passed")
        self.assertTrue(result["evidence"])
        self.assertTrue(result["evidence"][0]["material_id"])
        self.assertTrue(result["evidence"][0]["fact"])


class RejectCaseTest(unittest.TestCase):
    def test_missing_model_field(self):
        task, pages = mf.build_unit(
            package_panels=[
                mf.panel("pkg-label-1", [mf.field("材料编号", "QLAB-753826")]),
            ]
        )
        result = run(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "FIELD_MISSING")

    def test_model_mismatch(self):
        task, pages = mf.build_unit(
            package_panels=[mf.package_panel(model="EDU-999")],
        )
        result = run(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["reason_code"], "MODEL_MISMATCH")

    def test_number_format(self):
        task, pages = mf.build_unit(
            package_panels=[mf.package_panel(number="QLAB-75382")],
            document_panels=[mf.document_panel(number="QLAB-75382")],
        )
        result = run(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["reason_code"], "NUMBER_FORMAT_INVALID")

    def test_document_expired(self):
        task, pages = mf.build_unit(
            document_panels=[mf.document_panel(end="2029-07-11")],
        )
        result = run(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["reason_code"], "DOC_EXPIRED")

    def test_document_date_illegal(self):
        task, pages = mf.build_unit(
            document_panels=[mf.document_panel(end="2029-02-30")],
        )
        result = run(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["reason_code"], "DOC_DATE_INVALID")

    def test_model_not_covered(self):
        task, pages = mf.build_unit(
            document_panels=[mf.document_panel(covers="EDU-268")],
        )
        result = run(task, pages)
        self.assertEqual(result["label"], "reject")
        self.assertEqual(result["reason_code"], "DOC_MODEL_NOT_COVERED")


class AmbiguousCaseTest(unittest.TestCase):
    def test_number_unreadable_is_not_reject(self):
        task, pages = mf.build_unit(
            package_panels=[mf.package_panel(number=None, number_status="unreadable")],
        )
        result = run(task, pages)
        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["applicability"], "applicable")
        self.assertEqual(result["reason_code"], "NUMBER_UNREADABLE")

    def test_size_unknown_is_ambiguous(self):
        task, pages = mf.build_unit(declared={"package_longest_edge_mm": None})
        result = run(task, pages)
        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["reason_code"], "SIZE_UNKNOWN")

    def test_material_conflict_wins(self):
        task, pages = mf.build_unit(
            package_panels=[
                mf.package_panel("pkg-label-1", number="QLAB-753826"),
                mf.package_panel("pkg-label-2", number="QLAB-111111"),
            ]
        )
        result = run(task, pages)
        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["reason_code"], "MATERIAL_CONFLICT")

    def test_voided_label_is_excluded(self):
        task, pages = mf.build_unit(
            package_panels=[
                mf.package_panel("pkg-label-1", number="QLAB-753826"),
                mf.package_panel("pkg-label-2", number="QLAB-111111", voided=True),
            ]
        )
        result = run(task, pages)
        self.assertEqual(result["label"], "pass")


class ApplicabilityTest(unittest.TestCase):
    def test_not_applicable_short_circuits(self):
        task, pages = mf.build_unit(declared={"power_mode": "插电式"})
        result = run(task, pages)
        self.assertEqual(result["label"], "pass")
        self.assertEqual(result["applicability"], "not_applicable")
        self.assertEqual(result["reason_code"], "rule_not_applicable")

    def test_unknown_applicability(self):
        task, pages = mf.build_unit(declared={"category": None})
        result = run(task, pages)
        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["applicability"], "unknown")


class VersionBoundaryTest(unittest.TestCase):
    def test_90mm_tag_pass_in_30_reject_in_31(self):
        task, pages = mf.build_unit(
            package_panels=[
                mf.package_panel("pkg-label-1", carrier_type="tag", connection_visible=True),
            ],
            declared={"package_longest_edge_mm": 90},
        )
        result_30 = run(task, pages, "3.0")
        self.assertEqual(result_30["label"], "pass")

        result_31 = run(task, pages, "3.1")
        self.assertEqual(result_31["label"], "reject")
        self.assertEqual(result_31["reason_code"], "WRONG_CARRIER")

    def test_70mm_tag_allowed_in_both(self):
        task, pages = mf.build_unit(
            package_panels=[
                mf.package_panel("pkg-label-1", carrier_type="tag", connection_visible=True),
            ],
            declared={"package_longest_edge_mm": 70},
        )
        self.assertEqual(run(task, pages, "3.0")["label"], "pass")
        self.assertEqual(run(task, pages, "3.1")["label"], "pass")


class CompilerContractTest(unittest.TestCase):
    def test_parameters_are_version_bound(self):
        self.assertEqual(frozen("3.0")["parameters"], {"small_package_threshold_mm": 100})
        self.assertEqual(frozen("3.1")["parameters"], {"small_package_threshold_mm": 80})

    def test_rule_text_hash_recorded(self):
        rule = frozen()
        self.assertEqual(len(rule["rule_text_sha256"]), 64)
        self.assertEqual(rule["sop"]["decision_order"], ["conflict", "violated", "unknown", "all_ok"])

    def test_missing_spec_fails_loudly(self):
        with self.assertRaises(compiler.CompileError):
            compiler.compile_rule(
                {"rule_id": "R999", "rule_version": "3.0", "rule_text": "x"},
                {},
            )

    def test_unregistered_operator_fails(self):
        spec = compiler.load_spec("B001", "3.0")
        broken = dict(spec)
        broken["checks"] = [{"name": "x", "op": "no_such_op", "params": {}}]
        with self.assertRaises(compiler.CompileError):
            compiler._check_spec_structure(broken, "B001@test")

    def test_threshold_must_appear_in_rule_text(self):
        # 用 3.1 的正文去编译 3.0 的 Spec，必须失败而不是悄悄产出 100mm
        with self.assertRaises(compiler.CompileError):
            compiler.compile_rule(
                {"rule_id": "B001", "rule_version": "3.0", "rule_text": RULE_TEXT["3.1"]},
                {},
            )


if __name__ == "__main__":
    unittest.main()
