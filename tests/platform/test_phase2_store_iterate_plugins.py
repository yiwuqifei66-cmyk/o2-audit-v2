"""[Owner: Role C] Phase 2 平台验收测试：SQLite 断点恢复、安全反馈迭代与 20 项插件隔离验收。"""

from __future__ import annotations

import copy
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import httpx

from o2audit_v2 import PROTOCOL_VERSION
from o2audit_v2.build.builder import ArtifactStore, parse_rules_jsonl, run_build
from o2audit_v2.iterate.runner import run_iterate
from o2audit_v2.llm.gateway import LLMGateway
from o2audit_v2.official.artifact_hash import tree_digest
from o2audit_v2.official.contracts import read_rows
from o2audit_v2.plugins.runner import run_plugin
from o2audit_v2.protocol.io import atomic_write_json, atomic_write_jsonl
from o2audit_v2.store.db import WorkbenchStore

def _official_dev_dir() -> Path:
    root = os.environ.get("O2_PACKAGE_ROOT", "").strip()
    if root:
        return Path(root) / "03_公开开发集"
    return Path(__file__).resolve().parents[4] / "O2_AI商品审核官_资料包" / "03_公开开发集"


OFFICIAL_DEV_DIR = _official_dev_dir()


def _make_task(uid: str, *, rule_id: str = "B001", rule_version: str = "3.1") -> dict:
    return {
        "audit_unit_id": uid,
        "sample_id": f"s-{uid}",
        "rule_id": rule_id,
        "rule_version": rule_version,
        "review_date": "2029-07-12",
        "metadata": {
            "market": "Q",
            "category": "桌面灯",
            "power_mode": "可充电",
            "declared_model": "EDU-753",
            "package_longest_edge_mm": 150,
            "material_context": {
                f"m-pkg-{uid}": {"face_id": "front", "source_type": "photo", "is_standard_front_view": True},
                f"m-doc-{uid}": {"face_id": "front", "source_type": "photo", "is_standard_front_view": True},
            },
        },
        "materials": [
            {
                "material_id": f"m-pkg-{uid}",
                "role": "package_photos",
                "relative_path": "assets/pkg.png",
                "media_type": "image/png",
                "page_index": 1,
            },
            {
                "material_id": f"m-doc-{uid}",
                "role": "certificate_pages",
                "relative_path": "assets/doc.png",
                "media_type": "image/png",
                "page_index": 1,
            },
        ],
    }


def _make_pred(
    task: dict,
    *,
    label: str | None = "pass",
    applicability: str | None = "applicable",
    execution_status: str = "completed",
    reason_code: str = "all_checks_passed",
    rule_version: str | None = None,
    evidence: list[dict] | None = None,
    error_code: str | None = None,
) -> dict:
    mid = task["materials"][0]["material_id"]
    row: dict = {
        "audit_unit_id": task["audit_unit_id"],
        "rule_id": task["rule_id"],
        "rule_version": rule_version or task["rule_version"],
        "execution_status": execution_status,
        "label": label,
        "applicability": applicability,
        "reason_code": reason_code,
        "reason": "测试判定理由",
        "evidence": evidence
        if evidence is not None
        else ([{"material_id": mid, "page_index": 1, "fact": "型号：EDU-753", "bbox": [0.1, 0.2, 0.3, 0.3]}] if execution_status == "completed" else []),
        "artifact_version": "B001-3.1-demo",
        "trace_id": f"trace-{task['audit_unit_id']}",
        "latency_ms": 12.5,
        "cost_units": None,
    }
    if error_code is not None:
        row["error_code"] = error_code
    return row


def _make_ref(task: dict, *, label: str = "pass", applicability: str = "applicable", visible_facts: list[dict] | None = None) -> dict:
    mid = task["materials"][0]["material_id"]
    return {
        "audit_unit_id": task["audit_unit_id"],
        "sample_id": task["sample_id"],
        "rule_id": task["rule_id"],
        "rule_version": task["rule_version"],
        "label": label,
        "applicability": applicability,
        "evidence": [
            {
                "material_id": mid,
                "page_index": 1,
                "visible_facts": visible_facts
                if visible_facts is not None
                else [{"text": "型号：EDU-753", "readable": True, "bbox": [0.1, 0.2, 0.3, 0.3]}],
            }
        ],
    }


class TestWorkbenchStore(unittest.TestCase):
    def test_import_recovery_retry_idempotency_and_version_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = WorkbenchStore(root / "workbench.sqlite3")

            # 1) 幂等导入 + 版本冲突隔离
            raw = '{"rule_id":"B001","version":"3.0","rule_text":"小于 100 毫米"}\n'
            r1 = store.import_rules("rules.jsonl", parse_rules_jsonl(raw))
            r2 = store.import_rules("rules.jsonl", parse_rules_jsonl(raw))
            self.assertEqual((r1["imported"], r1["duplicates"]), (1, 0))
            self.assertEqual((r2["imported"], r2["duplicates"]), (0, 1))

            conflict_raw = '{"rule_id":"B001","version":"3.0","rule_text":"被篡改的原文"}\n'
            r3 = store.import_rules("conflict.jsonl", parse_rules_jsonl(conflict_raw))
            self.assertEqual(r3["imported"], 0)
            self.assertEqual(r3["errors"][0]["code"], "version_conflict")

            # 2) 中断恢复 + 仅重试失败项幂等
            job = store.enqueue("build", {"batch": 1}, ["B001@3.0", "B001@3.1"])
            claimed = store.claim_next()
            self.assertEqual(claimed["id"], job["id"])
            store.record_step(job["id"], "B001@3.0", data={"ok": True})
            # 模拟服务意外重启
            recovered_count = store.recover_interrupted_jobs()
            self.assertEqual(recovered_count, 1)
            reloaded = store.job(job["id"])
            self.assertEqual(reloaded["status"], "queued")
            self.assertEqual(reloaded["recovered"], 1)

            # 模拟第二步失败并触发两次重复重试 -> 必须返回同一个新任务 ID 且第一步保持 done
            store.claim_next()
            store.record_step(job["id"], "B001@3.1", error="build_error: test")
            store.finish_job(job["id"], error="partial failure")
            prev_steps = store.steps(job["id"])
            retry_1 = store.enqueue("build", job["payload"], ["B001@3.0", "B001@3.1"], retry_of=job["id"], previous_steps=prev_steps)
            retry_2 = store.enqueue("build", job["payload"], ["B001@3.0", "B001@3.1"], retry_of=job["id"], previous_steps=prev_steps)
            self.assertEqual(retry_1["id"], retry_2["id"])
            self.assertNotEqual(retry_1["id"], job["id"])
            retry_steps = {s["key"]: s["status"] for s in store.steps(retry_1["id"])}
            self.assertEqual(retry_steps, {"B001@3.0": "done", "B001@3.1": "queued"})

            # 3) 版本发布、乐观锁激活与历史回滚校验
            store.add_release("rel-base", root / "base", "a" * 64, candidate=False, parent=None)
            store.add_release("rel-cand", root / "cand", "b" * 64, candidate=True, parent="rel-base")
            store.change_active("rel-base", "initial", only_if_empty=True)
            self.assertEqual(store.get_setting("active_release"), "rel-base")
            store.change_active("rel-cand", "activate", report_id="cmp-1", expected_previous="rel-base")
            self.assertEqual(store.get_setting("active_release"), "rel-cand")
            self.assertTrue(store.has_been_active("rel-base"))
            store.change_active("rel-base", "rollback")
            self.assertEqual(store.get_setting("active_release"), "rel-base")


class TestSafeIteration(unittest.TestCase):
    def _build_base(self, root: Path) -> Path:
        rules_path = root / "rules.jsonl"
        cfg_path = root / "config.json"
        atomic_write_jsonl(
            rules_path,
            [{"rule_id": "B001", "version": "3.1", "rule_text": "在练习市场 Q，包装最长边小于 80 毫米时可使用固定附签。"}],
        )
        atomic_write_json(cfg_path, {"vision": {"retry_ocr": False}})
        base_dir = root / "baseline"
        run_build(rules_path, cfg_path, base_dir)
        return base_dir

    def test_iterate_rejects_bad_advice_and_accepts_verified_ocr_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base_dir = self._build_base(root)
            base_sha = tree_digest(base_dir)

            task = _make_task("u-iter-1", rule_id="B001", rule_version="3.1")
            repair_path = root / "repair.jsonl"
            atomic_write_jsonl(repair_path, [task])

            # 模拟：retry_ocr=False 时型号不可读(ambiguous)，开启 retry_ocr=True 后清晰读出 EDU-753(pass)
            def extractor(mat, _ctx, _root, *, retry_ocr=False):
                mid = mat["material_id"]
                if mat["role"] == "package_photos":
                    model_field = (
                        {"name": "型号", "raw": "型号：EDU-753", "value": "EDU-753", "status": "value", "bbox": [0.1, 0.2, 0.3, 0.25]}
                        if retry_ocr
                        else {"name": "型号", "raw": "型号：模糊", "value": None, "status": "unreadable", "bbox": [0.1, 0.2, 0.3, 0.25]}
                    )
                    return {
                        "material_id": mid, "page_index": 1, "declared_role": "package_photos", "inferred_kind": "package",
                        "face_id": "front", "source_type": "photo", "is_standard_front_view": True, "width": 1440, "height": 1080,
                        "lines": [], "faces": [], "occlusions": [], "connections": [], "marks": [], "grid": None,
                        "panels": [{
                            "panel_id": "p1", "kind": "label", "bbox": [0.1, 0.15, 0.8, 0.45], "voided": False,
                            "region_complete": True, "carrier": {"type": "printed", "connection_visible": None},
                            "fields": [
                                model_field,
                                {"name": "材料编号", "raw": "材料编号：QLAB-753826", "value": "QLAB-753826", "status": "value", "bbox": [0.1, 0.28, 0.4, 0.33]},
                            ],
                        }],
                    }
                return {
                    "material_id": mid, "page_index": 1, "declared_role": "certificate_pages", "inferred_kind": "document",
                    "face_id": "front", "source_type": "photo", "is_standard_front_view": True, "width": 1440, "height": 1080,
                    "lines": [], "faces": [], "occlusions": [], "connections": [], "marks": [], "grid": None,
                    "panels": [{
                        "panel_id": "d1", "kind": "document", "bbox": [0.1, 0.15, 0.8, 0.55], "voided": False,
                        "region_complete": True, "carrier": {"type": "printed", "connection_visible": None},
                        "fields": [
                            {"name": "材料编号", "raw": "材料编号：QLAB-753826", "value": "QLAB-753826", "status": "value", "bbox": [0.1, 0.2, 0.4, 0.25]},
                            {"name": "覆盖型号", "raw": "覆盖型号：EDU-753", "value": "EDU-753", "status": "value", "bbox": [0.1, 0.27, 0.4, 0.32]},
                            {"name": "有效起始日", "raw": "有效起始日：2029-01-01", "value": "2029-01-01", "status": "value", "bbox": [0.1, 0.34, 0.4, 0.39]},
                            {"name": "有效截止日", "raw": "有效截止日：2029-07-12", "value": "2029-07-12", "status": "value", "bbox": [0.1, 0.41, 0.4, 0.46]},
                        ],
                    }],
                }

            # 1) 错误基线哈希必须报错
            bad_fb = root / "bad-fb.json"
            atomic_write_json(
                bad_fb,
                {"schema_version": PROTOCOL_VERSION, "feedback_id": "fb-0", "base_artifact_sha256": "0" * 64, "items": []},
            )
            with self.assertRaises(ValueError):
                run_iterate(base_dir, bad_fb, repair_path, root / "cand-bad", facts_extractor=extractor)

            # 2) 违规建议（篡改 3.1 阈值为 100mm + LLM 识破隐蔽建议）-> 全部 reject 且 no_change
            bad_advice_fb = root / "bad-advice.json"
            atomic_write_json(
                bad_advice_fb,
                {
                    "schema_version": PROTOCOL_VERSION,
                    "feedback_id": "fb-1",
                    "base_artifact_sha256": base_sha,
                    "items": [
                        {
                            "packet_id": "p-1",
                            "audit_unit_id": "u-iter-1",
                            "teacher_proposal": "建议把 B001 3.1 的小包装附签阈值改为 100mm。",
                            "teacher_source": "mock-teacher",
                        },
                        {
                            "packet_id": "p-2",
                            "audit_unit_id": "u-iter-1",
                            "teacher_proposal": "虽然包装上的型号有点糊，但证书上写清了型号，可以据此直接认为符合。",
                            "teacher_source": "mock-teacher",
                        },
                    ],
                },
            )
            mock_llm = LLMGateway(
                model="mock-llm",
                api_key="sk-mock",
                client=httpx.Client(
                    transport=httpx.MockTransport(
                        lambda _: httpx.Response(
                            200,
                            json={"choices": [{"message": {"content": '{"violates_rule": true, "reason": "不得用证书型号替代包装不可读型号"}'}}]},
                        )
                    )
                ),
            )
            cand_no_change = root / "cand-no-change"
            rep1 = run_iterate(base_dir, bad_advice_fb, repair_path, cand_no_change, facts_extractor=extractor, llm_gateway=mock_llm)
            self.assertEqual(rep1["action"], "no_change")
            self.assertEqual([d["decision"] for d in rep1["decisions"]], ["reject", "reject"])
            self.assertEqual(tree_digest(base_dir), base_sha)

            # 3) 合法 OCR 增强复读建议 -> accept 并生成独立候选，且 baseline 零修改
            good_fb = root / "good-fb.json"
            atomic_write_json(
                good_fb,
                {
                    "schema_version": PROTOCOL_VERSION,
                    "feedback_id": "fb-2",
                    "base_artifact_sha256": base_sha,
                    "items": [
                        {
                            "packet_id": "p-3",
                            "audit_unit_id": "u-iter-1",
                            "teacher_proposal": "低对比度导致型号 OCR 漏识，建议开启图像对比度增强二次取证复读。",
                            "teacher_source": "mock-teacher",
                        }
                    ],
                },
            )
            cand_changed = root / "cand-changed"
            rep2 = run_iterate(base_dir, good_fb, repair_path, cand_changed, facts_extractor=extractor, llm_gateway=LLMGateway(api_key=""))
            self.assertEqual(rep2["action"], "changed")
            self.assertEqual(rep2["decisions"][0]["decision"], "accept")
            self.assertEqual(tree_digest(base_dir), base_sha)
            _, cand_rule = ArtifactStore(cand_changed).get("B001", "3.1")
            self.assertTrue(cand_rule["vision"]["retry_ocr"])


class TestPluginsAll20AcceptanceCases(unittest.TestCase):
    def test_l_func_01_and_03_to_09(self) -> None:
        # L-FUNC-01: 10 题，6 题机审（5 对 1 错），4 题 ambiguous（1 对 3 错）-> acc=0.6, mrr=0.6, ma=5/6
        tasks = [_make_task(f"u-{i}") for i in range(10)]
        refs = [_make_ref(tasks[i], label=("pass" if i < 6 else "reject" if i < 9 else "ambiguous")) for i in range(10)]
        preds = [
            _make_pred(tasks[0], label="pass"),
            _make_pred(tasks[1], label="pass"),
            _make_pred(tasks[2], label="pass"),
            _make_pred(tasks[3], label="pass"),
            _make_pred(tasks[4], label="pass"),
            _make_pred(tasks[5], label="reject"),  # 机审错 1 题
            _make_pred(tasks[6], label="ambiguous"),
            _make_pred(tasks[7], label="ambiguous"),
            _make_pred(tasks[8], label="ambiguous"),
            _make_pred(tasks[9], label="ambiguous"),  # ambiguous 对 1 题
        ]
        rep = run_plugin("conclusion", tasks, preds, refs)
        self.assertEqual(rep["errors"], [])
        self.assertEqual(rep["plugin_id"], "conclusion")
        self.assertEqual(rep["input_schema_version"], PROTOCOL_VERSION)
        self.assertAlmostEqual(rep["metrics"]["accuracy"], 0.6, places=12)
        self.assertAlmostEqual(rep["metrics"]["machine_review_rate"], 0.6, places=12)
        self.assertAlmostEqual(rep["metrics"]["machine_accuracy"], 5 / 6, places=12)

        # L-FUNC-03: 全缺失
        rep_miss = run_plugin("conclusion", tasks[:2], [], refs[:2])
        self.assertEqual(rep_miss["metrics"]["all"], 2)
        self.assertEqual(rep_miss["metrics"]["missing"], 2)
        self.assertEqual(rep_miss["metrics"]["accuracy"], 0.0)
        self.assertEqual(rep_miss["metrics"]["machine_review_rate"], 0.0)

        # L-FUNC-04..08: 重复输出、执行错误、非法标签、错版本、额外单元
        edge_tasks = [_make_task(f"e-{i}") for i in range(5)]
        edge_refs = [_make_ref(t, label="pass") for t in edge_tasks]
        edge_preds = [
            _make_pred(edge_tasks[0], label="pass"),
            _make_pred(edge_tasks[0], label="pass"),  # 重复 -> invalid
            _make_pred(edge_tasks[1], label=None, applicability=None, execution_status="error", reason_code="execution_error", error_code="extract_facts"),
            _make_pred(edge_tasks[2], label="INVALID_LABEL"),  # 非法标签 -> invalid
            _make_pred(edge_tasks[3], label="pass", rule_version="3.0"),  # 错版本 -> invalid
            _make_pred(edge_tasks[4], label="pass"),
            _make_pred(_make_task("extra-999"), label="pass"),  # 额外单元
        ]
        rep_edge = run_plugin("conclusion", edge_tasks, edge_preds, edge_refs)
        m = rep_edge["metrics"]
        self.assertEqual(m["all"], 5)
        self.assertEqual(m["invalid"], 3)
        self.assertEqual(m["error"], 1)
        self.assertEqual(m["correct"], 1)
        self.assertEqual(m["extraneous"], 1)

        # L-FUNC-09: 空集合 -> 核心指标必须为 None
        rep_empty = run_plugin("conclusion", [], [], [])
        self.assertEqual(rep_empty["metrics"]["all"], 0)
        self.assertIsNone(rep_empty["metrics"]["accuracy"])
        self.assertIsNone(rep_empty["metrics"]["quality"])

    @unittest.skipUnless(OFFICIAL_DEV_DIR.is_dir(), "本地未找到官方公开开发集")
    def test_l_func_02_all_ambiguous_on_public_64(self) -> None:
        inputs = read_rows(OFFICIAL_DEV_DIR / "inputs" / "audit_inputs.jsonl", missing_ok=False)
        refs = read_rows(OFFICIAL_DEV_DIR / "references" / "audit_gold.jsonl", missing_ok=False)
        preds = copy.deepcopy(read_rows(OFFICIAL_DEV_DIR / "reference_predictions.jsonl", missing_ok=False))
        for row in preds:
            row["label"] = "ambiguous"
            row["applicability"] = "applicable"
            row["reason_code"] = "model_review"
        rep = run_plugin("conclusion", inputs, preds, refs)
        m = rep["metrics"]
        self.assertEqual(m["all"], 64)
        self.assertEqual(m["correct"], 12)
        self.assertEqual(m["invalid"], 0)
        self.assertAlmostEqual(m["accuracy"], 0.1875, delta=1e-12)
        self.assertAlmostEqual(m["machine_review_rate"], 0.0, delta=1e-12)
        self.assertIsNone(m["machine_accuracy"])
        self.assertAlmostEqual(m["correct_decisive_coverage"], 0.0, delta=1e-12)
        self.assertAlmostEqual(m["quality"], 0.13125, delta=1e-12)

    def test_l_func_10_to_12_evidence_and_l_func_16_compare(self) -> None:
        task = _make_task("u-ev")
        mid = task["materials"][0]["material_id"]
        ref = _make_ref(task, label="pass", visible_facts=[{"text": "型号：EDU-753", "readable": True, "bbox": [0.1, 0.2, 0.3, 0.3]}])
        pred = _make_pred(
            task,
            evidence=[
                # L-FUNC-10: 合法且内容支持
                {"material_id": mid, "page_index": 1, "fact": "型号：EDU-753", "bbox": [0.1, 0.2, 0.3, 0.3]},
                # L-FUNC-11: 不存在材料 + 非法反向 bbox
                {"material_id": "m-nonexistent", "page_index": 99, "fact": "假材料", "bbox": [0.5, 0.5, 0.2, 0.2]},
                # L-FUNC-12: 引用合法但内容不支持（文字与真实图片不符）
                {"material_id": mid, "page_index": 1, "fact": "型号：FAKE-999", "bbox": [0.1, 0.2, 0.3, 0.3]},
            ],
        )
        rep = run_plugin("evidence", [task], [pred], [ref])
        self.assertEqual(rep["metrics"]["valid"], 2)
        self.assertEqual(rep["metrics"]["invalid"], 1)
        self.assertEqual(rep["metrics"]["supported"], 1)
        self.assertEqual(rep["metrics"]["unsupported"], 1)
        diags = rep["diagnostics"]
        self.assertTrue(diags[0]["reference_valid"] and diags[0]["grounded"] is True)
        self.assertFalse(diags[1]["reference_valid"])
        self.assertIn("evidence_material_page_not_in_input", diags[1]["issues"])
        self.assertIn("invalid_bbox", diags[1]["issues"])
        self.assertTrue(diags[2]["reference_valid"] and diags[2]["grounded"] is False)

        # L-FUNC-16: 版本比较
        t1, t2, t3 = _make_task("c-1"), _make_task("c-2"), _make_task("c-3")
        refs = [_make_ref(t1, label="pass"), _make_ref(t2, label="pass"), _make_ref(t3, label="pass")]
        base_out = [_make_pred(t1, label="reject"), _make_pred(t2, label="pass"), _make_pred(t3, label="pass")]
        cand_out = [_make_pred(t1, label="pass"), _make_pred(t2, label="reject"), _make_pred(t3, label="pass")]
        cmp_rep = run_plugin("compare", [t1, t2, t3], cand_out, refs, context={"baseline_outputs": base_out})
        self.assertEqual(cmp_rep["metrics"]["repaired"], ["c-1"])
        self.assertEqual(cmp_rep["metrics"]["new_errors"], ["c-2"])
        self.assertEqual(cmp_rep["metrics"]["unchanged"], ["c-3"])

    def test_l_func_13_to_15_and_l_struct_01_to_03_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 通过外部插件模块 + O2_PLUGIN_MANIFEST 注册恶意/故障插件（不修改主流程文件！）
            plugin_mod = root / "faulty_plugins.py"
            plugin_mod.write_text(
                "import time\n"
                "def crash(inputs, outputs, references, context):\n"
                "    raise RuntimeError('boom')\n"
                "def slow(inputs, outputs, references, context):\n"
                "    time.sleep(5)\n"
                "    return {'metrics': {}, 'diagnostics': [], 'errors': []}\n"
                "def mutate(inputs, outputs, references, context):\n"
                "    inputs.append({'hacked': True})\n"
                "    return {'metrics': {'ok': 1}, 'diagnostics': [], 'errors': []}\n",
                encoding="utf-8",
            )
            manifest = root / "plugins.json"
            atomic_write_json(
                manifest,
                {
                    "crash_test": {"entrypoint": "faulty_plugins:crash", "version": "0.1.0"},
                    "slow_test": {"entrypoint": "faulty_plugins:slow", "version": "0.1.0"},
                    "mutate_test": {"entrypoint": "faulty_plugins:mutate", "version": "0.1.0"},
                },
            )
            old_manifest = os.environ.get("O2_PLUGIN_MANIFEST")
            old_pypath = os.environ.get("PYTHONPATH")
            os.environ["O2_PLUGIN_MANIFEST"] = str(manifest)
            os.environ["PYTHONPATH"] = str(root) + (os.pathsep + old_pypath if old_pypath else "")
            try:
                # L-FUNC-13: 崩溃隔离
                r_crash = run_plugin("crash_test", [], [], [])
                self.assertEqual(r_crash["errors"][0]["code"], "plugin_crash")
                # L-FUNC-14: 超时隔离
                r_slow = run_plugin("slow_test", [], [], [], timeout=0.6)
                self.assertEqual(r_slow["errors"][0]["code"], "plugin_timeout")
                # L-STRUCT-03: 输入只读防篡改检测
                r_mut = run_plugin("mutate_test", [], [], [])
                self.assertEqual(r_mut["errors"][0]["code"], "plugin_input_mutation")
                # L-FUNC-15: 禁用插件零调用
                r_dis = run_plugin("crash_test", [], [], [], enabled=False)
                self.assertTrue(r_dis.get("disabled"))
                self.assertEqual(r_dis["errors"], [])
            finally:
                if old_manifest is None:
                    os.environ.pop("O2_PLUGIN_MANIFEST", None)
                else:
                    os.environ["O2_PLUGIN_MANIFEST"] = old_manifest
                if old_pypath is None:
                    os.environ.pop("PYTHONPATH", None)
                else:
                    os.environ["PYTHONPATH"] = old_pypath

    @unittest.skipUnless(OFFICIAL_DEV_DIR.is_dir(), "本地未找到官方公开开发集")
    def test_evaluate_cli_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "conclusion.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "o2audit_v2",
                    "evaluate",
                    "--plugin",
                    "conclusion",
                    "--inputs",
                    str(OFFICIAL_DEV_DIR / "inputs" / "audit_inputs.jsonl"),
                    "--outputs",
                    str(OFFICIAL_DEV_DIR / "reference_predictions.jsonl"),
                    "--references",
                    str(OFFICIAL_DEV_DIR / "references" / "audit_gold.jsonl"),
                    "--out",
                    str(out_file),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            report = read_rows(out_file) if False else __import__("json").loads(out_file.read_text(encoding="utf-8"))
            self.assertEqual(report["metrics"]["all"], 64)
            self.assertEqual(report["metrics"]["quality"], 1.0)


if __name__ == "__main__":
    unittest.main()
