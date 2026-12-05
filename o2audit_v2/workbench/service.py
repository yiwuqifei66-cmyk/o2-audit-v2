"""[Owner: Role C] 工作台后台异步任务引擎：串联 SQLite 持久化队列、构建发布、审核推理、隔离插件与安全版本切换。"""

from __future__ import annotations

import logging
import os
import shutil
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any

from ..build.builder import ArtifactStore, freeze_rule_artifact, parse_rules_jsonl
from ..build.pipeline import Auditor, FactsExtractor
from ..engine.compiler import CompileError, export_sop_document
from ..official.artifact_hash import digest_obj, path_digest, tree_digest
from ..official.contracts import read_rows
from ..plugins.runner import run_plugin
from ..protocol.io import atomic_write_json, atomic_write_jsonl, read_json
from ..store.db import WorkbenchStore, utc_timestamp

LOGGER = logging.getLogger(__name__)
PACK_NAME = "O2_AI商品审核官_资料包"
DEMO_AUDIT_ID = "uc6adebe94d8dd1bbe360263760a4bdd0"
PRIMARY_PLUGINS = ("conclusion", "evidence")


def _discover_package_root(runtime_root: Path) -> Path:
    env_pack = os.environ.get("O2_PACKAGE_ROOT", "").strip()
    if env_pack:
        return Path(env_pack).resolve()
    candidates = [
        runtime_root / PACK_NAME,
        Path(__file__).resolve().parents[3] / "shein-o2-audit" / "runtime" / PACK_NAME,
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate.resolve()
    return (runtime_root / PACK_NAME).resolve()


class WorkbenchService:
    """本地工作台核心服务层：负责持久化队列消费、构建/审核/评估/比较与激活回滚。"""

    def __init__(
        self,
        runtime: Path,
        *,
        facts_extractor: FactsExtractor | None = None,
        package_root: Path | None = None,
    ) -> None:
        runtime_resolved = Path(runtime).resolve()
        self.package = Path(package_root).resolve() if package_root else _discover_package_root(runtime_resolved)
        self.root = runtime_resolved / "workbench"
        self.store = WorkbenchStore(self.root / "workbench.sqlite3")
        self.facts_extractor = facts_extractor
        self.stop_event = threading.Event()
        self.wake_event = threading.Event()
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        self.store.recover_interrupted_jobs()
        self.register_public_dataset()
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._loop, daemon=True, name="o2-v2-workbench-worker")
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        self.wake_event.set()
        if self.thread is not None:
            self.thread.join(timeout=2)

    def _loop(self) -> None:
        while not self.stop_event.is_set():
            if not self.work_one():
                self.wake_event.wait(0.25)
                self.wake_event.clear()

    def work_one(self) -> bool:
        job = self.store.claim_next()
        if job is None:
            return False
        handlers = {
            "build": self._run_build_job,
            "audit": self._run_audit_job,
            "evaluate": self._run_evaluate_job,
            "compare": self._run_compare_job,
        }
        try:
            handlers[job["kind"]](job)
        except Exception as exc:
            LOGGER.exception("工作台任务 %s 执行异常", job["id"])
            self.store.finish_job(job["id"], error=f"{type(exc).__name__}: {exc}")
        return True

    def enqueue(self, kind: str, payload: dict[str, Any], steps: list[str], **options: Any) -> dict[str, Any]:
        job = self.store.enqueue(kind, payload, steps, **options)
        self.wake_event.set()
        return job

    def register_public_dataset(self) -> None:
        dev_dir = self.package / "03_公开开发集"
        tasks_file = dev_dir / "inputs" / "audit_inputs.jsonl"
        refs_file = dev_dir / "references" / "audit_gold.jsonl"
        if tasks_file.is_file():
            self.register_dataset(
                "public-development",
                "官方公开开发集",
                tasks_file,
                refs_file if refs_file.is_file() else None,
            )

    def register_dataset(
        self,
        dataset_id: str,
        name: str,
        task_path: Path,
        reference_path: Path | None = None,
    ) -> None:
        total = len(read_rows(task_path, missing_ok=False))
        self.store.execute(
            "INSERT OR IGNORE INTO datasets(id, name, task_path, reference_path, total, created) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            dataset_id,
            name,
            str(Path(task_path).resolve()),
            str(Path(reference_path).resolve()) if reference_path else None,
            total,
            utc_timestamp(),
        )

    def import_public_rules(self) -> dict[str, Any]:
        sample_dir = self.package / "04_最小对接样例"
        rules_file = sample_dir / "rules.jsonl"
        config_file = sample_dir / "config.json"
        if not rules_file.is_file() or not config_file.is_file():
            raise FileNotFoundError(f"未找到官方资料包规则文件：{rules_file}，请设置 O2_PACKAGE_ROOT")
        self.store.set_setting("build_config", read_json(config_file))
        parsed = parse_rules_jsonl(rules_file.read_text(encoding="utf-8-sig"))
        return self.store.import_rules("O2 官方规则包", parsed)

    @staticmethod
    def _rule_key(source: dict[str, Any]) -> str:
        version = source.get("version") or source.get("rule_version") or ""
        return f"{source['rule_id']}@{version}"

    def request_build(self, selection: str | None = None, *, candidate: bool = False) -> dict[str, Any]:
        if candidate and selection:
            raise ValueError("候选构建需要基于完整规则集。")
        sources = [row["source"] for row in self.store.all("SELECT source FROM rule_source ORDER BY rule_id, version")]
        if selection:
            sources = [s for s in sources if self._rule_key(s) == selection]
        if not sources:
            raise ValueError("请先导入规则后再发起构建。")
        active = self.store.get_setting("active_release")
        if candidate and not active:
            raise ValueError("请先完成一次全量基线构建并激活后再构建候选版本。")

        config = dict(self.store.get_setting("build_config", {}))
        if candidate:
            config["vision"] = {"retry_ocr": True}

        engine_dir = Path(__file__).resolve().parent.parent / "engine"
        impl_hash = digest_obj(
            {p.name: path_digest(p) for p in sorted(engine_dir.glob("*.py"))}
        )
        payload = {
            "sources": sources,
            "config": config,
            "selection": selection,
            "candidate": candidate,
            "parent": active if candidate else None,
            "implementation": impl_hash,
        }
        return self.enqueue("build", payload, [self._rule_key(s) for s in sources])

    def _build_single_step(self, source: dict[str, Any], config: dict[str, Any], release_dir: Path) -> dict[str, Any]:
        started = time.perf_counter_ns()
        artifact, fingerprint = freeze_rule_artifact(source, config)
        artifact_version = artifact["artifact_version"]
        dest = release_dir / "rules" / f"{artifact_version}.json"
        dest.parent.mkdir(parents=True, exist_ok=True)

        cached = self.store.one("SELECT * FROM artifact_cache WHERE fingerprint = ?", fingerprint)
        reused = bool(cached and Path(cached["path"]).is_file() and path_digest(Path(cached["path"])) == cached["sha256"])
        if reused:
            if not dest.exists() or path_digest(dest) != cached["sha256"]:
                shutil.copyfile(cached["path"], dest)
        else:
            atomic_write_json(dest, artifact)
            self.store.execute(
                "INSERT INTO artifact_cache(fingerprint, sha256, path) VALUES (?, ?, ?) "
                "ON CONFLICT(fingerprint) DO UPDATE SET sha256 = excluded.sha256, path = excluded.path",
                fingerprint,
                path_digest(dest),
                str(dest.resolve()),
            )

        if artifact["rule_id"] == "B001":
            atomic_write_json(
                release_dir / f"B001-{artifact['rule_version']}-SOP-and-policy.json",
                export_sop_document(artifact),
            )

        entry = {
            "rule_id": artifact["rule_id"],
            "rule_version": artifact["rule_version"],
            "artifact_version": artifact_version,
            "path": dest.relative_to(release_dir).as_posix(),
            "sha256": path_digest(dest),
        }
        return {
            "entry": entry,
            "build_kind": "reused" if reused else "built",
            "duration_ms": (time.perf_counter_ns() - started) / 1_000_000,
            "rule_text_sha256": artifact.get("rule_text_sha256"),
        }

    def _run_build_job(self, job: dict[str, Any]) -> None:
        job_id, payload = job["id"], job["payload"]
        release_dir = self.root / "releases" / job_id
        release_dir.mkdir(parents=True, exist_ok=True)
        sources_by_key = {self._rule_key(s): s for s in payload["sources"]}

        for step in self.store.steps(job_id):
            if self.stop_event.is_set():
                return
            skey = step["key"]
            if step["status"] == "done" and step.get("data"):
                entry_path = step["data"]["entry"]["path"]
                dest = release_dir / entry_path
                if dest.is_file() and path_digest(dest) == step["data"]["entry"]["sha256"]:
                    continue
                # 若是重试任务继承的前次 done 步骤，把原产物复制到新 release 目录并校验哈希
                cached = self.store.one(
                    "SELECT path, sha256 FROM artifact_cache WHERE sha256 = ?",
                    step["data"]["entry"]["sha256"],
                )
                if cached and Path(cached["path"]).is_file() and path_digest(Path(cached["path"])) == cached["sha256"]:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(cached["path"], dest)
                    continue

            try:
                result = self._build_single_step(sources_by_key[skey], payload["config"], release_dir)
                self.store.record_step(job_id, skey, data=result)
            except (CompileError, OSError, KeyError, TypeError, ValueError) as exc:
                self.store.record_step(job_id, skey, error=f"build_error: {exc}")

        final_steps = self.store.steps(job_id)
        entries = [s["data"]["entry"] for s in final_steps if s["status"] == "done" and s.get("data")]
        failures = [s for s in final_steps if s["status"] == "error"]
        advanced = [s for s in final_steps if s["key"].startswith("R")]
        atomic_write_json(release_dir / "artifact_manifest.json", {"entries": entries})

        report = {
            "built": len(entries),
            "failed": len(failures),
            "reused": sum(1 for s in final_steps if s["status"] == "done" and s["data"].get("build_kind") == "reused"),
            "release_id": job_id if entries else None,
            "advanced": {
                "total": len(advanced),
                "done": sum(1 for s in advanced if s["status"] == "done"),
                "error": sum(1 for s in advanced if s["status"] == "error"),
            },
        }
        if entries:
            self.store.add_release(
                job_id,
                release_dir,
                tree_digest(release_dir),
                candidate=bool(payload["candidate"]),
                parent=payload.get("parent"),
            )
            if not failures and not payload.get("selection") and not payload.get("candidate"):
                self.store.change_active(job_id, "initial", only_if_empty=True)

        self.store.finish_job(
            job_id,
            result=report,
            error="部分规则构建失败，已保留可用产物与失败明细。" if failures else None,
        )

    def _dataset(self, dataset_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        entry = self.store.one("SELECT * FROM datasets WHERE id = ?", dataset_id)
        if entry is None:
            raise ValueError(f"未找到指定数据集：{dataset_id}")
        return entry, read_rows(Path(entry["task_path"]), missing_ok=False)

    def _release(self, release_id: str | None) -> dict[str, Any]:
        entry = self.store.one("SELECT * FROM releases WHERE id = ?", release_id) if release_id else None
        if entry is None:
            raise ValueError("请先构建可用的规则产物。")
        return entry

    def request_audit(self, dataset_id: str, selection: str | None = None, release_id: str | None = None) -> dict[str, Any]:
        dataset, rows = self._dataset(dataset_id)
        release = self._release(release_id or self.store.get_setting("active_release"))
        if selection:
            rows = [r for r in rows if r["audit_unit_id"] == selection]
        if not rows:
            raise ValueError("所选审核任务不存在。")
        payload = {"dataset": dataset["id"], "release": release["id"], "selection": selection}
        return self.enqueue("audit", payload, [r["audit_unit_id"] for r in rows])

    def _run_audit_job(self, job: dict[str, Any]) -> None:
        job_id, payload = job["id"], job["payload"]
        dataset, rows = self._dataset(payload["dataset"])
        release = self._release(payload["release"])
        auditor = Auditor(ArtifactStore(Path(release["path"])), facts_extractor=self.facts_extractor)
        tasks_by_id = {t["audit_unit_id"]: t for t in rows}
        data_root = Path(dataset["task_path"]).parent

        for step in self.store.steps(job_id):
            if self.stop_event.is_set():
                return
            if step["status"] == "done":
                continue
            output, trace, _ = auditor.review(tasks_by_id[step["key"]], data_root)
            err = output["reason"] if output["execution_status"] == "error" else None
            self.store.record_step(job_id, step["key"], data={"output": output, "trace": trace}, error=err)

        final_steps = self.store.steps(job_id)
        out_dir = self.root / "audit" / job_id
        pred_file = out_dir / "predictions.jsonl"
        atomic_write_jsonl(pred_file, (s["data"]["output"] for s in final_steps if s.get("data")))
        atomic_write_jsonl(out_dir / "trace.jsonl", (s["data"]["trace"] for s in final_steps if s.get("data")))
        counts = Counter((s["data"]["output"]["label"] or "error") for s in final_steps if s.get("data"))
        self.store.finish_job(
            job_id,
            result={
                "counts": dict(counts),
                "total": len(final_steps),
                "release_id": release["id"],
                "export": str(pred_file),
            },
        )

    def request_retry(self, job_id: str) -> dict[str, Any]:
        job = self.store.job(job_id)
        if job is None:
            raise ValueError("未找到原任务。")
        steps = self.store.steps(job_id)
        if not any(s["status"] == "error" for s in steps):
            raise ValueError("该任务没有需要重试的失败步骤。")
        return self.enqueue(
            job["kind"],
            job["payload"],
            [s["key"] for s in steps],
            retry_of=job_id,
            previous_steps=steps,
        )

    def request_evaluate(self, audit_id: str) -> dict[str, Any]:
        audit = self.store.job(audit_id)
        if audit is None or audit["kind"] != "audit" or audit["status"] != "done":
            raise ValueError("请选择已完成的审核批次进行评估。")
        states = self.store.get_setting("plugins", {p: True for p in PRIMARY_PLUGINS})
        return self.enqueue("evaluate", {"audit": audit_id, "plugins": states}, list(PRIMARY_PLUGINS))

    def _run_evaluate_job(self, job: dict[str, Any]) -> None:
        job_id, payload = job["id"], job["payload"]
        audit = self.store.job(payload["audit"])
        if audit is None:
            raise ValueError("关联审核任务不存在。")
        dataset, tasks = self._dataset(audit["payload"]["dataset"])
        outputs = [s["data"]["output"] for s in self.store.steps(audit["id"]) if s.get("data")]
        ids = {row["audit_unit_id"] for row in outputs}
        refs = read_rows(Path(dataset["reference_path"])) if dataset.get("reference_path") else []
        selected_refs = [r for r in refs if r["audit_unit_id"] in ids]
        selected_tasks = [t for t in tasks if t["audit_unit_id"] in ids]
        data_root = str(Path(dataset["task_path"]).parent)

        calls: dict[str, int] = {}
        reports: dict[str, Any] = {}
        for step in self.store.steps(job_id):
            plugin = step["key"]
            enabled = bool(payload["plugins"].get(plugin, False))
            calls[plugin] = int(enabled)
            if step["status"] == "done" and step.get("data"):
                reports[plugin] = step["data"]
                continue
            report = run_plugin(
                plugin,
                selected_tasks,
                outputs,
                selected_refs,
                context={"data_root": data_root},
                enabled=enabled,
            )
            reports[plugin] = report
            self.store.record_step(job_id, plugin, data=report)

        self.store.finish_job(job_id, result={"reports": reports, "calls": calls})

    def request_comparison(self, baseline_id: str, candidate_id: str, dataset_id: str) -> dict[str, Any]:
        if baseline_id == candidate_id:
            raise ValueError("请选择两个不同的构建产物进行比较。")
        old = self._release(baseline_id)
        new = self._release(candidate_id)
        if not new["candidate"] or new["parent"] != old["id"]:
            raise ValueError("候选版本必须由指定基线版本衍生生成。")
        dataset, _ = self._dataset(dataset_id)
        if not dataset.get("reference_path"):
            raise ValueError("版本对照需要带有参考标签的公开数据集。")
        return self.enqueue(
            "compare",
            {"baseline": baseline_id, "candidate": candidate_id, "dataset": dataset_id},
            ["baseline", "candidate", "gate"],
        )

    def _run_compare_job(self, job: dict[str, Any]) -> None:
        job_id, payload = job["id"], job["payload"]
        dataset, tasks = self._dataset(payload["dataset"])
        refs = read_rows(Path(dataset["reference_path"]), missing_ok=False)
        tasks = sorted(tasks, key=lambda r: (r["rule_id"], r["audit_unit_id"]))
        if len(tasks) < 2:
            raise ValueError("版本对照至少需要 2 个审核单元以划分反馈/保护对照子集。")
        data_root = Path(dataset["task_path"]).parent

        for step in self.store.steps(job_id):
            if self.stop_event.is_set():
                return
            key = step["key"]
            if key == "gate" or step["status"] == "done":
                continue
            rel = self._release(payload[key])
            art_store = ArtifactStore(Path(rel["path"]))
            auditor = Auditor(art_store, facts_extractor=self.facts_extractor)
            outcomes = [auditor.review(t, data_root)[0] for t in tasks]
            versions = {f"{rid}@{ver}": e["artifact_version"] for (rid, ver), e in art_store.entries.items()}
            self.store.record_step(job_id, key, data={"outputs": outcomes, "versions": versions})

        step_data = {s["key"]: s["data"] for s in self.store.steps(job_id)}
        groups = {"repair": tasks[::2], "protected": tasks[1::2]}
        group_ids = {k: {item["audit_unit_id"] for item in subset} for k, subset in groups.items()}
        group_refs = {k: [r for r in refs if r["audit_unit_id"] in ids] for k, ids in group_ids.items()}
        grouped_preds = {
            f"{ver}_{subset}": [row for row in step_data[ver]["outputs"] if row["audit_unit_id"] in ids]
            for ver in ("baseline", "candidate")
            for subset, ids in group_ids.items()
        }
        versions_map = {k: step_data[k]["versions"] for k in ("baseline", "candidate")}

        gate_rep = run_plugin(
            "gate",
            groups["repair"],
            [],
            group_refs["repair"],
            context={
                "protected": {"inputs": groups["protected"], "references": group_refs["protected"]},
                "predictions": grouped_preds,
                "versions": versions_map,
                "purpose": "local_public_gate",
            },
        )
        cmp_rep = run_plugin(
            "compare",
            tasks,
            step_data["candidate"]["outputs"],
            refs,
            context={"baseline_outputs": step_data["baseline"]["outputs"], "versions": versions_map},
        )
        all_errors = gate_rep["errors"] + cmp_rep["errors"]
        result = {
            "comparison": cmp_rep["metrics"],
            "promotion_eligible": bool(gate_rep["metrics"].get("promotion_eligible")) and not all_errors,
            "dataset": dataset["name"],
            "evaluation_scope": "local_public",
            "baseline": payload["baseline"],
            "candidate": payload["candidate"],
            "errors": all_errors,
        }
        self.store.record_step(job_id, "gate", data=gate_rep)
        self.store.finish_job(job_id, result=result, error="比较插件执行异常" if all_errors else None)

    def activate(self, candidate_id: str, comparison_id: str) -> None:
        release = self._release(candidate_id)
        comp = self.store.job(comparison_id)
        result = (comp or {}).get("result") or {}
        if (
            not release["candidate"]
            or not result.get("promotion_eligible")
            or result.get("candidate") != candidate_id
            or not release.get("parent")
        ):
            raise ValueError("该候选版本未通过晋升门禁，禁止激活。")
        if tree_digest(Path(release["path"])) != release["sha256"]:
            raise ValueError("候选产物目录哈希已变化，禁止激活。")
        self.store.change_active(
            candidate_id,
            "activate",
            report_id=comparison_id,
            expected_previous=release["parent"],
        )

    def rollback(self, target_id: str) -> None:
        release = self._release(target_id)
        if not self.store.has_been_active(target_id):
            raise ValueError("仅允许回滚至曾经激活过的历史产物版本。")
        if tree_digest(Path(release["path"])) != release["sha256"]:
            raise ValueError("历史产物目录哈希已变化，无法安全回滚。")
        self.store.change_active(target_id, "rollback")
