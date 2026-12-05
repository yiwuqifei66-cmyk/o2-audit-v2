"""[Owner: Role A] 解释器：把冻结规则与客观事实跑成一条决策。

五步状态机（对应 TEAM-PLAN-V2 的 Step 1—5）：

1. **适用性闸门**——已知条件为假直接 ``pass/not_applicable`` 短路；只有条件缺失才 ``ambiguous/unknown``。
2. **构建事实视图**——按材料区块分组，按 ``voided_policy`` 处理作废（``exclude`` 只排除该块）。
3. **冲突优先**——``conflict_checks`` 命中即 ``ambiguous``，先于一般违规。
4. **已证实不满足优先**——任一 check 返回 False 即 ``reject``，即使同时存在未知。
5. **未知才 ambiguous**——全部通过才 ``pass``。

红线：``violated`` 与 ``unknown`` 都必须扫完全部 check 之后才收敛，不允许中途 return。
"""

from __future__ import annotations

from . import ops

#: reason_code 词表（C 的导出与 UI 过滤依赖它，新增需同步）
REASON_CODES = {
    "all_checks_passed": "全部检查通过",
    "rule_not_applicable": "规则明确不适用",
    "unknown_applicability": "适用条件无法确认",
    "MATERIAL_CONFLICT": "同一对象存在互相矛盾的有效材料",
    "FIELD_MISSING": "必需字段缺失",
    "FIELD_REGION_INCOMPLETE": "字段所在区域不完整，无法确认缺失",
    "FIELDS_SPLIT": "同一张标签的要求不满足",
    "MODEL_UNREADABLE": "包装型号不可读",
    "DECLARED_MODEL_MISSING": "申报信息缺少型号",
    "MODEL_MISMATCH": "包装型号与申报不一致",
    "NUMBER_UNREADABLE": "材料编号不可读",
    "NUMBER_FORMAT_INVALID": "材料编号格式不合法",
    "NUMBER_MISSING": "包装缺少材料编号",
    "NUMBER_MISMATCH": "包装与证明文件编号不一致",
    "DOC_NUMBER_UNREADABLE": "证明文件编号不可读",
    "SIZE_UNKNOWN": "包装尺寸未申报",
    "PARAMETER_MISSING": "规则参数缺失",
    "PACKAGE_MISSING": "未提交包装实拍图",
    "WRONG_CARRIER": "标签载体不符合尺寸要求",
    "TAG_NOT_CONNECTED": "附签与包装的连接关系不可见",
    "TAG_CONNECTION_UNKNOWN": "附签连接关系无法确认",
    "CARRIER_UNKNOWN": "无法确认标签载体",
    "DOC_MISSING": "未提交关联证明文件",
    "DOC_FIELD_MISSING": "证明文件字段缺失",
    "DOC_FIELD_UNREADABLE": "证明文件字段不可读",
    "DOC_MODEL_UNREADABLE": "覆盖型号不可读",
    "DOC_MODEL_WILDCARD": "覆盖型号使用通配符",
    "DOC_MODEL_NOT_COVERED": "覆盖型号未包含申报型号",
    "DOC_DATE_INVALID": "证明文件有效期非法",
    "DOC_DATE_ORDER_BAD": "证明文件有效期起止倒置",
    "DOC_DATE_UNREADABLE": "证明文件有效期不可读",
    "DOC_EXPIRED": "证明文件不在有效期内",
    "REVIEW_DATE_INVALID": "审核基准日期缺失或非法",
}


def _decision(
    label: str,
    applicability: str,
    reason_code: str,
    reason: str,
    evidence: list[dict],
    checks: list[dict],
) -> dict:
    return {
        "label": label,
        "applicability": applicability,
        "reason_code": reason_code,
        "reason": reason,
        "evidence": _dedupe(evidence),
        "checks": checks,
    }


def _dedupe(evidence: list[dict]) -> list[dict]:
    seen: set[tuple] = set()
    result: list[dict] = []
    for item in evidence:
        if not isinstance(item, dict):
            continue
        material_id = item.get("material_id")
        page_index = item.get("page_index")
        fact = (item.get("fact") or "").strip()
        if not material_id or page_index in (None, "") or not fact:
            continue
        key = (material_id, page_index, fact)
        if key in seen:
            continue
        seen.add(key)
        result.append(
            {"material_id": material_id, "page_index": int(page_index), "fact": fact}
        )
    return result


def _lookup(metadata: dict, field: str):
    """支持 ``scenario.is_multi_pack`` 这类点路径；任一段缺失返回 None（=未知）。"""
    current = metadata
    for part in str(field).split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def check_applicability_gate(metadata: dict, frozen_rule: dict) -> dict | None:
    """第 1 步。返回短路决策；返回 None 表示适用、继续审核。"""
    gate = (frozen_rule.get("spec") or {}).get("applicability_gate") or {}
    conditions = gate.get("all") or []
    unknown_fields: list[str] = []

    for condition in conditions:
        field = condition.get("field")
        value = _lookup(metadata or {}, field)
        if value is None or value == "":
            unknown_fields.append(str(field))
            continue
        op = condition.get("op", "eq")
        if op == "in":
            matched = value in (condition.get("in") or [])
        elif op == "gt":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                unknown_fields.append(str(field))
                continue
            matched = value > condition.get("gt")
        else:
            matched = value == condition.get("eq")
        if not matched:
            return _decision(
                "pass",
                "not_applicable",
                "rule_not_applicable",
                f"申报条件不满足（{field}={value}），该规则不适用于本商品。",
                [],
                [],
            )

    if unknown_fields:
        return _decision(
            "ambiguous",
            "unknown",
            "unknown_applicability",
            f"申报信息缺少适用条件字段：{'、'.join(unknown_fields)}，无法确认规则是否适用。",
            [{"material_id": "", "page_index": 0, "fact": ""}],
            [],
        )
    return None


def _attach(panel: dict, page: dict) -> dict:
    copy = dict(panel)
    copy["_material_id"] = page.get("material_id")
    copy["_page_index"] = page.get("page_index", 1)
    copy["_face_id"] = page.get("face_id")
    copy["_grid"] = page.get("grid")
    copy["_marks"] = page.get("marks")
    copy["_source_type"] = page.get("source_type")
    copy["_is_standard_front_view"] = page.get("is_standard_front_view")
    return copy


def _build_ctx(task: dict, page_facts_list: list[dict], frozen_rule: dict) -> dict:
    policy = frozen_rule.get("voided_policy") or "exclude"
    packages: list[dict] = []
    documents: list[dict] = []
    texts: list[dict] = []
    for page in page_facts_list or []:
        kind = page.get("inferred_kind")
        target = documents if kind == "document" else packages
        material_id = page.get("material_id")
        page_index = page.get("page_index", 1)
        for line in page.get("lines") or []:
            if line.get("text"):
                texts.append({"text": line["text"], "material_id": material_id, "page_index": page_index})
        for panel in page.get("panels") or []:
            if policy == "exclude" and panel.get("voided") is True:
                continue
            target.append(_attach(panel, page))
            for item in panel.get("fields") or []:
                raw = item.get("raw") or f"{item.get('name')}：{item.get('value')}"
                texts.append({"text": raw, "material_id": material_id, "page_index": page_index})
    return {
        "declared": dict(task.get("metadata") or {}),
        "review_date": task.get("review_date"),
        "parameters": dict(frozen_rule.get("parameters") or {}),
        "packages": packages,
        "documents": documents,
        "texts": texts,
        "pages": [p for p in (page_facts_list or []) if isinstance(p, dict)],
    }


def evaluate_unit(task: dict, page_facts_list: list[dict], frozen_rule: dict) -> dict:
    """对单个审核单元做一次判定。

    :param task: audit_inputs.jsonl 的一行（至少含 review_date、metadata）
    :param page_facts_list: 该单元各材料的 PageFacts（B 的产物，或测试用手写事实）
    :param frozen_rule: ``compiler.compile_rule`` 的返回值
    :return: 决策字典，含 label/applicability/reason_code/reason/evidence/checks
    """
    metadata = dict(task.get("metadata") or {})
    gate = check_applicability_gate(metadata, frozen_rule)
    if gate is not None:
        return gate

    spec = frozen_rule.get("spec") or {}
    ctx = _build_ctx(task, page_facts_list, frozen_rule)
    title = frozen_rule.get("title") or frozen_rule.get("rule_id") or "规则"
    checks_log: list[dict] = []

    # 第 3 步：冲突优先（命中即 ambiguous，不再看一般违规；False 与 None 都视为冲突命中）
    for check in spec.get("conflict_checks") or []:
        fn = ops.CHECKS[check["op"]]
        res = fn(dict(check.get("params") or {}), ctx)
        checks_log.append({"name": check.get("name") or check["op"], "ok": res.ok, "reason": res.reason})
        if res.ok is not True:
            return _decision(
                "ambiguous", "applicable", res.code, res.reason, res.evidence, checks_log
            )

    # 第 4、5 步：先扫完全部检查，再按 violated > unknown 收敛
    violated: tuple[dict, ops.Res] | None = None
    unknown: tuple[dict, ops.Res] | None = None
    evidence: list[dict] = []

    for check in spec.get("checks") or []:
        fn = ops.CHECKS[check["op"]]
        res = fn(dict(check.get("params") or {}), ctx)
        checks_log.append({"name": check.get("name") or check["op"], "ok": res.ok, "reason": res.reason})
        evidence.extend(res.evidence)
        if res.ok is False and violated is None:
            violated = (check, res)
        elif res.ok is None and unknown is None:
            unknown = (check, res)

    if violated is not None:
        extra = "；另有检查未能确认。" if unknown is not None else ""
        return _decision(
            "reject",
            "applicable",
            violated[1].code,
            f"{violated[1].reason}{extra}",
            _fallback_evidence(evidence, ctx),
            checks_log,
        )
    if unknown is not None:
        return _decision(
            "ambiguous",
            "applicable",
            unknown[1].code,
            unknown[1].reason,
            _fallback_evidence(evidence, ctx),
            checks_log,
        )

    return _decision(
        "pass",
        "applicable",
        "all_checks_passed",
        f"{title}：适用性成立，{len(checks_log)} 项检查全部通过。",
        _fallback_evidence(evidence, ctx),
        checks_log,
    )


def _fallback_evidence(evidence: list[dict], ctx: dict) -> list[dict]:
    """保证 completed 结论至少引用一条真实材料（B 的图或证明文件）。"""
    clean = [
        item
        for item in evidence
        if isinstance(item, dict) and item.get("material_id") and item.get("fact")
    ]
    if clean:
        return clean
    for panel in (ctx.get("packages") or []) + (ctx.get("documents") or []):
        for item in panel.get("fields") or []:
            return [
                {
                    "material_id": panel.get("_material_id"),
                    "page_index": panel.get("_page_index", 1),
                    "fact": item.get("raw") or f"{item.get('name')}：{item.get('value')}",
                }
            ]
        return [
            {
                "material_id": panel.get("_material_id"),
                "page_index": panel.get("_page_index", 1),
                "fact": f"材料可见（{panel.get('kind')}）",
            }
        ]
    for page in ctx.get("pages") or []:
        if page.get("material_id"):
            return [
                {
                    "material_id": page.get("material_id"),
                    "page_index": page.get("page_index", 1),
                    "fact": "该结论基于本页版面结构核对（图形/边界/页数，无可见字段行）",
                }
            ]
    return []
