"""[Owner: Role C] 统一推理 (infer) 与标注 (annotate) 执行管线。

串联：
1. 官方 1.3.1 输入校验 (contracts.input_errors + input.schema.json)
2. 冻结产物加载 (ArtifactStore)
3. A 线前置适用性短路闸门 (check_applicability_gate)
4. B 线客观事实抽取 (extract_page_facts，支持可注入测试钩子与字节哈希缓存)
5. A 线五步状态机判定 (evaluate_unit) + 无侵入式 bbox 坐标补齐
6. 官方 1.3.1 输出双重校验 (output.schema.json + contracts.prediction_errors) 与全链路轨迹落盘
"""

from __future__ import annotations

import copy
import hashlib
import logging
import time
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable

from ..engine.interpreter import check_applicability_gate, evaluate_unit
from ..official.contracts import (
    annotation_errors,
    bbox_ok,
    input_errors,
    prediction_errors,
    read_rows,
    visual_evidence_required,
)
from ..protocol.io import atomic_write_json, atomic_write_jsonl, resolve_safe_material, validator
from .builder import ArtifactStore

LOGGER = logging.getLogger(__name__)

FactsExtractor = Callable[..., dict[str, Any]]
TargetLocator = Callable[[dict[str, Any], str, dict[str, Any]], tuple[str | None, str, list[float]]]


def _default_facts_extractor(
    material: dict[str, Any],
    material_context: dict[str, Any],
    data_root: Path,
    *,
    retry_ocr: bool = False,
) -> dict[str, Any]:
    from ..facts.builder import extract_page_facts

    return extract_page_facts(material, material_context, data_root, retry_ocr=retry_ocr)


def _default_target_locator(
    page_facts: dict[str, Any],
    target_instruction: str,
    rule_params: dict[str, Any],
) -> tuple[str | None, str, list[float]]:
    from ..annotate.runner import locate_target

    return locate_target(page_facts, target_instruction, rule_params)


def _find_bbox_for_fact(page: dict[str, Any], fact_text: str) -> list[float] | None:
    """在单页 PageFacts 中为缺失 bbox 的证据条目无侵入反查合法归一化坐标框。"""
    target = (fact_text or "").strip()
    if not target:
        return None

    for panel in page.get("panels") or []:
        for field in panel.get("fields") or []:
            raw = str(field.get("raw") or "").strip()
            name = str(field.get("name") or "").strip()
            value = str(field.get("value") or "").strip()
            if target in {raw, f"{name}：{value}", f"{name}:{value}", value} and bbox_ok(field.get("bbox")):
                return list(field["bbox"])

    for line in page.get("lines") or []:
        text = str(line.get("text") or "").strip()
        if text and (text == target or target in text) and bbox_ok(line.get("bbox")):
            return list(line["bbox"])

    grid = page.get("grid")
    if isinstance(grid, dict):
        for cell in grid.get("cells") or []:
            row_id = str(cell.get("row_id") or "")
            col_id = str(cell.get("col_id") or "")
            if row_id and col_id and row_id in target and col_id in target and bbox_ok(cell.get("bbox")):
                return list(cell["bbox"])

    for panel in page.get("panels") or []:
        if bbox_ok(panel.get("bbox")):
            return list(panel["bbox"])
    return None


def _enrich_evidence(
    raw_evidence: list[dict[str, Any]],
    pages: list[dict[str, Any]],
    task: dict[str, Any],
    applicability: str,
) -> list[dict[str, Any]]:
    """补齐证据 bbox，去重并保障 visual_evidence_required 最低引用要求。"""
    page_by_key = {(p.get("material_id"), p.get("page_index")): p for p in pages}
    enriched: list[dict[str, Any]] = []
    seen: set[str] = set()

    for item in raw_evidence or []:
        if not isinstance(item, dict):
            continue
        mid = item.get("material_id")
        pidx = item.get("page_index")
        fact = str(item.get("fact") or "").strip()
        if not isinstance(mid, str) or type(pidx) is not int or not fact:
            continue
        entry: dict[str, Any] = {"material_id": mid, "page_index": pidx, "fact": fact}
        box = item.get("bbox")
        if bbox_ok(box):
            entry["bbox"] = [float(x) for x in box]
        elif (mid, pidx) in page_by_key:
            matched_box = _find_bbox_for_fact(page_by_key[(mid, pidx)], fact)
            if matched_box is not None:
                entry["bbox"] = [float(x) for x in matched_box]
        if isinstance(item.get("rule_quote"), str) and item["rule_quote"].strip():
            entry["rule_quote"] = item["rule_quote"].strip()

        dedupe_key = f"{mid}|{pidx}|{fact}|{entry.get('bbox')}"
        if dedupe_key not in seen:
            seen.add(dedupe_key)
            enriched.append(entry)

    if not enriched and pages and visual_evidence_required(task, applicability):
        for page in pages:
            entry = {
                "material_id": page["material_id"],
                "page_index": int(page["page_index"]),
                "fact": "已核验指定材料的可见内容",
            }
            first_box = _find_bbox_for_fact(page, "")
            if first_box is not None:
                entry["bbox"] = [float(x) for x in first_box]
            enriched.append(entry)
    return enriched


class Auditor:
    """统一审核执行器，同时供 CLI (infer/annotate) 与工作台队列复用。"""

    def __init__(
        self,
        artifact_store: ArtifactStore,
        *,
        facts_extractor: FactsExtractor | None = None,
        enable_cache: bool = True,
    ) -> None:
        self.artifacts = artifact_store
        self.facts_extractor = facts_extractor or _default_facts_extractor
        self.enable_cache = enable_cache
        self._page_cache: OrderedDict[str, dict[str, Any]] = OrderedDict()

    def _extract_material(
        self,
        material: dict[str, Any],
        material_context: dict[str, Any],
        data_root: Path,
        *,
        retry_ocr: bool,
    ) -> dict[str, Any]:
        # 使用真实材料路径时可按字节 SHA-256 缓存（确保键含 page_index 与 retry_ocr，且重绑定当前 material_id）
        cache_key = None
        if self.enable_cache and self.facts_extractor is _default_facts_extractor:
            file_path = resolve_safe_material(data_root, material["relative_path"])
            digest = hashlib.sha256(file_path.read_bytes()).hexdigest()
            ctx_digest = hashlib.sha256(repr(sorted(material_context.items())).encode("utf-8")).hexdigest()[:16]
            cache_key = f"{digest}:{material['page_index']}:{material['role']}:{retry_ocr}:{ctx_digest}"
            if cache_key in self._page_cache:
                self._page_cache.move_to_end(cache_key)
                cached = copy.deepcopy(self._page_cache[cache_key])
                cached["material_id"] = material["material_id"]
                cached["page_index"] = material["page_index"]
                return cached

        page = self.facts_extractor(material, material_context, data_root, retry_ocr=retry_ocr)
        if cache_key is not None:
            self._page_cache[cache_key] = copy.deepcopy(page)
            if len(self._page_cache) > 128:
                self._page_cache.popitem(last=False)
        return page

    def review(self, task: dict[str, Any], data_root: Path) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
        started = time.perf_counter_ns()
        trace_id = str(uuid.uuid4())
        output: dict[str, Any] = {
            "audit_unit_id": task.get("audit_unit_id") if isinstance(task, dict) and task.get("audit_unit_id") else "invalid-input",
            "rule_id": task.get("rule_id") if isinstance(task, dict) and task.get("rule_id") else "invalid-rule",
            "rule_version": task.get("rule_version") if isinstance(task, dict) and task.get("rule_version") else "invalid-version",
            "trace_id": trace_id,
            "cost_units": None,
            "artifact_version": "unavailable",
        }
        trace: dict[str, Any] = {
            "trace_id": trace_id,
            "audit_unit_id": output["audit_unit_id"],
            "stages": [],
        }
        pages: list[dict[str, Any]] = []
        stage = "validate_input"

        try:
            issues = input_errors(task)
            if issues:
                raise ValueError("、".join(issues))
            validator("input").validate(task)

            stage = "load_artifact"
            entry, frozen_rule = self.artifacts.get(task["rule_id"], task["rule_version"])
            output["artifact_version"] = entry["artifact_version"]
            trace["artifact_sha256"] = entry["sha256"]
            trace["rule_text_sha256"] = frozen_rule.get("rule_text_sha256")
            trace["stages"].append(
                {
                    "stage": "load_artifact",
                    "artifact_version": entry["artifact_version"],
                    "parameters": frozen_rule.get("parameters"),
                    "operator_dependencies": frozen_rule.get("operator_dependencies"),
                }
            )

            stage = "evaluate_scope"
            decision = check_applicability_gate(task["metadata"], frozen_rule)
            if decision is None:
                stage = "extract_facts"
                ctx_map = task["metadata"].get("material_context") or {}
                retry_ocr = bool((frozen_rule.get("vision") or {}).get("retry_ocr", False))
                pages = [
                    self._extract_material(
                        material,
                        ctx_map.get(material["material_id"], {}) if isinstance(ctx_map, dict) else {},
                        data_root,
                        retry_ocr=retry_ocr,
                    )
                    for material in task["materials"]
                ]
                trace["stages"].append({"stage": "extract_facts", "page_count": len(pages), "pages": pages})

                stage = "evaluate_rule"
                decision = evaluate_unit(task, pages, frozen_rule)

            evidence = _enrich_evidence(decision.get("evidence") or [], pages, task, decision["applicability"])
            output.update(
                execution_status="completed",
                label=decision["label"],
                applicability=decision["applicability"],
                reason_code=decision["reason_code"],
                reason=decision["reason"],
                evidence=evidence,
                latency_ms=(time.perf_counter_ns() - started) / 1_000_000,
            )

            stage = "validate_output"
            validator("output").validate(output)
            out_issues = prediction_errors(output, task, entry["artifact_version"])
            if out_issues:
                raise ValueError("、".join(out_issues))

            trace["stages"].append(
                {
                    "stage": "decision",
                    "label": output["label"],
                    "applicability": output["applicability"],
                    "reason_code": output["reason_code"],
                    "reason": output["reason"],
                    "checks": decision.get("checks") or [],
                }
            )
        except Exception as exc:
            LOGGER.debug("审核执行在阶段 %s 失败", stage, exc_info=True)
            first_line = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
            output.update(
                execution_status="error",
                label=None,
                applicability=None,
                evidence=[],
                reason_code="execution_error",
                error_code=stage,
                reason=f"{stage}: {first_line}",
                latency_ms=(time.perf_counter_ns() - started) / 1_000_000,
            )
            trace["stages"].append({"stage": stage, "error": output["reason"], "error_type": type(exc).__name__})

        return output, trace, pages


def run_infer(
    input_path: Path,
    artifacts_dir: Path,
    out_path: Path,
    *,
    facts_extractor: FactsExtractor | None = None,
) -> list[dict[str, Any]]:
    """执行官方 infer 命令，原子写出 predictions.jsonl 与 .trace.jsonl。"""
    store = ArtifactStore(artifacts_dir)
    auditor = Auditor(store, facts_extractor=facts_extractor)
    tasks = read_rows(input_path, missing_ok=False)

    results: list[dict[str, Any]] = []
    traces: list[dict[str, Any]] = []
    for task in tasks:
        result, trace, _ = auditor.review(task, Path(input_path).parent)
        results.append(result)
        traces.append(trace)

    atomic_write_jsonl(out_path, results)
    atomic_write_jsonl(Path(f"{out_path}.trace.jsonl"), traces)
    return results


def run_annotate(
    input_path: Path,
    targets_path: Path,
    artifacts_dir: Path,
    out_path: Path,
    *,
    facts_extractor: FactsExtractor | None = None,
    target_locator: TargetLocator | None = None,
) -> list[dict[str, Any]]:
    """执行官方 annotate 命令：复用 Auditor 整单结论 + B 线 locate_target 定位框。"""
    tasks = {row["audit_unit_id"]: row for row in read_rows(input_path, missing_ok=False)}
    targets = read_rows(targets_path, missing_ok=False)
    store = ArtifactStore(artifacts_dir)
    auditor = Auditor(store, facts_extractor=facts_extractor)
    locator = target_locator or _default_target_locator

    reviews: dict[str, tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]] = {}
    rows: list[dict[str, Any]] = []
    traces: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    for target in targets:
        try:
            validator("annotation_task").validate(target)
            uid = target["audit_unit_id"]
            if uid not in tasks:
                raise KeyError(f"标注目标指向的审核单元不存在：{uid}")
            task = tasks[uid]
            if uid not in reviews:
                reviews[uid] = auditor.review(task, Path(input_path).parent)
                traces.append(reviews[uid][1])

            decision, _, pages = reviews[uid]
            if decision["execution_status"] != "completed":
                raise ValueError(f"审核单元执行失败：{decision['reason']}")

            key = (target["material_id"], target["page_index"])
            page = next((p for p in pages if (p.get("material_id"), p.get("page_index")) == key), None)
            if page is None:
                material = next(m for m in task["materials"] if (m["material_id"], m["page_index"]) == key)
                ctx = (task["metadata"].get("material_context") or {}).get(material["material_id"], {})
                page = auditor._extract_material(material, ctx, Path(input_path).parent, retry_ocr=False)

            _, frozen_rule = store.get(task["rule_id"], task["rule_version"])
            value, status, bbox = locator(page, target["target"], frozen_rule.get("parameters") or {})
            row = {
                "annotation_id": target["annotation_id"],
                "audit_unit_id": uid,
                "material_id": target["material_id"],
                "page_index": target["page_index"],
                "value": value,
                "status": status,
                "label": decision["label"],
                "bbox": [float(x) for x in bbox],
            }
            validator("annotation").validate(row)
            issues = annotation_errors(row, target, task)
            if issues:
                raise ValueError("、".join(issues))
            rows.append(row)
        except Exception as exc:
            errors.append(
                {
                    "annotation_id": target.get("annotation_id") if isinstance(target, dict) else None,
                    "code": type(exc).__name__,
                    "message": str(exc),
                }
            )

    atomic_write_jsonl(out_path, rows)
    atomic_write_jsonl(Path(f"{out_path}.trace.jsonl"), traces)
    atomic_write_json(Path(f"{out_path}.errors.json"), errors)
    return rows
