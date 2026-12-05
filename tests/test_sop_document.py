"""[Owner: Role A] SOP / 建设 policy 导出文档的结构与一致性测试。"""

from __future__ import annotations

import json
import unittest

from o2audit_v2.engine import compiler, ops

TEMPLATE_KEYS = {"template_only", "rule_id", "rule_version", "source_quotes", "sop",
                 "build_policy", "artifact"}
SOP_KEYS = {"applicability", "facts_to_check", "evidence_requirements", "normalization",
            "decision_order", "label_conditions", "clarifications"}
POLICY_KEYS = {"atomic_capabilities", "reuse_decisions", "data_requirements", "labeling_plan",
               "model_and_tool_config", "evaluation_plugins", "quality_gates", "resource_budget",
               "promotion_conditions", "rollback_conditions"}


def frozen(rule_id: str, version: str = "3.0") -> dict:
    text = f"{rule_id}（导出测试用正文）：{rule_id} 的检查见 spec。"
    if rule_id == "B001":
        threshold = "100mm" if version == "3.0" else "80mm"
        text += f"包装最长边不小于 {threshold} 时，标签须直接印制或粘贴在外包装上。"
    return compiler.compile_rule(
        {"rule_id": rule_id, "rule_version": version, "rule_text": text},
        {"artifact_version": "doc-test"},
    )


class SopDocumentTest(unittest.TestCase):
    def test_b001_document_shape(self):
        doc = compiler.export_sop_document(frozen("B001"))
        self.assertEqual(set(doc), TEMPLATE_KEYS)
        self.assertFalse(doc["template_only"])
        self.assertEqual(doc["rule_id"], "B001")
        self.assertEqual(set(doc["sop"]), SOP_KEYS)
        self.assertEqual(set(doc["sop"]["label_conditions"]), {"pass", "reject", "ambiguous"})
        self.assertEqual(set(doc["build_policy"]), POLICY_KEYS)
        self.assertEqual(set(doc["artifact"]), {"version", "source_hash", "dependencies"})
        self.assertTrue(doc["source_quotes"])
        self.assertTrue(all(isinstance(text, str) and text.strip() for text in doc["source_quotes"]))

    def test_source_hash_matches_frozen_rule(self):
        rule = frozen("R041")
        doc = compiler.export_sop_document(rule)
        self.assertEqual(doc["artifact"]["source_hash"], rule["rule_text_sha256"])
        self.assertEqual(doc["artifact"]["dependencies"], rule["operator_dependencies"])

    def test_executable_ops_are_registered(self):
        for rule_id in ("B001", "R014", "R050", "R060"):
            doc = compiler.export_sop_document(frozen(rule_id))
            for item in doc["sop"]["facts_to_check"]:
                if item["op"] is not None:
                    self.assertIn(item["op"], ops.CHECKS, f"{rule_id} 引用了未注册算子")

    def test_reuse_decisions_point_to_real_rules(self):
        doc = compiler.export_sop_document(frozen("R041"))
        reuse = {item["capability"]: item["shared_with"] for item in doc["build_policy"]["reuse_decisions"]}
        self.assertIn("two_face_weights", reuse)

    def test_every_spec_exports(self):
        errors: list[str] = []
        for path in sorted(compiler.DEFAULT_SPECS_DIR.glob("*.json")):
            rule_id, version = path.stem.split("@")
            spec = json.loads(path.read_text(encoding="utf-8"))
            rule_text = "\n".join(quote["text"] for quote in spec["source_quotes"])
            try:
                compiler.export_sop_document(
                    compiler.compile_rule(
                        {"rule_id": rule_id, "rule_version": version, "rule_text": rule_text},
                        {"artifact_version": "doc-test"},
                    )
                )
            except compiler.CompileError as exc:
                errors.append(f"{path.name}: {exc}")
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
