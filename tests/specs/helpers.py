"""[Owner: Role A] 规格测试共用的小工具：编译冻结规则 + 跑一次决策。

只依赖手写 facts（``mock_facts``），不读 ``03_公开开发集/references/``。
"""

from __future__ import annotations

from o2audit_v2.engine import compiler, interpreter


def compile_rule(rule_id: str, version: str = "3.0", rule_text: str | None = None) -> dict:
    return compiler.compile_rule(
        {
            "rule_id": rule_id,
            "rule_version": version,
            "rule_text": rule_text or f"{rule_id}（单测用规则正文占位，不含任何阈值）",
        },
        {"artifact_version": "test-v1"},
    )


def run(rule_id: str, task: dict, pages: list[dict], version: str = "3.0") -> dict:
    return interpreter.evaluate_unit(task, pages, compile_rule(rule_id, version))


def outcome(result: dict) -> tuple[str | None, str | None]:
    return result["label"], result["applicability"]
