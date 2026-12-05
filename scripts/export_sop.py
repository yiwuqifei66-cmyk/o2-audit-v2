"""[Owner: Role A] 把 44 份 spec 导出成官方 SOP + 建设 policy 模板结构。

产物：``docs/sop/<rule_id>-<version>-SOP-and-policy.json``，字段与
``02_协议与评分/SOP与建设policy空模板.json`` 对齐（template_only/rule_id/
rule_version/source_quotes/sop/build_policy/artifact）。

``artifact.source_hash`` 与 build 时冻结规则的 ``rule_text_sha256`` 同源，
因此评委可以用它核对"规则引用 = 结构化表达 = 运行依赖"。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from o2audit_v2.engine import compiler  # noqa: E402

OUT_DIR = ROOT / "docs" / "sop"
#: 官方规则正文（build 用的同一份）。找不到时退回 spec 里的 source_quotes 拼接。
OFFICIAL_RULES = ROOT.parents[1] / "O2_AI商品审核官_资料包" / "04_最小对接样例" / "rules.jsonl"


def official_texts() -> dict[str, str]:
    texts: dict[str, str] = {}
    if not OFFICIAL_RULES.exists():
        return texts
    for line in OFFICIAL_RULES.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        texts[f"{row['rule_id']}@{row['version']}"] = row.get("rule_text") or ""
    return texts


def main(argv: list[str] | None = None) -> int:
    argv = argv or []
    artifact_version = "local-v1"
    texts = official_texts()
    specs = sorted(compiler.DEFAULT_SPECS_DIR.glob("*.json"))
    if argv:
        wanted = {item.strip() for item in argv if item.strip()}
        specs = [path for path in specs
                 if f"{path.stem}" in wanted or path.stem.split("@")[0] in wanted]
    if not specs:
        print("没有匹配的 spec", file=sys.stderr)
        return 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for path in specs:
        rule_id, version = path.stem.split("@")
        spec = json.loads(path.read_text(encoding="utf-8"))
        rule_text = texts.get(path.stem) or "\n".join(
            quote["text"] for quote in spec["source_quotes"]
        )
        frozen = compiler.compile_rule(
            {"rule_id": rule_id, "rule_version": version, "rule_text": rule_text},
            {"artifact_version": artifact_version},
        )
        document = compiler.export_sop_document(frozen)
        target = OUT_DIR / f"{frozen['rule_id']}-{frozen['rule_version']}-SOP-and-policy.json"
        target.write_text(
            json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    print(f"导出了 {len(specs)} 份 SOP/policy 到 {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
