"""[Owner: Role A] 规则编译器：rules.jsonl 的一行 + 本地 Spec  →  冻结规则（frozen rule）。

职责（对应 TEAM-PLAN-V2 的 `engine/compiler.py`）：
1. 按 `rule_id@version` 精确加载 ``rules/specs/<rule_id>@<version>.json``（禁止“最新版”回退）；
2. 校验 Spec 的结构、算子是否全部在 ``engine.ops.CHECKS`` 中注册；
3. 用**人工确认表** ``RULES_PARAMS`` 交叉校验版本参数，不一致直接构建失败（防正则误抽阈值）；
4. 记录规则正文 ``rule_text_sha256``，保证“文内引用 = 运行依赖”；
5. 把官方 SOP 7 键原样带出，供 build 产物导出 ``*-SOP-and-policy.json``。

产出是纯数据（可 JSON 序列化），推理阶段不再读磁盘上的 Spec，保证产物冻结。
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from . import ops

#: 规范版本号
CONTRACT_VERSION = "spec-v1"

#: Spec 所在目录（o2audit_v2/rules/specs）
DEFAULT_SPECS_DIR = Path(__file__).resolve().parent.parent / "rules" / "specs"

#: 官方 SOP 模板（02_协议与评分/SOP与建设policy空模板.json）要求的 7 个键
SOP_KEYS = (
    "applicability",
    "facts_to_check",
    "evidence_requirements",
    "normalization",
    "decision_order",
    "label_conditions",
    "clarifications",
)

#: 人工确认的版本参数表。只有在这里登记过的版本才允许构建。
#: 新增规则时必须由人核对原文后追加，禁止让正则从正文里猜。
RULES_PARAMS: dict[tuple[str, str], dict] = {
    ("B001", "3.0"): {"small_package_threshold_mm": 100},
    ("B001", "3.1"): {"small_package_threshold_mm": 80},
    # F03 字段完整性与格式（阈值都写在 checks.params 里，此处只登记“该版本已人工确认”）
    ("R013", "3.0"): {},
    ("R014", "3.0"): {},
    ("R015", "3.0"): {},
    ("R016", "3.0"): {},
    ("R017", "3.0"): {},
    ("R018", "3.0"): {},
    # F07 参数与数值关系
    ("R037", "3.0"): {},
    ("R038", "3.0"): {},
    ("R039", "3.0"): {},
    ("R040", "3.0"): {},
    ("R041", "3.0"): {},
    ("R042", "3.0"): {},
    # F08 证明文件结构与时效
    ("R043", "3.0"): {},
    ("R044", "3.0"): {},
    ("R045", "3.0"): {},
    ("R046", "3.0"): {},
    ("R047", "3.0"): {},
    ("R048", "3.0"): {},
    # F09 跨材料关系核验
    ("R049", "3.0"): {},
    ("R050", "3.0"): {},
    ("R051", "3.0"): {},
    ("R052", "3.0"): {},
    ("R053", "3.0"): {},
    ("R054", "3.0"): {},
    # F10 适用条件与规则边界
    ("R055", "3.0"): {},
    ("R056", "3.0"): {},
    ("R057", "3.0"): {},
    ("R058", "3.0"): {},
    ("R059", "3.0"): {},
    ("R060", "3.0"): {},
    # F02 商品身份与型号
    ("R007", "3.0"): {},
    ("R008", "3.0"): {},
    ("R009", "3.0"): {},
    ("R010", "3.0"): {},
    ("R011", "3.0"): {},
    ("R012", "3.0"): {},
    # F06 警示与说明内容
    ("R031", "3.0"): {},
    ("R032", "3.0"): {},
    ("R033", "3.0"): {},
    ("R034", "3.0"): {},
    ("R035", "3.0"): {},
    ("R036", "3.0"): {},
}


class CompileError(ValueError):
    """Spec / 规则源不合法，构建必须失败并指出可定位的原因。"""


def spec_path(rule_id: str, rule_version: str, specs_dir: Path | str | None = None) -> Path:
    base = Path(specs_dir) if specs_dir else DEFAULT_SPECS_DIR
    return base / f"{rule_id}@{rule_version}.json"


def load_spec(rule_id: str, rule_version: str, specs_dir: Path | str | None = None) -> dict:
    path = spec_path(rule_id, rule_version, specs_dir)
    if not path.is_file():
        raise CompileError(f"缺少规则 Spec：{path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CompileError(f"规则 Spec 不是合法 JSON：{path}（{exc}）") from exc


def _check_spec_structure(spec: dict, where: str) -> None:
    for key in ("rule_id", "rule_version", "parameters", "applicability_gate", "checks", "sop"):
        if key not in spec:
            raise CompileError(f"{where} 缺少顶层键 {key}")
    sop = spec.get("sop") or {}
    absent = [key for key in SOP_KEYS if key not in sop]
    if absent:
        raise CompileError(f"{where} 的 sop 缺少官方键：{'、'.join(absent)}")

    used: list[str] = []
    for bucket in ("checks", "conflict_checks"):
        for index, check in enumerate(spec.get(bucket) or []):
            op = check.get("op")
            if op not in ops.CHECKS:
                raise CompileError(
                    f"{where} 的 {bucket}[{index}] 使用了未注册算子 {op!r}；"
                    f"可用算子：{', '.join(sorted(ops.CHECKS))}"
                )
            if "params" not in check or "name" not in check:
                raise CompileError(f"{where} 的 {bucket}[{index}] 必须同时包含 name 与 params")
            used.append(op)

    declared = list(spec.get("operator_dependencies") or [])
    if sorted(set(used)) != sorted(set(declared)):
        raise CompileError(
            f"{where} 的 operator_dependencies 与 checks 实际用到的算子不一致："
            f"声明={sorted(set(declared))} 实际={sorted(set(used))}"
        )


# 正文里阈值的写法在不同规则里不一致（“100mm”“100 mm”“100 毫米”），都要认。
_MM_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(?:mm|毫米)")


def _verify_thresholds(parameters: dict, rule_text: str, where: str) -> None:
    """把 Spec 里以 ``_mm`` 结尾的参数与规则正文里的 ``Nmm`` 做交叉校验。

    只校验“正文是否真的出现过这个阈值”，用于挡住正则误抽（例如把 ``1%`` 抽成 ``100%``）
    与手工抄错；正文没写死阈值（如 R060 的“较小”）的规则不会触发。
    """
    written = {match.group(1) for match in _MM_RE.finditer(rule_text)}
    for key, value in parameters.items():
        if not key.endswith("_mm"):
            continue
        if str(value) not in written:
            raise CompileError(
                f"{where} 的参数 {key}={value} 未在规则正文中以 “{value}mm” 出现，"
                f"正文里的 mm 数值为 {sorted(written) or '无'}；请核对是否抄错版本"
            )


def compile_rule(rule_source: dict, global_config: dict) -> dict:
    """把一条规则源（rules.jsonl 一行）编译成冻结规则。

    ``global_config`` 支持：
    - ``specs_dir``：Spec 目录（默认 ``o2audit_v2/rules/specs``）
    - ``artifact_version``：写入冻结结果，供输出回填
    - ``strict_params``：默认 True；为 False 时跳过 RULES_PARAMS 校验（仅限实验）
    """
    rule_id = str(rule_source.get("rule_id") or "").strip()
    rule_version = str(
        rule_source.get("rule_version") or rule_source.get("version") or ""
    ).strip()
    if not rule_id or not rule_version:
        raise CompileError("规则源缺少 rule_id 或 rule_version/version")

    specs_dir = global_config.get("specs_dir")
    spec = load_spec(rule_id, rule_version, specs_dir)
    where = f"{rule_id}@{rule_version}"
    _check_spec_structure(spec, where)

    if spec.get("rule_id") != rule_id or spec.get("rule_version") != rule_version:
        raise CompileError(
            f"{where} 的 Spec 自带头不一致：{spec.get('rule_id')}@{spec.get('rule_version')}"
        )

    parameters = dict(spec.get("parameters") or {})
    expected = RULES_PARAMS.get((rule_id, rule_version))
    if global_config.get("strict_params", True) and expected is not None and parameters != expected:
        raise CompileError(
            f"{where} 的 parameters 与人工确认表不一致：Spec={parameters} 期望={expected}"
        )
    if expected is None and global_config.get("strict_params", True):
        raise CompileError(f"{where} 未在 RULES_PARAMS 中人工确认版本参数，禁止构建")

    rule_text = str(rule_source.get("rule_text") or "")
    if not rule_text.strip():
        raise CompileError(
            f"{where} 的规则源缺少 rule_text，无法记录正文溯源哈希"
        )
    if global_config.get("verify_thresholds", True):
        _verify_thresholds(parameters, rule_text, where)

    return {
        "contract_version": CONTRACT_VERSION,
        "rule_id": rule_id,
        "rule_version": rule_version,
        "family": spec.get("family") or rule_source.get("family") or "",
        "title": spec.get("title") or rule_source.get("title") or "",
        "artifact_version": global_config.get("artifact_version") or "dev",
        "rule_text": rule_text,
        "rule_text_sha256": hashlib.sha256(rule_text.encode("utf-8")).hexdigest(),
        "parameters": parameters,
        "operator_dependencies": list(spec.get("operator_dependencies") or []),
        "source_quotes": list(spec.get("source_quotes") or []),
        "voided_policy": spec.get("voided_policy") or "exclude",
        "sop": spec["sop"],
        "spec": {
            "applicability_gate": spec["applicability_gate"],
            "checks": list(spec.get("checks") or []),
            "conflict_checks": list(spec.get("conflict_checks") or []),
            "clarifications": list(spec.get("clarifications") or []),
        },
    }


def compile_all(rule_sources: list[dict], global_config: dict) -> list[dict]:
    """批量编译；任何一条失败即整体失败（build 不应写出半成品产物）。"""
    frozen: list[dict] = []
    errors: list[str] = []
    for source in rule_sources:
        try:
            frozen.append(compile_rule(source, global_config))
        except CompileError as exc:
            errors.append(str(exc))
    if errors:
        raise CompileError("规则编译失败：\n" + "\n".join(errors))
    return frozen
