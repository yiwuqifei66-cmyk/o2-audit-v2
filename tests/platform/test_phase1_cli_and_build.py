"""[Owner: Role C] Phase 1 平台底座验收测试（协议边界、LLM 网关、确定性构建、推理与标注流水线）。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import httpx

from o2audit_v2.build.builder import ArtifactStore, parse_rules_jsonl, run_build
from o2audit_v2.build.pipeline import Auditor, run_annotate, run_infer
from o2audit_v2.llm.gateway import LLMGateway, LLMGatewayError
from o2audit_v2.official.artifact_hash import tree_digest
from o2audit_v2.official.contracts import ContractError, annotation_errors, prediction_errors, read_rows
from o2audit_v2.protocol.io import atomic_write_json, atomic_write_jsonl, read_json, resolve_safe_material

def _official_sample_dir() -> Path:
    root = os.environ.get("O2_PACKAGE_ROOT", "").strip()
    if root:
        return Path(root) / "04_最小对接样例"
    return Path(__file__).resolve().parents[4] / "O2_AI商品审核官_资料包" / "04_最小对接样例"


OFFICIAL_SAMPLE_DIR = _official_sample_dir()


def _sample_task(
    *,
    uid: str = "u-demo-001",
    rule_id: str = "B001",
    rule_version: str = "3.1",
    category: str = "桌面灯",
    edge_mm: int = 150,
) -> dict:
    return {
        "audit_unit_id": uid,
        "sample_id": "s-demo-001",
        "rule_id": rule_id,
        "rule_version": rule_version,
        "review_date": "2029-07-12",
        "metadata": {
            "market": "Q",
            "category": category,
            "power_mode": "可充电",
            "declared_model": "EDU-753",
            "package_longest_edge_mm": edge_mm,
            "material_context": {
                "m-pkg": {"face_id": "front", "source_type": "photo", "is_standard_front_view": True},
                "m-doc": {"face_id": "front", "source_type": "photo", "is_standard_front_view": True},
            },
        },
        "materials": [
            {
                "material_id": "m-pkg",
                "role": "package_photos",
                "relative_path": "assets/pkg.png",
                "media_type": "image/png",
                "page_index": 1,
            },
            {
                "material_id": "m-doc",
                "role": "certificate_pages",
                "relative_path": "assets/doc.png",
                "media_type": "image/png",
                "page_index": 1,
            },
        ],
    }


def _mock_page_facts(
    material: dict,
    _ctx: dict,
    _root: Path,
    *,
    retry_ocr: bool = False,
    pkg_number: str = "QLAB-753826",
    doc_number: str = "QLAB-753826",
    carrier_type: str = "printed",
    connection_visible: bool | None = None,
) -> dict:
    del retry_ocr
    mid = material["material_id"]
    if material["role"] == "package_photos":
        return {
            "material_id": mid,
            "page_index": 1,
            "declared_role": "package_photos",
            "inferred_kind": "package",
            "face_id": "front",
            "source_type": "photo",
            "is_standard_front_view": True,
            "width": 1440,
            "height": 1080,
            "lines": [
                {"line_id": "l1", "text": "型号：EDU-753", "bbox": [0.12, 0.18, 0.28, 0.23], "score": 0.99, "panel_id": "p1", "status": "value"},
                {"line_id": "l2", "text": f"材料编号：{pkg_number}", "bbox": [0.12, 0.25, 0.38, 0.30], "score": 0.99, "panel_id": "p1", "status": "value"},
            ],
            "panels": [
                {
                    "panel_id": "p1",
                    "kind": "label",
                    "bbox": [0.10, 0.15, 0.80, 0.40],
                    "voided": False,
                    "region_complete": True,
                    "carrier": {"type": carrier_type, "connection_visible": connection_visible},
                    "fields": [
                        {"name": "型号", "raw": "型号：EDU-753", "value": "EDU-753", "status": "value", "bbox": [0.12, 0.18, 0.28, 0.23]},
                        {"name": "材料编号", "raw": f"材料编号：{pkg_number}", "value": pkg_number, "status": "value", "bbox": [0.12, 0.25, 0.38, 0.30]},
                    ],
                }
            ],
            "faces": [{"face_id": "front", "bbox": [0.05, 0.10, 0.95, 0.92], "complete": True}],
            "occlusions": [],
            "connections": [{"from_panel": "p1", "to_kind": "package", "bbox": [0.35, 0.28, 0.45, 0.32]}] if connection_visible else [],
            "marks": [],
            "grid": None,
        }
    return {
        "material_id": mid,
        "page_index": 1,
        "declared_role": "certificate_pages",
        "inferred_kind": "document",
        "face_id": "front",
        "source_type": "photo",
        "is_standard_front_view": True,
        "width": 1440,
        "height": 1080,
        "lines": [
            {"line_id": "d1", "text": f"材料编号：{doc_number}", "bbox": [0.15, 0.20, 0.42, 0.25], "score": 0.99, "panel_id": "doc1", "status": "value"},
        ],
        "panels": [
            {
                "panel_id": "doc1",
                "kind": "document",
                "bbox": [0.10, 0.15, 0.85, 0.55],
                "voided": False,
                "region_complete": True,
                "carrier": {"type": "printed", "connection_visible": None},
                "fields": [
                    {"name": "材料编号", "raw": f"材料编号：{doc_number}", "value": doc_number, "status": "value", "bbox": [0.15, 0.20, 0.42, 0.25]},
                    {"name": "覆盖型号", "raw": "覆盖型号：EDU-753", "value": "EDU-753", "status": "value", "bbox": [0.15, 0.27, 0.38, 0.32]},
                    {"name": "有效起始日", "raw": "有效起始日：2029-01-01", "value": "2029-01-01", "status": "value", "bbox": [0.15, 0.34, 0.40, 0.39]},
                    {"name": "有效截止日", "raw": "有效截止日：2029-07-12", "value": "2029-07-12", "status": "value", "bbox": [0.15, 0.41, 0.40, 0.46]},
                ],
            }
        ],
        "faces": [],
        "occlusions": [],
        "connections": [],
        "marks": [],
        "grid": None,
    }


class TestProtocolAndLLM(unittest.TestCase):
    def test_protocol_security_and_duplicate_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.txt").write_text("ok", encoding="utf-8")
            self.assertEqual(resolve_safe_material(root, "a.txt"), (root / "a.txt").resolve())
            with self.assertRaises(ValueError):
                resolve_safe_material(root, "../outside.txt")
            with self.assertRaises(ValueError):
                resolve_safe_material(root, r"sub\a.txt")

            dup = root / "dup.json"
            dup.write_text('{"k": 1, "k": 2}', encoding="utf-8")
            with self.assertRaises(ContractError):
                read_json(dup)

    def test_llm_gateway_offline_and_mock_http(self) -> None:
        offline = LLMGateway(model="gpt-4o-mini", api_key="")
        self.assertFalse(offline.is_available())
        res = offline.complete_json("sys", "usr")
        self.assertFalse(res.enabled)
        self.assertIsNone(res.data)

        def ok_handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.path, "/v1/chat/completions")
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": '```json\n{"decision":"reject","reason":"违反原文"}\n```'}}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 8},
                },
            )

        client = httpx.Client(transport=httpx.MockTransport(ok_handler))
        online = LLMGateway(model="test-model", base_url="https://mock.local/v1", api_key="sk-test", client=client)
        self.assertTrue(online.is_available())
        resp = online.complete_json("sys", "usr")
        self.assertTrue(resp.enabled)
        self.assertEqual(resp.data, {"decision": "reject", "reason": "违反原文"})
        self.assertEqual(resp.prompt_tokens, 12)

        err_client = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(503, text="busy")))
        broken = LLMGateway(model="test-model", base_url="https://mock.local/v1", api_key="sk-test", client=err_client)
        with self.assertRaises(LLMGatewayError):
            broken.complete_json("sys", "usr")


class TestBuildAndPipeline(unittest.TestCase):
    def _build_two_b001_rules(self, root: Path) -> tuple[Path, Path]:
        rules_path = root / "rules.jsonl"
        config_path = root / "config.json"
        b001_30 = {
            "rule_id": "B001",
            "version": "3.0",
            "rule_text": "在练习市场 Q，包装最长边小于 100 毫米时可使用固定附签。",
        }
        b001_31 = {
            "rule_id": "B001",
            "version": "3.1",
            "rule_text": "在练习市场 Q，包装最长边小于 80 毫米时可使用固定附签。",
        }
        atomic_write_jsonl(rules_path, [b001_30, b001_31])
        atomic_write_json(config_path, {"vision": {"retry_ocr": False}})
        return rules_path, config_path

    def test_deterministic_build_cache_and_bad_rule_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rules_path, config_path = self._build_two_b001_rules(root)
            cache_dir = root / "cache"

            out_a = root / "build-a"
            out_b = root / "build-b"
            rep_a = run_build(rules_path, config_path, out_a, cache_dir=cache_dir)
            rep_b = run_build(rules_path, config_path, out_b, cache_dir=cache_dir)

            self.assertEqual(len(rep_a["entries"]), 2)
            self.assertEqual(rep_a["errors"], [])
            self.assertEqual(rep_b["reused"], 2)
            self.assertEqual(tree_digest(out_a), tree_digest(out_b))
            self.assertTrue((out_a / "B001-3.0-SOP-and-policy.json").is_file())
            self.assertTrue((out_a / "B001-3.1-SOP-and-policy.json").is_file())

            # 坏行隔离：混入 1 条非法行 + 1 条未登记版本，合法 B001 仍可构建
            mixed = root / "mixed.jsonl"
            mixed.write_text(
                rules_path.read_text(encoding="utf-8")
                + '{"rule_id":"BAD999","version":"1.0","rule_text":"x"}\n'
                + '{"rule_id":"B001","version":"9.9","rule_text":"99mm"}\n',
                encoding="utf-8",
            )
            parsed = parse_rules_jsonl(mixed.read_text(encoding="utf-8"))
            self.assertEqual(len(parsed.errors), 1)
            self.assertEqual(parsed.errors[0]["line"], 3)
            rep_m = run_build(mixed, config_path, root / "build-mixed")
            self.assertEqual(len(rep_m["entries"]), 2)
            self.assertEqual(len(rep_m["errors"]), 2)

            # 篡改产物文件时 ArtifactStore 必须拦截
            store = ArtifactStore(out_a)
            entry, _ = store.get("B001", "3.1")
            target_file = out_a / entry["path"]
            target_file.write_text(target_file.read_text(encoding="utf-8") + " ", encoding="utf-8")
            tampered = ArtifactStore(out_a)
            with self.assertRaises(ValueError):
                tampered.get("B001", "3.1")

    def test_infer_bbox_enrichment_version_contrast_and_error_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rules_path, config_path = self._build_two_b001_rules(root)
            artifacts_dir = root / "artifacts"
            run_build(rules_path, config_path, artifacts_dir)
            store = ArtifactStore(artifacts_dir)

            # 1) 正常通过且自动从 PageFacts 补齐 bbox
            t_pass = _sample_task(uid="u-pass", rule_version="3.1", edge_mm=150)
            out_pass, trace_pass, _ = Auditor(store, facts_extractor=_mock_page_facts).review(t_pass, root)
            self.assertEqual(out_pass["execution_status"], "completed")
            self.assertEqual(out_pass["label"], "pass")
            self.assertEqual(out_pass["applicability"], "applicable")
            self.assertTrue(any("bbox" in e for e in out_pass["evidence"]))
            self.assertEqual(prediction_errors(out_pass, t_pass, store.get("B001", "3.1")[0]["artifact_version"]), [])
            self.assertTrue(any(s["stage"] == "decision" and s["checks"] for s in trace_pass["stages"]))

            # 2) 90mm 固定附签：3.0 通过，3.1 驳回
            def tag_extractor(mat, ctx, droot, *, retry_ocr=False):
                return _mock_page_facts(mat, ctx, droot, retry_ocr=retry_ocr, carrier_type="tag", connection_visible=True)

            t_30 = _sample_task(uid="u-90-30", rule_version="3.0", edge_mm=90)
            t_31 = _sample_task(uid="u-90-31", rule_version="3.1", edge_mm=90)
            out_30, _, _ = Auditor(store, facts_extractor=tag_extractor).review(t_30, root)
            out_31, _, _ = Auditor(store, facts_extractor=tag_extractor).review(t_31, root)
            self.assertEqual(out_30["label"], "pass")
            self.assertEqual(out_31["label"], "reject")

            # 3) 不适用短路：严禁触发读图抽取器
            def forbidden_extractor(*_args, **_kwargs):
                raise AssertionError("不适用短路时不应调用视觉抽取器")

            t_na = _sample_task(uid="u-na", rule_version="3.1", category="练习收纳盒")
            out_na, _, _ = Auditor(store, facts_extractor=forbidden_extractor).review(t_na, root)
            self.assertEqual(out_na["label"], "pass")
            self.assertEqual(out_na["applicability"], "not_applicable")
            self.assertEqual(out_na["reason_code"], "rule_not_applicable")
            self.assertEqual(prediction_errors(out_na, t_na, store.get("B001", "3.1")[0]["artifact_version"]), [])

            # 4) 抽取器异常：必须报 execution_status="error" + label=None
            def crashing_extractor(*_args, **_kwargs):
                raise RuntimeError("PNG 文件头损坏")

            out_err, _, _ = Auditor(store, facts_extractor=crashing_extractor).review(t_pass, root)
            self.assertEqual(out_err["execution_status"], "error")
            self.assertIsNone(out_err["label"])
            self.assertEqual(out_err["error_code"], "extract_facts")
            self.assertEqual(prediction_errors(out_err, t_pass, store.get("B001", "3.1")[0]["artifact_version"]), [])

            # 5) run_infer + run_annotate 文件落盘验证
            inputs_path = root / "tasks.jsonl"
            preds_path = root / "predictions.jsonl"
            targets_path = root / "targets.jsonl"
            annos_path = root / "annotations.jsonl"
            atomic_write_jsonl(inputs_path, [t_pass])
            atomic_write_jsonl(
                targets_path,
                [
                    {
                        "annotation_id": "ann-1",
                        "audit_unit_id": "u-pass",
                        "material_id": "m-pkg",
                        "page_index": 1,
                        "target": "提取指定材料中的型号完整文本行，包含字段名。",
                        "value_type": "string_or_null",
                        "normalization": "unicode_nfkc_strip",
                        "bbox_format": "normalized_xyxy",
                    }
                ],
            )
            run_infer(inputs_path, artifacts_dir, preds_path, facts_extractor=_mock_page_facts)
            self.assertEqual(len(read_rows(preds_path, missing_ok=False)), 1)
            self.assertEqual(len(read_rows(Path(f"{preds_path}.trace.jsonl"), missing_ok=False)), 1)

            def mock_locator(_page, _inst, _params):
                return "型号：EDU-753", "value", [0.12, 0.18, 0.28, 0.23]

            annos = run_annotate(
                inputs_path,
                targets_path,
                artifacts_dir,
                annos_path,
                facts_extractor=_mock_page_facts,
                target_locator=mock_locator,
            )
            self.assertEqual(len(annos), 1)
            self.assertEqual(annotation_errors(annos[0], read_rows(targets_path)[0], t_pass), [])

    @unittest.skipUnless(OFFICIAL_SAMPLE_DIR.is_dir(), "本地未找到官方最小对接样例目录")
    def test_official_62_rules_cli_build_determinism(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_1 = root / "official-build-1"
            out_2 = root / "official-build-2"
            for out_dir in (out_1, out_2):
                proc = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "o2audit_v2",
                        "build",
                        "--rules",
                        str(OFFICIAL_SAMPLE_DIR / "rules.jsonl"),
                        "--config",
                        str(OFFICIAL_SAMPLE_DIR / "config.json"),
                        "--out",
                        str(out_dir),
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            store = ArtifactStore(out_1)
            self.assertEqual(len(store.entries), 62)
            self.assertEqual(tree_digest(out_1), tree_digest(out_2))


if __name__ == "__main__":
    unittest.main()
