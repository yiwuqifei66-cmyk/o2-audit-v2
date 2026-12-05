"""[Owner: Role C] 子进程只读隔离评估插件运行器与四大内置插件（conclusion / evidence / compare / gate）。

覆盖官方验收点：
- L-FUNC-01..09：常规指标、全不确定、全缺失、重复非法、执行错误、非法标签、错版本、额外单元、空集 null
- L-FUNC-10..12：证据引用合法性 (reference_valid) 与语义内容核验 (grounded) 严格分离
- L-FUNC-13..15：插件崩溃隔离、超时强杀 (plugin_timeout)、禁用插件零调用
- L-FUNC-16：版本对比（repaired / new_errors / unchanged，不混算规则版本）
- L-STRUCT-01..04：O2_PLUGIN_MANIFEST 扩展零改主流程、版本元数据入报告、输入快照防篡改、标签进程隔离
"""

from __future__ import annotations

import importlib
import json
import os
import re
import subprocess
import sys
import unicodedata
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any

from .. import PROTOCOL_VERSION
from ..official.artifact_hash import digest_obj
from ..official.contracts import bbox_ok, iou, nonempty, read_rows
from ..official.quality import gate as official_gate
from ..official.quality import metric as official_metric
from ..protocol.io import atomic_write_json, json_string, read_json

BUILTINS: dict[str, dict[str, str]] = {
    "conclusion": {"entrypoint": "o2audit_v2.plugins.runner:conclusion", "version": "1.0.0"},
    "evidence": {"entrypoint": "o2audit_v2.plugins.runner:evidence", "version": "1.0.0"},
    "compare": {"entrypoint": "o2audit_v2.plugins.runner:compare", "version": "1.0.0"},
    "gate": {"entrypoint": "o2audit_v2.plugins.runner:compare_for_promotion", "version": "1.0.0"},
}


def plugin_registry() -> dict[str, dict[str, str]]:
    """合并内置插件与外部 O2_PLUGIN_MANIFEST 注册表，支持零修改主流程扩展插件（L-STRUCT-01）。"""
    manifest_path = os.environ.get("O2_PLUGIN_MANIFEST", "").strip()
    extra = read_json(Path(manifest_path)) if manifest_path else {}
    return {**BUILTINS, **extra}


def _norm_text(text: str) -> str:
    cleaned = unicodedata.normalize("NFKC", text).strip()
    return re.sub(r"(?<=\d)\s+(?=(?:kg|g|mm|cm|mL|L|%)(?:\s|$))", "", cleaned)


def conclusion(inputs: list[dict], outputs: list[dict], references: list[dict], context: dict) -> dict[str, Any]:
    """结论质量评估插件（复用官方 quality.metric，覆盖 L-FUNC-01..09）。"""
    details = official_metric(references, outputs, inputs, context.get("artifact_versions"))
    correct_ids = set(details.pop("correct_ids"))
    outcomes = details.pop("outcomes")
    issues = details.pop("issues")
    diagnostics = [
        {
            "audit_unit_id": uid,
            "outcome": outcome,
            "correct": uid in correct_ids,
            "issues": issues.get(uid, []),
        }
        for uid, outcome in outcomes.items()
    ]
    if not details["all"]:
        diagnostics.append({"code": "empty_evaluation", "message": "评估集合为空，核心指标无定义（null）。"})
    return {"metrics": details, "diagnostics": diagnostics, "errors": []}


def _collect_reference_facts(reference: dict[str, Any], material: dict[str, Any]) -> list[dict[str, Any]]:
    facts: list[dict[str, Any]] = []
    for entry in reference.get("evidence") or []:
        if not isinstance(entry, dict):
            continue
        if entry.get("material_id") == material["material_id"] and entry.get("page_index") == material["page_index"]:
            for vf in entry.get("visible_facts") or []:
                if isinstance(vf, dict):
                    facts.append(vf)
            if isinstance(entry.get("fact"), str):
                facts.append({"text": entry["fact"], "bbox": entry.get("bbox"), "readable": True})
    return facts


def _check_semantic_support(claim: dict[str, Any], observations: list[dict[str, Any]]) -> tuple[bool | None, str]:
    if not observations:
        return None, "no_semantic_observation"
    claim_text = _norm_text(claim["fact"])
    for obs in observations:
        content = obs.get("text") if isinstance(obs, dict) else None
        if not isinstance(content, str) or not content.strip() or obs.get("readable") is False:
            continue
        if _norm_text(content) != claim_text:
            continue
        if "bbox" in claim:
            obs_box = obs.get("bbox")
            if not bbox_ok(obs_box) or iou(claim["bbox"], obs_box) < 0.5:
                continue
        return True, "matched_visible_fact"
    return False, "claim_not_supported"


def _observations_from_page_facts(page_facts: dict[str, Any]) -> list[dict[str, Any]]:
    observations: list[dict[str, Any]] = []
    for line in page_facts.get("lines") or []:
        if line.get("status") != "unreadable" and isinstance(line.get("text"), str):
            observations.append({"text": line["text"], "bbox": line.get("bbox"), "readable": True})
    for panel in page_facts.get("panels") or []:
        for field in panel.get("fields") or []:
            if field.get("status") == "value" and isinstance(field.get("raw"), str):
                observations.append({"text": field["raw"], "bbox": field.get("bbox"), "readable": True})
    grid = page_facts.get("grid")
    if isinstance(grid, dict):
        state_cn = {"present": "有记录", "absent": "无记录", "unreadable": "格子不可辨认"}
        for cell in grid.get("cells") or []:
            row_id, col_id, state = cell.get("row_id"), cell.get("col_id"), cell.get("state")
            if row_id and col_id and state in state_cn:
                observations.append(
                    {
                        "text": f"组件 {row_id} 与型号 {col_id}：{state_cn[state]}",
                        "bbox": cell.get("bbox"),
                        "readable": True,
                    }
                )
    return observations


def evidence(inputs: list[dict], outputs: list[dict], references: list[dict], context: dict) -> dict[str, Any]:
    """证据引用与语义支持评估插件（严格分离 reference_valid 与 grounded，覆盖 L-FUNC-10..12）。"""
    tasks_by_id = {task["audit_unit_id"]: task for task in inputs if isinstance(task, dict) and "audit_unit_id" in task}
    refs_by_id = {ref["audit_unit_id"]: ref for ref in references if isinstance(ref, dict) and "audit_unit_id" in ref}
    counts: Counter[str] = Counter()
    diagnostics: list[dict[str, Any]] = []
    page_cache: dict[tuple[str, int], list[dict[str, Any]]] = {}

    for output in outputs:
        if not isinstance(output, dict):
            continue
        uid = output.get("audit_unit_id")
        task = tasks_by_id.get(uid)
        materials = {
            (m["material_id"], m["page_index"]): m
            for m in (task or {}).get("materials", [])
            if isinstance(m, dict)
        }
        for idx, claim in enumerate(output.get("evidence") or []):
            if not isinstance(claim, dict):
                counts["invalid"] += 1
                diagnostics.append(
                    {
                        "audit_unit_id": uid,
                        "index": idx,
                        "reference_valid": False,
                        "grounded": False,
                        "issues": ["invalid_evidence_fields"],
                    }
                )
                continue

            issues: list[str] = []
            mid = claim.get("material_id")
            pidx = claim.get("page_index")
            material = materials.get((mid, pidx)) if isinstance(mid, str) and type(pidx) is int else None
            if material is None:
                issues.append("evidence_material_page_not_in_input")
            if "bbox" in claim and not bbox_ok(claim["bbox"]):
                issues.append("invalid_bbox")
            if not nonempty(claim.get("fact")):
                issues.append("blank_evidence_fact")

            reference_valid = not issues
            grounded: bool | None = False

            if reference_valid and material is not None:
                counts["valid"] += 1
                ref_obs = _collect_reference_facts(refs_by_id.get(uid, {}), material)
                grounded, status = _check_semantic_support(claim, ref_obs)

                # 若 references 未提供该页事实且传入了 data_root，尝试只读调用 B 线抽图核验
                if grounded is None and context.get("data_root"):
                    mat_key = (material["material_id"], material["page_index"])
                    if mat_key not in page_cache:
                        try:
                            from ..facts.builder import extract_page_facts

                            ctx_map = ((task or {}).get("metadata") or {}).get("material_context") or {}
                            pf = extract_page_facts(
                                material,
                                ctx_map.get(material["material_id"], {}),
                                Path(context["data_root"]),
                            )
                            page_cache[mat_key] = _observations_from_page_facts(pf)
                        except (NotImplementedError, OSError, ValueError, ImportError):
                            page_cache[mat_key] = []
                    if page_cache[mat_key]:
                        grounded, status = _check_semantic_support(claim, page_cache[mat_key])

                issues.append(status)
                if grounded is True:
                    counts["supported"] += 1
                elif grounded is False:
                    counts["unsupported"] += 1
                else:
                    counts["undetermined"] += 1
            else:
                counts["invalid"] += 1

            diagnostics.append(
                {
                    "audit_unit_id": uid,
                    "index": idx,
                    "reference_valid": reference_valid,
                    "grounded": grounded,
                    "issues": issues,
                }
            )

    metrics: dict[str, Any] = {k: counts[k] for k in ("valid", "invalid", "supported", "unsupported", "undetermined")}
    total = metrics["valid"] + metrics["invalid"]
    checked = metrics["supported"] + metrics["unsupported"]
    metrics["reference_valid_rate"] = metrics["valid"] / total if total else None
    metrics["grounded_rate"] = metrics["supported"] / checked if checked else None
    return {"metrics": metrics, "diagnostics": diagnostics, "errors": []}


def comparison_report(
    inputs: list[dict],
    baseline_outputs: list[dict],
    candidate_outputs: list[dict],
    references: list[dict],
    versions: dict[str, dict[str, str]] | None = None,
) -> dict[str, Any]:
    """按官方联合正确口径对比基线与候选输出（不混算规则版本，覆盖 L-FUNC-16）。"""
    old = official_metric(references, baseline_outputs, inputs, (versions or {}).get("baseline"))
    new = official_metric(references, candidate_outputs, inputs, (versions or {}).get("candidate"))
    old_ok = set(old["correct_ids"])
    new_ok = set(new["correct_ids"])
    repaired = sorted(new_ok - old_ok)
    new_errors = sorted(old_ok - new_ok)
    unchanged = sorted(set(old["outcomes"]) - set(repaired) - set(new_errors))
    return {
        "repaired": repaired,
        "new_errors": new_errors,
        "unchanged": unchanged,
        "repaired_count": len(repaired),
        "new_errors_count": len(new_errors),
        "unchanged_count": len(unchanged),
        "baseline_quality": old["quality"],
        "candidate_quality": new["quality"],
    }


def compare(inputs: list[dict], outputs: list[dict], references: list[dict], context: dict) -> dict[str, Any]:
    baseline_outputs = context.get("baseline_outputs") or []
    diff = comparison_report(inputs, baseline_outputs, outputs, references, context.get("versions"))
    return {"metrics": diff, "diagnostics": [], "errors": []}


def compare_for_promotion(inputs: list[dict], outputs: list[dict], references: list[dict], context: dict) -> dict[str, Any]:
    del outputs
    protected = context["protected"]
    result = official_gate(
        references,
        inputs,
        protected["references"],
        protected["inputs"],
        context["predictions"],
        context.get("versions"),
    )
    return {"metrics": result, "diagnostics": [], "errors": []}


def _empty_report(plugin_id: str, plugin_version: str, *, error: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "plugin_id": plugin_id,
        "plugin_version": plugin_version,
        "input_schema_version": PROTOCOL_VERSION,
        "metrics": {},
        "diagnostics": [],
        "errors": [error] if error else [],
    }


def run_plugin(
    plugin_id: str,
    inputs: list[dict],
    outputs: list[dict],
    references: list[dict],
    *,
    context: dict[str, Any] | None = None,
    timeout: float | None = None,
    enabled: bool = True,
) -> dict[str, Any]:
    """在独立隔离只读子进程中运行单个评估插件，保证超时/崩溃/篡改零扩散。"""
    spec = plugin_registry().get(plugin_id)
    if spec is None:
        return _empty_report(plugin_id, "unregistered", error={"code": "unknown_plugin", "message": f"未注册插件：{plugin_id}"})

    version = str(spec.get("version") or "0.0.0")
    if not enabled:
        report = _empty_report(plugin_id, version)
        report["disabled"] = True
        return report

    report = _empty_report(plugin_id, version)
    arguments = {
        "inputs": inputs,
        "outputs": outputs,
        "references": references,
        "context": {"schema_version": PROTOCOL_VERSION, "purpose": "evaluation", **(context or {})},
    }
    payload = {"entrypoint": spec["entrypoint"], "arguments": arguments}
    limit = float(timeout) if timeout is not None else float(os.environ.get("O2_PLUGIN_TIMEOUT", "120"))

    try:
        proc = subprocess.run(
            [sys.executable, "-m", "o2audit_v2.plugins.runner"],
            input=json_string(payload),
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=limit,
            check=True,
            env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"},
        )
        result = json.loads(proc.stdout)
        if not isinstance(result, dict):
            raise ValueError("插件返回值必须为 JSON 对象")
        if not isinstance(result.get("metrics"), dict) or not all(
            isinstance(result.get(k), list) for k in ("diagnostics", "errors")
        ):
            raise ValueError("插件输出缺少合法的 metrics / diagnostics / errors 字段")
        json_string(result)
    except subprocess.TimeoutExpired:
        report["errors"].append({"code": "plugin_timeout", "message": f"插件运行超时（>{limit:g}s）"})
    except subprocess.CalledProcessError as exc:
        tail = (exc.stderr or "").strip().splitlines()
        msg = tail[-1][:500] if tail else "插件子进程异常退出"
        report["errors"].append({"code": "plugin_crash", "message": msg})
    except (ValueError, TypeError, OSError) as exc:
        report["errors"].append({"code": "plugin_invalid_output", "message": str(exc)})
    else:
        for key in ("metrics", "diagnostics", "errors"):
            report[key] = result[key]
    return report


def evaluate_cli(plugin_id: str, inputs: Path, outputs: Path, references: Path, out: Path) -> dict[str, Any]:
    """官方 evaluate CLI 入口：读取只读输入文件，在隔离进程运行插件并原子落盘报告。"""
    report = run_plugin(
        plugin_id,
        read_rows(inputs, missing_ok=False),
        read_rows(outputs, missing_ok=True),
        read_rows(references, missing_ok=False),
        context={"data_root": str(Path(inputs).resolve().parent)},
    )
    atomic_write_json(out, report)
    return report


def _worker() -> None:
    payload = json.load(sys.stdin)
    module_name, func_name = payload["entrypoint"].split(":", 1)
    arguments = payload["arguments"]
    before_digest = digest_obj(arguments)
    with redirect_stdout(sys.stderr):
        callback = getattr(importlib.import_module(module_name), func_name)
        result = callback(**arguments)
    if digest_obj(arguments) != before_digest:
        result = {
            "metrics": {},
            "diagnostics": [],
            "errors": [{"code": "plugin_input_mutation", "message": "插件擅自修改了只读输入副本"}],
        }
    sys.stdout.write(json_string(result))


if __name__ == "__main__":
    _worker()
