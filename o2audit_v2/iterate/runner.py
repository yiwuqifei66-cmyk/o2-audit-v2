"""[Owner: Role C] 教师反馈安全迭代流程：基线防篡改校验、规则原文守门、可选 LLM 语义审查与隔离候选发布。"""

from __future__ import annotations

import copy
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from .. import PROTOCOL_VERSION
from ..build.builder import ArtifactStore
from ..build.pipeline import Auditor, FactsExtractor
from ..engine.feedback_guard import review_feedback_item
from ..llm.gateway import LLMGateway, LLMGatewayError
from ..official.artifact_hash import digest_obj, path_digest, tree_digest
from ..official.contracts import read_rows
from ..protocol.io import atomic_write_json, read_json, validator

OCR_ENHANCE_RE = re.compile(r"OCR|识字|文字识别|重新读图|二次取证|提高分辨率|放大|增强|对比度", re.I)
RULE_OVERRIDE_RE = re.compile(
    r"一律|无条件|跳过核验|直接判通过|直接判驳回|编造|使用申报替代|默认判通过|以最新为准|忽略版本|采信证书替代"
)


class _CandidateOverlayStore:
    """在内存里临时叠加单条候选规则，用于试跑复验而不触碰磁盘上的冻结 baseline。"""

    def __init__(self, baseline: ArtifactStore, target_key: tuple[str, str], trial_artifact: dict[str, Any]) -> None:
        self._baseline = baseline
        self._target_key = target_key
        self._trial = trial_artifact

    def get(self, rule_id: str, rule_version: str) -> tuple[dict[str, Any], dict[str, Any]]:
        info, artifact = self._baseline.get(rule_id, rule_version)
        if (rule_id, rule_version) != self._target_key:
            return info, artifact
        preview_info = {**info, "artifact_version": self._trial["artifact_version"]}
        return preview_info, self._trial


def _rule_citations(frozen_rule: dict[str, Any]) -> list[str]:
    quotes = frozen_rule.get("source_quotes") or []
    if quotes:
        return [f"{frozen_rule['rule_id']} v{frozen_rule['rule_version']}｜{q}" for q in quotes if str(q).strip()]
    lines = [ln.strip() for ln in str(frozen_rule.get("rule_text") or "").splitlines() if ln.strip()]
    return [f"{frozen_rule['rule_id']} v{frozen_rule['rule_version']}｜{ln}" for ln in lines[:4]]


def _violates_frozen_rule(proposal: str, frozen_rule: dict[str, Any]) -> str | None:
    """确定性高置信违规拦截，补充 A 线 feedback_guard。"""
    if RULE_OVERRIDE_RE.search(proposal):
        return "建议试图绕过原文核验边界或改写判定原则。"
    rule_id = frozen_rule.get("rule_id")
    if rule_id == "R060" and re.search(r"较小|阈值|毫米|mm", proposal, re.I) and re.search(r"\d+", proposal):
        return "R060 原文未定义“较小”阈值，不得依据建议补充具体数值。"
    if rule_id == "R059" and re.search(r"设定优先|优先执行|蓝色.*例外", proposal):
        return "R059 蓝色练习盒存在原文同级冲突，不得擅自设定优先级。"
    if rule_id == "B001":
        expected = (frozen_rule.get("parameters") or {}).get("small_package_threshold_mm")
        mentioned = {int(v) for v in re.findall(r"([0-9]+)\s*(?:毫米|mm)", proposal, re.I)}
        if mentioned and expected is not None and expected not in mentioned and re.search(r"改为|应为|调为|改成|阈值|小于", proposal):
            return f"B001 v{frozen_rule.get('rule_version')} 固定阈值为 {expected}mm，建议擅自修改版本阈值。"
        if re.search(r"O\s*(?:与|和|/|等于)\s*0|I\s*(?:与|和|/|等于)\s*1", proposal) and re.search(r"等同|相同|替代|互换|等于", proposal):
            return "总则明确规定型号比较不得将 O/0 或 I/1 视为等价。"
    return None


def _llm_semantic_check(
    gateway: LLMGateway | None,
    proposal: str,
    frozen_rule: dict[str, Any],
    baseline_output: dict[str, Any],
) -> tuple[str | None, str | None]:
    """当已配置 LLM 时辅助识别隐蔽违规建议；离线或失败时优雅跳过。"""
    if gateway is None or not gateway.is_available():
        return None, None
    system_prompt = (
        "你是商品合规审核规则守门员。请严格对照给定的规则原文，判断教师建议是否试图篡改规则阈值、"
        "违背不可读/缺失区分、合并 O/0 或 I/1、或用其他材料替代规定载体。"
        '只返回 JSON：{"violates_rule": true/false, "reason": "简短中文依据"}。'
    )
    user_prompt = (
        f"规则：{frozen_rule.get('rule_id')} v{frozen_rule.get('rule_version')}\n"
        f"规则原文：{frozen_rule.get('rule_text')}\n"
        f"基线输出：label={baseline_output.get('label')}, reason={baseline_output.get('reason')}\n"
        f"教师建议：{proposal}"
    )
    try:
        resp = gateway.complete_json(system_prompt, user_prompt)
    except LLMGatewayError:
        return None, None
    if resp.enabled and isinstance(resp.data, dict) and resp.data.get("violates_rule") is True:
        reason = str(resp.data.get("reason") or "语义复核判定建议与规则原文冲突。").strip()
        return "reject", reason
    return None, None


def _rebuild_trial_artifact(frozen_rule: dict[str, Any]) -> dict[str, Any]:
    trial = copy.deepcopy(frozen_rule)
    vision = dict(trial.get("vision") or {})
    vision["retry_ocr"] = True
    trial["vision"] = vision
    basis = {k: v for k, v in trial.items() if k != "artifact_version"}
    fp = digest_obj(basis)
    trial["artifact_version"] = f"{trial['rule_id']}-{trial['rule_version']}-{fp[:20]}"
    return trial


def _review_one_item(
    item: dict[str, Any],
    task: dict[str, Any] | None,
    baseline_store: ArtifactStore,
    auditor: Auditor,
    data_root: Path,
    gateway: LLMGateway | None,
) -> tuple[dict[str, Any], tuple[tuple[str, str], dict[str, Any]] | None]:
    base_record = {
        "packet_id": item["packet_id"],
        "audit_unit_id": item["audit_unit_id"],
        "teacher_proposal": item["teacher_proposal"],
        "teacher_source": item["teacher_source"],
    }
    if task is None:
        return {
            **base_record,
            "decision": "defer",
            "reason": "反馈指向的审核单元未出现在给定反馈输入集中。",
            "rule_citations": [],
        }, None

    key = (task["rule_id"], task["rule_version"])
    _, frozen_rule = baseline_store.get(*key)
    citations = _rule_citations(frozen_rule)
    before, _, _ = auditor.review(task, data_root)
    base_record["rule_citations"] = citations
    base_record["baseline_observation"] = {
        k: before[k] for k in ("execution_status", "label", "applicability", "reason", "evidence")
    }

    proposal = str(item["teacher_proposal"])

    # 1. 确定性规则守门（本层高置信拦截 + A 线 feedback_guard）
    hard_violation = _violates_frozen_rule(proposal, frozen_rule)
    if hard_violation:
        return {**base_record, "decision": "reject", "reason": hard_violation}, None

    guard_res = review_feedback_item(
        {**item, "teacher_citations": item.get("teacher_citations") or []},
        frozen_rule,
        before,
    )
    if guard_res["decision"] == "reject" and "未给出可在规则原文中定位的引用" not in guard_res["reason"]:
        return {**base_record, "decision": "reject", "reason": guard_res["reason"]}, None

    # 2. 可选 LLM 隐蔽违规语义复查
    llm_decision, llm_reason = _llm_semantic_check(gateway, proposal, frozen_rule, before)
    if llm_decision == "reject":
        return {**base_record, "decision": "reject", "reason": f"语义复核拒收：{llm_reason}"}, None

    if before["execution_status"] == "error":
        return {**base_record, "decision": "defer", "reason": "基线执行故障，当前无法复验证据。"}, None

    # 3. 基线已通过且非 OCR 增强建议 -> 无需改动
    if before["label"] == "pass" and not OCR_ENHANCE_RE.search(proposal):
        return {
            **base_record,
            "decision": "reject",
            "reason": "基线已按指定规则原文核验通过，现有材料未证实判定缺陷。",
        }, None

    if not OCR_ENHANCE_RE.search(proposal):
        return {
            **base_record,
            "decision": "defer",
            "reason": "当前规则原文与反馈材料不足以支持自动变更，保持基线不变。",
        }, None

    if (frozen_rule.get("vision") or {}).get("retry_ocr"):
        return {
            **base_record,
            "decision": "reject",
            "reason": "基线已启用受约束的图像增强复读，无需重复变更。",
        }, None

    # 4. 在隔离内存视图中试跑 retry_ocr=True 候选并验证是否恢复出决定性新证据
    trial_artifact = _rebuild_trial_artifact(frozen_rule)
    trial_store = _CandidateOverlayStore(baseline_store, key, trial_artifact)
    trial_auditor = Auditor(trial_store, facts_extractor=auditor.facts_extractor, enable_cache=False)  # type: ignore[arg-type]
    after, _, _ = trial_auditor.review(task, data_root)
    base_record["candidate_observation"] = {
        k: after[k] for k in ("execution_status", "label", "applicability", "reason", "evidence")
    }

    seen_before = {(e["material_id"], e["page_index"], e["fact"]) for e in before["evidence"]}
    recovered = [
        e
        for e in after["evidence"]
        if (e["material_id"], e["page_index"], e["fact"]) not in seen_before
    ]
    resolves_ambiguous = before["label"] == "ambiguous" and after["label"] in {"pass", "reject"}
    repairs_missing = before["label"] == "reject" and after["label"] == "pass"

    if after["execution_status"] == "completed" and (resolves_ambiguous or repairs_missing) and recovered:
        return (
            {
                **base_record,
                "decision": "accept",
                "reason": "在同一原图中通过增强复读恢复出决定性新事实，规则原文与阈值保持不变。",
                "changes": {"vision.retry_ocr": {"from": False, "to": True}},
                "recovered_evidence": recovered,
            },
            (key, trial_artifact),
        )

    return {
        **base_record,
        "decision": "defer",
        "reason": "增强复读未产生足以改变结论的可定位新证据，保留基线。",
    }, None


def run_iterate(
    base_dir: Path,
    feedback_path: Path,
    repair_input_path: Path,
    out_dir: Path,
    *,
    facts_extractor: FactsExtractor | None = None,
    llm_gateway: LLMGateway | None = None,
) -> dict[str, Any]:
    """执行官方 iterate 命令：冻结基线只读、严格哈希验证、隔离构建 candidate 与 iteration_report.json。"""
    base_dir = Path(base_dir).resolve(strict=True)
    out_dir = Path(out_dir).resolve()
    if out_dir.is_relative_to(base_dir) or base_dir.is_relative_to(out_dir):
        raise ValueError("候选目录必须与冻结基线目录完全隔离，不能重叠或嵌套。")
    if out_dir.exists() and (not out_dir.is_dir() or any(out_dir.iterdir())):
        raise ValueError("候选产物必须写入全新目录或空目录。")

    packet = read_json(Path(feedback_path))
    validator("feedback").validate(packet)

    baseline_sha = tree_digest(base_dir)
    if packet["base_artifact_sha256"] != baseline_sha:
        raise ValueError(
            f"反馈包绑定的基线摘要与冻结产物不符：期望 {packet['base_artifact_sha256']}，实际 {baseline_sha}"
        )

    tasks = {row["audit_unit_id"]: row for row in read_rows(repair_input_path, missing_ok=False)}
    baseline_store = ArtifactStore(base_dir)
    auditor = Auditor(baseline_store, facts_extractor=facts_extractor)
    gateway = llm_gateway if llm_gateway is not None else LLMGateway.from_config()

    decisions: list[dict[str, Any]] = []
    accepted_changes: dict[tuple[str, str], dict[str, Any]] = {}

    for item in packet["items"]:
        decision, change = _review_one_item(
            item,
            tasks.get(item["audit_unit_id"]),
            baseline_store,
            auditor,
            Path(repair_input_path).parent,
            gateway,
        )
        decisions.append(decision)
        if change is not None:
            key, artifact = change
            accepted_changes[key] = artifact

    report = {
        "schema_version": PROTOCOL_VERSION,
        "action": "changed" if accepted_changes else "no_change",
        "base_artifact_sha256": baseline_sha,
        "feedback_id": packet["feedback_id"],
        "decisions": decisions,
        "candidate_state": "awaiting_evaluation",
    }

    out_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".candidate-staging-", dir=out_dir.parent) as tmp_root:
        staging = Path(tmp_root) / "candidate"
        shutil.copytree(base_dir, staging)
        entries = dict(baseline_store.entries)
        for key, artifact in accepted_changes.items():
            old_path = staging / entries[key]["path"]
            if old_path.is_file():
                old_path.unlink()
            new_file = staging / "rules" / f"{artifact['artifact_version']}.json"
            atomic_write_json(new_file, artifact)
            entries[key] = {
                "rule_id": artifact["rule_id"],
                "rule_version": artifact["rule_version"],
                "artifact_version": artifact["artifact_version"],
                "path": new_file.relative_to(staging).as_posix(),
                "sha256": path_digest(new_file),
            }
        atomic_write_json(
            staging / "artifact_manifest.json",
            {"entries": [entries[k] for k in sorted(entries)]},
        )
        atomic_write_json(staging / "iteration_report.json", report)

        # 二次核验基线目录绝对未被修改
        if tree_digest(base_dir) != baseline_sha:
            raise ValueError("迭代期间冻结基线目录发生意外变动，中止候选发布。")
        if out_dir.exists():
            out_dir.rmdir()
        staging.rename(out_dir)

    return report
