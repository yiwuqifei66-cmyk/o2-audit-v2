"""[Owner: Role A] 把对照组回归集导出为标准输入/参考/预测三件套，并算对照全对率。

评分细则里：
- 基础质量 = ``16 × B001 两版本 Q 均值 + 4 × 基础对照全对率``
- 进阶质量 = ``16 × 60 条 Q 均值 + 4 × 逐规则对照全对率均值``

``quality.contrasts`` 按 ``rule_id`` 分桶、组内全部成员正确才算该组通过。
注意：官方的 ``quality_parts`` 要求 60 条规则 + B001 两版本全部有样本，
A 目前只有 44 条（18 条视觉族在 B 手上），所以这里只算"现有 44 条"的
16×Q 项与对照项，并明确标注口径，不冒充完整的 40 分。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from o2audit_v2.engine import interpreter  # noqa: E402
from o2audit_v2.official import quality  # noqa: E402
from tests.contrast import cases  # noqa: E402
from tests.contrast.test_contrasts import build_pages  # noqa: E402
from tests.specs import helpers  # noqa: E402

OUT_DIR = ROOT / "tests" / "contrast" / "export"


def build_rows() -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    tasks: list[dict] = []
    references: list[dict] = []
    predictions: list[dict] = []
    groups: list[dict] = []
    for group in cases.GROUPS:
        members: list[str] = []
        for unit in group["units"]:
            task, pages = build_pages(unit)
            task = dict(task)
            task["audit_unit_id"] = unit["id"]
            task["sample_id"] = unit["id"]
            task["rule_id"] = group["rule"]
            task["rule_version"] = unit["version"]
            task["materials"] = [
                {
                    "material_id": page["material_id"],
                    "role": page["declared_role"],
                    "relative_path": f"assets/{unit['id']}/{page['material_id']}.png",
                    "media_type": "image/png",
                    "page_index": page["page_index"],
                }
                for page in pages
            ]
            frozen = helpers.compile_rule(
                group["rule"], unit["version"], cases.rule_text(group["rule"], unit["version"])
            )
            result = interpreter.evaluate_unit(task, pages, frozen)
            label, applicability = unit["expect"]
            references.append(
                {"audit_unit_id": unit["id"], "rule_id": group["rule"],
                 "rule_version": unit["version"], "label": label,
                 "applicability": applicability}
            )
            predictions.append(
                {"audit_unit_id": unit["id"], "rule_id": group["rule"],
                 "rule_version": unit["version"], "execution_status": "completed",
                 "label": result["label"], "applicability": result["applicability"],
                 "reason_code": result["reason_code"], "reason": result["reason"],
                 "evidence": result["evidence"], "artifact_version": "contrast-v1",
                 "trace_id": f"trace-{unit['id']}", "latency_ms": 0, "cost_units": None}
            )
            tasks.append(task)
            members.append(unit["id"])
        groups.append({"group_id": group["name"], "rule_id": group["rule"], "members": members})
    return tasks, references, predictions, groups


def main() -> int:
    tasks, references, predictions, groups = build_rows()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, rows in (("inputs", tasks), ("references", references), ("predictions", predictions)):
        path = OUT_DIR / f"{name}.jsonl"
        path.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
        )
    (OUT_DIR / "contrast_groups.json").write_text(
        json.dumps(groups, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    index = quality.index_inputs(tasks) if hasattr(quality, "index_inputs") else tasks
    overall = quality.metric(references, predictions, index)
    cs, details = quality.contrasts(references, predictions, index, groups)

    def mean_quality(rule_ids: list[str]) -> float:
        values = []
        for rule_id in rule_ids:
            subset = [row for row in references if row["rule_id"] == rule_id]
            values.append(quality.metric(subset, predictions, index)["quality"])
        return sum(values) / len(values) if values else 0.0

    b001_q = {v: quality.metric([r for r in references
                                 if r["rule_id"] == "B001" and r["rule_version"] == v],
                                predictions, index)["quality"]
              for v in ("3.0", "3.1")}
    advanced_ids = sorted({r["rule_id"] for r in references if r["rule_id"] != "B001"})
    advanced_q = mean_quality(advanced_ids)
    passed = sum(1 for item in details if item["correct"])
    base_quality = 16 * (b001_q["3.0"] + b001_q["3.1"]) / 2 + 4 * cs["B001"]
    advanced_quality = 16 * advanced_q + 4 * sum(cs[r] for r in advanced_ids) / len(advanced_ids)

    print(f"units={len(references)}  groups={len(groups)}  rules={1 + len(advanced_ids)}")
    print(f"labels_accuracy={overall['accuracy']:.4f}  correct={overall['correct']}  "
          f"invalid={overall['invalid']}  missing={overall['missing']}")
    print(f"contrast_groups_passed={passed}/{len(details)}  "
          f"per_rule_rates_min={min(cs.values()):.2f}")
    print(f"q_B001_3.0={b001_q['3.0']:.4f}  q_B001_3.1={b001_q['3.1']:.4f}  "
          f"q_advanced_42={advanced_q:.4f}")
    print(f"base_quality(现有样本)={base_quality:.4f}  "
          f"advanced_quality(42/60条)={advanced_quality:.4f}")
    return 0 if passed == len(details) and overall["accuracy"] == 1.0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
