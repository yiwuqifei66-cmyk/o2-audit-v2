"""变更影响分析（A-INCR-02）。

用法（仓库根目录）：

    python scripts/impact.py --ops carrier,batch_code_format
    python scripts/impact.py --spec R041@3.0
    python scripts/impact.py --check

`--ops`：给一个算子（共享能力）变更，输出**必须重建**的规则集合（= 依赖图的
传递闭包：算子之间不再互相依赖，所以闭包恰好是反向边的一跳；不在此集合内的规则
可以复用原产物哈希）。

`--spec`：给一条规则，输出它的依赖算子，以及**回归范围**（同算子被哪些规则共享），
用于判断"改了这条规则要不要重跑别的规则"。

`--check`：校验 `rules/dependency_graph.json` 与 spec 目录是否同步，退出码 1 表示
过期（build 前可作 gate）。
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
GRAPH = ROOT / "o2audit_v2" / "rules" / "dependency_graph.json"
SPECS = ROOT / "o2audit_v2" / "rules" / "specs"


def load_graph() -> dict:
    return json.loads(GRAPH.read_text(encoding="utf-8"))


def spec_keys() -> dict[str, list[str]]:
    """{key: ops}，key 形如 R041@3.0。"""
    out = {}
    for path in sorted(SPECS.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        rid, ver = path.stem.split("@")
        out[f"{rid}@{ver}"] = sorted(data.get("operator_dependencies", []))
    return out


def affected_by_ops(graph: dict, ops: list[str]) -> tuple[set[str], list[str]]:
    affected: set[str] = set()
    unknown: list[str] = []
    for op in ops:
        keys = graph["ops"].get(op)
        if keys is None:
            unknown.append(op)
        else:
            affected.update(keys)
    return affected, unknown


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ops", default="", help="逗号分隔的算子名")
    parser.add_argument("--spec", default="", help="规则键，如 R041@3.0")
    parser.add_argument("--check", action="store_true", help="只校验依赖图是否过期")
    parser.add_argument("--json", action="store_true", help="机器可读输出")
    args = parser.parse_args(argv)

    graph = load_graph()
    all_rules = set(graph["rules"])

    if args.check:
        stale = [k for k, ops in spec_keys().items() if graph["rules"].get(k) != ops]
        missing = sorted(set(spec_keys()) - all_rules)
        extra = sorted(all_rules - set(spec_keys()))
        ok = not stale and not missing and not extra
        print(
            json.dumps(
                {"ok": ok, "stale": sorted(stale), "missing": missing, "extra": extra},
                ensure_ascii=False,
            )
        )
        return 0 if ok else 1

    if args.ops:
        ops = [x.strip() for x in args.ops.split(",") if x.strip()]
        affected, unknown = affected_by_ops(graph, ops)
        if unknown:
            print(f"未知算子：{', '.join(unknown)}", file=sys.stderr)
        reused = sorted(all_rules - affected)
        report = {
            "changed_ops": ops,
            "rebuild": sorted(affected),
            "reuse": reused,
            "counts": {"rebuild": len(affected), "reuse": len(reused)},
        }
        print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else _pretty(report))
        return 0 if not unknown else 2

    if args.spec:
        key = args.spec
        if key not in graph["rules"]:
            print(f"未知规则键：{key}（可用键见 rules/dependency_graph.json）", file=sys.stderr)
            return 2
        ops = graph["rules"][key]
        affected, _ = affected_by_ops(graph, ops)
        report = {
            "spec": key,
            "dependencies": ops,
            "shared_rules": [k for k in sorted(affected) if k != key],
            "rebuild_if_ops_change": sorted(affected),
        }
        print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else _pretty(report))
        return 0

    parser.print_help()
    return 2


def _pretty(report: dict) -> str:
    lines = []
    for k, v in report.items():
        if isinstance(v, list):
            lines.append(f"{k}（{len(v)}）:")
            lines.extend(f"  - {x}" for x in v) if v else lines.append("  -")
        elif isinstance(v, dict):
            lines.append(f"{k}: {v}")
        else:
            lines.append(f"{k}: {v}")
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
