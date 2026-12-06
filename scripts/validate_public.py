"""公开开发集反向验证（开发期专用，绝不进入 build/infer 路径）。

把 `03_公开开发集/references/audit_gold.jsonl` 的 visible_facts 转成 A 的 facts 结构，
喂给已有 spec，比对公开标签，用来暴露“spec 理解错原文 / 字段名猜错”的问题。

用法（仓库根目录）：
    python scripts/validate_public.py            # 汇总
    python scripts/validate_public.py --verbose  # 逐条打印不一致
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _package_root() -> pathlib.Path:
    """官方资料包根目录：优先 O2_PACKAGE_ROOT，退回仓库同级默认布局。"""
    env = os.environ.get("O2_PACKAGE_ROOT", "").strip()
    if env:
        return pathlib.Path(env)
    return ROOT.parents[1] / "O2_AI商品审核官_资料包"


DATA = _package_root() / "03_公开开发集"
RULES_JSONL = _package_root() / "04_最小对接样例" / "rules.jsonl"

sys.path.insert(0, str(ROOT))

from o2audit_v2.engine import compiler, interpreter  # noqa: E402

SPECS = ROOT / "o2audit_v2" / "rules" / "specs"
SPLIT = re.compile(r"[:：]")


def load_rows(path: pathlib.Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_rule_texts() -> dict[str, str]:
    texts = {}
    for row in load_rows(RULES_JSONL):
        texts[f"{row['rule_id']}@{row['version']}"] = row.get("rule_text") or ""
    return texts


def split_field(text: str) -> tuple[str, str]:
    match = SPLIT.search(text)
    if not match:
        return "", text
    return text[: match.start()].strip(), text[match.end():].strip()


def pages_from(task: dict, gold: dict) -> list[dict]:
    ctx = (task.get("metadata") or {}).get("material_context") or {}
    shown = {e["material_id"]: e for e in gold.get("evidence") or []}
    pages = []
    for material in task.get("materials") or []:
        mid = material["material_id"]
        evidence = shown.get(mid) or {}
        info = ctx.get(mid) or {}
        role = material.get("role") or ""
        kind = "document" if "cert" in role else "package"
        lines, fields = [], []
        for fact in evidence.get("visible_facts") or []:
            text = fact.get("text") or ""
            status = "value" if fact.get("readable") else "unreadable"
            bbox = fact.get("bbox") or [0.0, 0.0, 1.0, 1.0]
            lines.append({"line_id": f"l{len(lines) + 1}", "text": text, "bbox": bbox, "status": status})
            name, value = split_field(text)
            if name:
                fields.append({
                    "name": name,
                    "raw": text,
                    "value": None if status == "unreadable" else value,
                    "status": status,
                    "bbox": bbox,
                })
        panel = {
            "panel_id": f"{mid}-main",
            "kind": "document" if kind == "document" else "label",
            "bbox": [0.05, 0.1, 0.95, 0.9],
            "voided": False,
            "region_complete": True,
            "fields": fields,
            "carrier": {"type": "printed", "connection_visible": None},
        }
        pages.append({
            "material_id": mid,
            "page_index": material.get("page_index", 1),
            "declared_role": role,
            "inferred_kind": kind,
            "face_id": info.get("face_id"),
            "source_type": info.get("source_type") or "photo",
            "is_standard_front_view": info.get("is_standard_front_view"),
            "width": 1440,
            "height": 1080,
            "lines": lines,
            "panels": [panel],
            "faces": [],
            "occlusions": [],
            "connections": [],
            "marks": [],
            "grid": None,
        })
    return pages


def run_unit(task: dict, gold: dict, texts: dict[str, str]) -> dict:
    rid, ver = gold["rule_id"], gold["rule_version"]
    if not (SPECS / f"{rid}@{ver}.json").is_file():
        return {"ok": False, "skipped": "无 spec"}
    try:
        frozen = compiler.compile_rule(
            {"rule_id": rid, "rule_version": ver, "rule_text": texts.get(f"{rid}@{ver}") or rid},
            {"artifact_version": "public-dev"},
        )
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "skipped": f"编译失败 {exc}"}
    try:
        result = interpreter.evaluate_unit(task, pages_from(task, gold), frozen)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "skipped": f"运行异常 {type(exc).__name__}: {exc}"}
    return {
        "ok": True,
        "label": result.get("label"),
        "applicability": result.get("applicability"),
        "reason_code": result.get("reason_code"),
        "reason": result.get("reason"),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    texts = load_rule_texts()
    tasks = {t["audit_unit_id"]: t for t in load_rows(DATA / "inputs" / "audit_inputs.jsonl")}
    golds = load_rows(DATA / "references" / "audit_gold.jsonl")

    total = hit = skipped = 0
    by_rule: dict[str, list[int]] = {}
    misses = []
    for gold in golds:
        task = tasks.get(gold["audit_unit_id"])
        if task is None:
            continue
        total += 1
        outcome = run_unit(task, gold, texts)
        bucket = by_rule.setdefault(f"{gold['rule_id']}@{gold['rule_version']}", [0, 0])
        bucket[1] += 1
        if not outcome["ok"]:
            skipped += 1
            misses.append((gold, outcome, outcome["skipped"]))
            continue
        if outcome["label"] == gold["label"] and outcome["applicability"] == gold["applicability"]:
            hit += 1
            bucket[0] += 1
        else:
            misses.append((gold, outcome, ""))

    print(f"unit total={total} exact={hit} mismatch={total - hit} skipped={skipped}")
    for key, (ok, n) in sorted(by_rule.items()):
        print(f"  {key:<12} {ok}/{n}")
    print()
    for gold, outcome, note in misses:
        if not args.verbose and note:
            continue
        print(f"- {gold['audit_unit_id'][:10]} {gold['rule_id']}@{gold['rule_version']} "
              f"expect {gold['label']}/{gold['applicability']} got "
              f"{outcome.get('label')}/{outcome.get('applicability')} "
              f"[{outcome.get('reason_code')}] {note}")
        print(f"    gold: {gold.get('reason', '')[:100]}")
        if outcome.get("reason"):
            print(f"    mine: {outcome['reason'][:100]}")


if __name__ == "__main__":
    main()
