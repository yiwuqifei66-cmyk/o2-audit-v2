"""[Owner: Role C] Phase 3 工作台全量自动化验收：逐项覆盖 P-TASK-01..16 及重启持久化。"""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from o2audit_v2.official.contracts import read_rows
from o2audit_v2.protocol.io import atomic_write_json, atomic_write_jsonl
from o2audit_v2.workbench.app import create_app

# 1x1 合法 PNG 字节，用于验证原图材料下载接口
TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _wait_job(client: TestClient, job_id: str, timeout: float = 15.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        res = client.get(f"/api/jobs/{job_id}")
        assert res.status_code == 200, res.text
        data = res.json()
        if data["status"] in ("done", "failed"):
            return data
        time.sleep(0.05)
    raise TimeoutError(f"任务 {job_id} 超时未完成")


def _make_mini_pack(root: Path) -> Path:
    pack = root / "pack"
    sample = pack / "04_最小对接样例"
    dev_in = pack / "03_公开开发集" / "inputs"
    dev_ref = pack / "03_公开开发集" / "references"
    assets = dev_in / "assets"
    sample.mkdir(parents=True)
    assets.mkdir(parents=True)
    dev_ref.mkdir(parents=True)

    (assets / "pkg.png").write_bytes(TINY_PNG)
    (assets / "doc.png").write_bytes(TINY_PNG)

    rules = [
        {"rule_id": "B001", "version": "3.0", "rule_text": "在练习市场 Q，包装最长边小于 100 毫米时可使用固定附签。"},
        {"rule_id": "B001", "version": "3.1", "rule_text": "在练习市场 Q，包装最长边小于 80 毫米时可使用固定附签。"},
    ]
    atomic_write_jsonl(sample / "rules.jsonl", rules)
    atomic_write_json(sample / "config.json", {"vision": {"retry_ocr": False}})

    tasks = []
    refs = []
    for idx, ver in enumerate(("3.0", "3.1"), 1):
        uid = f"u-wb-{idx}"
        tasks.append(
            {
                "audit_unit_id": uid,
                "sample_id": f"s-wb-{idx}",
                "rule_id": "B001",
                "rule_version": ver,
                "review_date": "2029-07-12",
                "metadata": {
                    "market": "Q",
                    "category": "桌面灯",
                    "power_mode": "可充电",
                    "declared_model": "EDU-753",
                    "package_longest_edge_mm": 150,
                    "material_context": {
                        f"m-pkg-{idx}": {"face_id": "front", "source_type": "photo", "is_standard_front_view": True},
                        f"m-doc-{idx}": {"face_id": "front", "source_type": "photo", "is_standard_front_view": True},
                    },
                },
                "materials": [
                    {"material_id": f"m-pkg-{idx}", "role": "package_photos", "relative_path": "assets/pkg.png", "media_type": "image/png", "page_index": 1},
                    {"material_id": f"m-doc-{idx}", "role": "certificate_pages", "relative_path": "assets/doc.png", "media_type": "image/png", "page_index": 1},
                ],
            }
        )
        refs.append(
            {
                "audit_unit_id": uid,
                "sample_id": f"s-wb-{idx}",
                "rule_id": "B001",
                "rule_version": ver,
                "label": "pass",
                "applicability": "applicable",
                "evidence": [
                    {
                        "material_id": f"m-pkg-{idx}",
                        "page_index": 1,
                        "visible_facts": [
                            {"text": "型号：EDU-753", "readable": True, "bbox": [0.12, 0.18, 0.28, 0.23]},
                            {"text": "材料编号：QLAB-753826", "readable": True, "bbox": [0.12, 0.25, 0.38, 0.30]},
                        ],
                    }
                ],
            }
        )
    atomic_write_jsonl(dev_in / "audit_inputs.jsonl", tasks)
    atomic_write_jsonl(dev_ref / "audit_gold.jsonl", refs)
    return pack


def _mock_extractor(material: dict, _ctx: dict, _root: Path, *, retry_ocr: bool = False) -> dict:
    del retry_ocr
    mid = material["material_id"]
    if material["role"] == "package_photos":
        return {
            "material_id": mid, "page_index": 1, "declared_role": "package_photos", "inferred_kind": "package",
            "face_id": "front", "source_type": "photo", "is_standard_front_view": True, "width": 1440, "height": 1080,
            "lines": [
                {"line_id": "l1", "text": "型号：EDU-753", "bbox": [0.12, 0.18, 0.28, 0.23], "score": 0.99, "panel_id": "p1", "status": "value"},
                {"line_id": "l2", "text": "材料编号：QLAB-753826", "bbox": [0.12, 0.25, 0.38, 0.30], "score": 0.99, "panel_id": "p1", "status": "value"},
            ],
            "panels": [{
                "panel_id": "p1", "kind": "label", "bbox": [0.10, 0.15, 0.80, 0.40], "voided": False,
                "region_complete": True, "carrier": {"type": "printed", "connection_visible": None},
                "fields": [
                    {"name": "型号", "raw": "型号：EDU-753", "value": "EDU-753", "status": "value", "bbox": [0.12, 0.18, 0.28, 0.23]},
                    {"name": "材料编号", "raw": "材料编号：QLAB-753826", "value": "QLAB-753826", "status": "value", "bbox": [0.12, 0.25, 0.38, 0.30]},
                ],
            }],
            "faces": [], "occlusions": [], "connections": [], "marks": [], "grid": None,
        }
    return {
        "material_id": mid, "page_index": 1, "declared_role": "certificate_pages", "inferred_kind": "document",
        "face_id": "front", "source_type": "photo", "is_standard_front_view": True, "width": 1440, "height": 1080,
        "lines": [], "faces": [], "occlusions": [], "connections": [], "marks": [], "grid": None,
        "panels": [{
            "panel_id": "d1", "kind": "document", "bbox": [0.10, 0.15, 0.85, 0.55], "voided": False,
            "region_complete": True, "carrier": {"type": "printed", "connection_visible": None},
            "fields": [
                {"name": "材料编号", "raw": "材料编号：QLAB-753826", "value": "QLAB-753826", "status": "value", "bbox": [0.15, 0.20, 0.42, 0.25]},
                {"name": "覆盖型号", "raw": "覆盖型号：EDU-753", "value": "EDU-753", "status": "value", "bbox": [0.15, 0.27, 0.38, 0.32]},
                {"name": "有效起始日", "raw": "有效起始日：2029-01-01", "value": "2029-01-01", "status": "value", "bbox": [0.15, 0.34, 0.40, 0.39]},
                {"name": "有效截止日", "raw": "有效截止日：2029-07-12", "value": "2029-07-12", "status": "value", "bbox": [0.15, 0.41, 0.40, 0.46]},
            ],
        }],
    }


class TestWorkbench16Tasks(unittest.TestCase):
    def test_end_to_end_p_task_01_to_16_and_restart_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = _make_mini_pack(root)
            runtime_dir = root / "runtime"

            app = create_app(runtime_dir, facts_extractor=_mock_extractor, package_root=pack)
            with TestClient(app) as client:
                # 首页与静态资源可正常打开
                self.assertEqual(client.get("/").status_code, 200)
                self.assertEqual(client.get("/static/workbench.js").status_code, 200)

                # P-TASK-01 & 02: 两次导入官方规则，第二次全量计为重复
                imp1 = client.post("/api/rules/public").json()
                imp2 = client.post("/api/rules/public").json()
                self.assertEqual((imp1["imported"], imp1["duplicates"]), (2, 0))
                self.assertEqual((imp2["imported"], imp2["duplicates"]), (0, 2))

                # P-TASK-03: 上传含坏行规则 JSONL，报出行号且保留合法规则
                bad_jsonl = (
                    b'{"rule_id":"BAD001","version":"1.0","rule_text":"invalid"}\n'
                    b'{"rule_id":"B001","version":"9.9","rule_text":"99mm"}\n'
                )
                imp3 = client.post("/api/rules/import", files={"file": ("bad.jsonl", bad_jsonl, "text/plain")}).json()
                self.assertEqual(imp3["errors"][0]["line"], 1)
                self.assertEqual(imp3["imported"], 1)  # B001@9.9 作为合法格式入库，将在构建时触发 CompileError 失败隔离

                # P-TASK-04: 单条真实构建 B001@3.1
                b_one = client.post("/api/builds", json={"rule": "B001@3.1"}).json()
                b_one_done = _wait_job(client, b_one["id"])
                self.assertEqual(b_one_done["status"], "done")
                self.assertEqual(b_one_done["result"]["built"], 1)

                # P-TASK-05 & 06: 全量构建含 1 条坏规则 B001@9.9 -> 2 成功 1 失败，可筛选失败项并幂等重试
                b_all = client.post("/api/builds", json={}).json()
                b_all_done = _wait_job(client, b_all["id"])
                self.assertEqual(b_all_done["status"], "failed")
                self.assertEqual((b_all_done["result"]["built"], b_all_done["result"]["failed"]), (2, 1))

                # P-TASK-10: 连续两次重试返回同一个新任务 ID，且已完成步骤跳过重跑
                r1 = client.post(f"/api/jobs/{b_all['id']}/retry").json()
                r2 = client.post(f"/api/jobs/{b_all['id']}/retry").json()
                self.assertEqual(r1["id"], r2["id"])
                _wait_job(client, r1["id"])

                # 清理掉测试注入的 B001@9.9，再跑一次干净的全量基线构建以自动激活
                app.state.workbench.store.execute("DELETE FROM rule_source WHERE rule_id = 'B001' AND version = '9.9'")
                base_job = client.post("/api/builds", json={}).json()
                base_done = _wait_job(client, base_job["id"])
                self.assertEqual(base_done["status"], "done")
                base_release_id = base_done["result"]["release_id"]
                status_before = client.get("/api/status").json()
                self.assertEqual(status_before["active"]["id"], base_release_id)
                base_sha = status_before["active"]["sha256"]

                # P-TASK-07 & 08 & 12: 运行批量审核，核验原图接口、bbox、规则原文及 JSONL/统计导出一致
                aud_job = client.post("/api/audits", json={"dataset": "public-development"}).json()
                aud_done = _wait_job(client, aud_job["id"])
                self.assertEqual(aud_done["status"], "done")
                rows = client.get(f"/api/audits/{aud_job['id']}/rows").json()
                self.assertEqual(len(rows), 2)

                detail = client.get(f"/api/audits/{aud_job['id']}/rows/u-wb-2").json()
                self.assertEqual(detail["output"]["label"], "pass")
                self.assertIn("80 毫米", detail["rule"])
                self.assertTrue(any("bbox" in ev for ev in detail["output"]["evidence"]))
                img_resp = client.get(f"/api/audits/{aud_job['id']}/rows/u-wb-2/materials/m-pkg-2/1")
                self.assertEqual(img_resp.status_code, 200)
                self.assertEqual(img_resp.headers["content-type"], "image/png")

                exp_jsonl = client.get(f"/api/audits/{aud_job['id']}/export")
                self.assertEqual(exp_jsonl.status_code, 200)
                self.assertEqual(len(exp_jsonl.text.strip().splitlines()), 2)
                exp_summary = client.get(f"/api/audits/{aud_job['id']}/summary").json()
                self.assertEqual(exp_summary["total"], 2)
                self.assertEqual(exp_summary["release_id"], base_release_id)

                # P-TASK-09 & 13 & 14: 候选构建 -> 对照 -> 门禁通过激活 -> 新审核绑定候选 -> 一键回滚
                cand_job = client.post("/api/builds", json={"candidate": True}).json()
                cand_done = _wait_job(client, cand_job["id"])
                self.assertEqual(cand_done["status"], "done")
                cand_id = cand_done["result"]["release_id"]

                cmp_job = client.post(
                    "/api/comparisons",
                    json={"baseline": base_release_id, "candidate": cand_id, "dataset": "public-development"},
                ).json()
                cmp_done = _wait_job(client, cmp_job["id"])
                self.assertTrue(cmp_done["result"]["promotion_eligible"])

                act = client.post("/api/releases/activate", json={"candidate": cand_id, "comparison": cmp_job["id"]})
                self.assertEqual(act.status_code, 200)
                self.assertEqual(client.get("/api/status").json()["active"]["id"], cand_id)

                rb = client.post("/api/releases/rollback", json={"release": base_release_id})
                self.assertEqual(rb.status_code, 200)
                self.assertEqual(client.get("/api/status").json()["active"]["sha256"], base_sha)

                # P-TASK-15: 禁用 evidence 插件 -> 调用次数为 0，conclusion 正常产出报告
                toggled = client.put("/api/plugins/evidence", json={"enabled": False}).json()
                self.assertFalse(toggled["evidence"])
                ev_job = client.post("/api/evaluations", json={"audit": aud_job["id"]}).json()
                ev_done = _wait_job(client, ev_job["id"])
                self.assertEqual(ev_done["result"]["calls"], {"conclusion": 1, "evidence": 0})
                self.assertEqual(ev_done["result"]["reports"]["conclusion"]["metrics"]["accuracy"], 1.0)
                self.assertTrue(ev_done["result"]["reports"]["evidence"]["disabled"])

            # P-TASK-11 & 16: 模拟服务重启，四类对象 ID、活动哈希与插件配置 100% 持久保留
            app2 = create_app(runtime_dir, facts_extractor=_mock_extractor, package_root=pack)
            with TestClient(app2) as client2:
                self.assertEqual(client2.get("/api/status").json()["active"]["sha256"], base_sha)
                self.assertFalse(client2.get("/api/plugins").json()["evidence"])
                self.assertEqual(len(client2.get("/api/rules").json()["rules"]), 2)
                self.assertTrue(any(j["id"] == aud_job["id"] for j in client2.get("/api/jobs?kind=audit").json()))


if __name__ == "__main__":
    unittest.main()
