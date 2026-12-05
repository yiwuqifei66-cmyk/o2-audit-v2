"""Generate ledger.csv / dependency_graph.json / SOP docs from the 44 specs.

Run from the repo root: `python scripts/gen_ledger_docs.py`
Deterministic: same specs -> same files.
"""
from __future__ import annotations

import csv
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPECS = ROOT / "o2audit_v2" / "rules" / "specs"
RULES = ROOT / "o2audit_v2" / "rules"
DOCS = ROOT / "docs"

ORDER = [f"R{i:03d}" for i in range(1, 61)]


def spec_key(path: pathlib.Path) -> tuple[str, str]:
    rid, ver = path.stem.split("@")
    return rid, ver


def load_specs() -> list[dict]:
    rows = []
    for path in sorted(SPECS.glob("*.json")):
        rid, ver = spec_key(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        test_path = ROOT / "tests" / "specs" / f"test_{rid.lower()}.py"
        status = "tested" if test_path.is_file() else "spec_ready"
        rows.append(
            {
                "rule_id": rid,
                "version": ver,
                "family": data.get("family", ""),
                "title": data.get("title", ""),
                "status": status,
                "owner": "A",
                "spec_path": str(path.relative_to(ROOT)).replace("\\", "/"),
                "tests": str(test_path.relative_to(ROOT)).replace("\\", "/") if test_path.is_file() else "",
                "deps": data.get("operator_dependencies", []),
                "sop": data.get("sop", {}),
                "rule_text_sha256": "",
            }
        )
    have = {(row["rule_id"], row["version"]) for row in rows}
    families = {
        "R001": "F01", "R002": "F01", "R003": "F01", "R004": "F01", "R005": "F01", "R006": "F01",
        "R019": "F04", "R020": "F04", "R021": "F04", "R022": "F04", "R023": "F04", "R024": "F04",
        "R025": "F05", "R026": "F05", "R027": "F05", "R028": "F05", "R029": "F05", "R030": "F05",
    }
    for rid in ORDER:
        if (rid, "3.0") in have:
            continue
        rows.append(
            {
                "rule_id": rid,
                "version": "3.0",
                "family": families.get(rid, ""),
                "title": "（待 Role B 视觉规则确稿）" if rid in families else "",
                "status": "pending",
                "owner": "B" if rid in families else "A",
                "spec_path": "",
                "tests": "",
                "deps": [],
                "sop": {},
                "rule_text_sha256": "",
            }
        )
    rank = {rid: i for i, rid in enumerate(ORDER)}
    rows.sort(key=lambda r: (r["rule_id"] not in ("B001",), rank.get(r["rule_id"], 99), r["version"]))
    return rows


def write_ledger(rows: list[dict]) -> None:
    path = RULES / "ledger.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["rule_id", "version", "family", "title", "status", "owner", "spec_path", "tests"],
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row[k] for k in writer.fieldnames})
    print(f"ledger: {path} ({len(rows)} rows)")


def write_graph(rows: list[dict]) -> None:
    graph = {
        "generated_by": "scripts/gen_ledger_docs.py",
        "semantics": {
            "rules": "规则键 → 它执行时依赖的算子（只能来自 engine.ops.CHECKS）",
            "ops": "算子 → 直接依赖它的规则键（这一层就是'改算子'的传递闭包，算子之间不再互相依赖）",
            "reuse": "规则键 → 与它共享算子的其它规则及共享算子（复用边界与回归范围的依据）",
            "impact": "改一个算子/能力时要重建的规则集合；不在此集合内的规则可复用原产物哈希",
        },
        "rules": {},
        "ops": {},
        "reuse": {},
    }
    for row in rows:
        if not row.get("spec_path"):
            continue  # 没有 spec 的规则不进依赖图，否则影响分析会把它当可复用产物
        key = f"{row['rule_id']}@{row['version']}"
        graph["rules"][key] = sorted(row["deps"])
        for op in row["deps"]:
            graph["ops"].setdefault(op, []).append(key)
    graph["ops"] = {op: sorted(items) for op, items in sorted(graph["ops"].items())}
    for key, deps in sorted(graph["rules"].items()):
        shared: dict[str, list[str]] = {}
        for other, other_deps in graph["rules"].items():
            if other == key:
                continue
            common = sorted(set(deps) & set(other_deps))
            if common:
                shared[other] = common
        graph["reuse"][key] = shared
    path = RULES / "dependency_graph.json"
    path.write_text(json.dumps(graph, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"graph: {path} ({len(graph['rules'])} rules, {len(graph['ops'])} ops)")


SOP_TITLES = {
    "applicability": "适用条件",
    "facts_to_check": "需核对的事实",
    "evidence_requirements": "证据要求",
    "normalization": "归一化约定",
    "decision_order": "判定顺序",
    "label_conditions": "结论条件",
    "clarifications": "澄清项与边界",
}


def write_sop(row: dict) -> None:
    rid, ver = row["rule_id"], row["version"]
    lines = [
        f"# {rid}@{ver} 审核 SOP：{row['title']}",
        "",
        f"- 规则族：{row['family']}",
        f"- 执行产物：`{row['spec_path']}`",
        "- 本 SOP 由 `scripts/gen_ledger_docs.py` 从 spec 的 `sop` 块导出，改 spec 后重跑，不手改本文。",
        "",
    ]
    for key, title in SOP_TITLES.items():
        value = row["sop"].get(key)
        lines.append(f"## {title}（`{key}`）")
        lines.append("")
        if isinstance(value, list):
            for item in value:
                lines.append(f"- {item}")
        elif isinstance(value, dict):
            for k, v in value.items():
                lines.append(f"- **{k}**：{v}")
        else:
            lines.append(str(value))
        lines.append("")
    path = DOCS / f"sop-{rid}-{ver}.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    print(f"sop: {path}")


def write_policy(rows: list[dict]) -> None:
    tested = sum(1 for r in rows if r["status"] == "tested")
    path = DOCS / "policy.md"
    body = f"""# 建设 policy（Role A）

本文件说明本仓库如何建设、复用、评估与回滚规则产物，**不包含任何判定逻辑**；
判定逻辑只在 `o2audit_v2/rules/specs/`（数据）与 `o2audit_v2/engine/`（解释器）里。

## 1. 数据与能力分离

- 规则参数（阈值、字段名、文案）只写在 spec 的 `parameters` / `checks[].params`，代码里不出现规则 ID 分支。
- 通行能力（归一化、公历日期、单位换算、集合配对）在 `engine/ops.py` 中按算子注册，由 spec 引用，不绑定单条规则。
- 3.0 与 3.1 只允许 `parameters` 不同，禁止复制两份执行逻辑。

## 2. 版本与产物

- 构建时按 `rule_id@version` 生成冻结产物，产物含 `rule_text_sha256` 与 `sop`，保证"引用/结构化/运行"三者同源。
- `artifact_manifest.json` 记录每个产物的路径与 SHA256；先算产物目录、再写清单，清单不指向自身。
- 版本只由任务字段 `rule_version` 选择，禁止"取最新"或按系统时间选择。

## 3. 能力选择

- 规则表达式优先用已注册算子；新算子必须带单测并登记 `REGISTRY`，否则 spec 编译失败。
- 未登记到 `RULES_PARAMS` 的规则版本禁止构建（防止手滑改了 spec 却没过参数审查）。

## 4. 评估门槛（候选激活）

- 候选产物在保护集上不得新增联合错误，不得新增 error/invalid/missing。
- 反馈集准确率不得低于 baseline；四份对照必须完整（baseline/candidate × repair/protected）。
- 不满足门槛时保留 baseline 并记录 `no_change`。

## 5. 回滚

- `versions/` 只增不改；`pointers.active_for_infer` 指向当前版本。
- 回滚 = 把指针指回旧版本并记录操作人、时间、原因；旧产物字节不动。

## 6. 当前状态（自动生成）

- spec 版本：{len(rows)} 个；已配测试：{tested} 个。
- 台账：`o2audit_v2/rules/ledger.csv`；依赖图：`o2audit_v2/rules/dependency_graph.json`。
"""
    path.write_text(body, encoding="utf-8")
    print(f"policy: {path}")


def main() -> None:
    rows = load_specs()
    write_ledger(rows)
    write_graph(rows)
    for row in rows:
        if row["rule_id"] == "B001":
            write_sop(row)
    write_policy(rows)


if __name__ == "__main__":
    main()
