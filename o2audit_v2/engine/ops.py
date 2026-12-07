"""[Owner: Role A] 与规则 ID 完全解耦的共享原子算子库。

分两层：
1. 纯函数（归一化 / 公历日期 / Decimal 单位换算 / 集合 / 文本）——只做计算，不读 Facts；
2. ``CHECKS`` 注册表——以 ``(params, ctx) -> Res`` 的形态消费 PageFacts，
   供 Spec 的 ``checks`` / ``conflict_checks`` 以数据方式引用。

红线：本文件不允许出现任何 rule_id 分支，也不允许出现图片像素坐标常量。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field as dc_field
from datetime import date, timedelta
from decimal import Decimal

# --------------------------------------------------------------------------
# 1. 归一化
# --------------------------------------------------------------------------


def _nfkc(value: str) -> str:
    return unicodedata.normalize("NFKC", value)


def normalize_model_key(value: str | None) -> str | None:
    """总则型号归一化：NFKC → 去首尾空白 → 去半角空格 → 去半角连字符 → 忽略大小写。

    注意：O/0 与 I/1 保持区分，不做形近字符合并（见总则“型号比较”）。
    """
    if value is None:
        return None
    text = _nfkc(str(value)).strip()
    text = text.replace(" ", "").replace("-", "")
    return text.casefold()


def normalize_number(value: str | None) -> str | None:
    """编号归一化：仅 NFKC + 去首尾空白；内部字符（含空格）必须原样保留。"""
    if value is None:
        return None
    return _nfkc(str(value)).strip()


# --------------------------------------------------------------------------
# 2. 公历日期
# --------------------------------------------------------------------------

_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


def is_valid_date(value: object) -> bool:
    """严格 `YYYY-MM-DD` 且为真实公历日期（2029-02-30、2031-02-29 均为 False）。"""
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def parse_date(value: object) -> date | None:
    return date.fromisoformat(value) if is_valid_date(value) else None


def add_days(value: object, days: int) -> str | None:
    parsed = parse_date(value)
    return None if parsed is None else (parsed + timedelta(days=days)).isoformat()


def date_window_ok(review_date: object, start: object, end: object) -> bool | None:
    """闭区间判定：起止合法、起始 <= 截止、审核日落在 [start, end]。

    任一日期不可读/缺失时返回 None（调用方应转成 ambiguous），
    日期非法或区间倒置返回 False（已证实的违规）。
    """
    start_d, end_d, review_d = parse_date(start), parse_date(end), parse_date(review_date)
    if start_d is None or end_d is None or review_d is None:
        return None
    if start_d > end_d:
        return False
    return start_d <= review_d <= end_d


# --------------------------------------------------------------------------
# 3. 单位换算（Decimal，避免浮点误差）
# --------------------------------------------------------------------------

_UNIT_FACTORS: dict[tuple[str, str], Decimal] = {
    ("l", "ml"): Decimal(1000),
    ("ml", "l"): Decimal("0.001"),
    ("kg", "g"): Decimal(1000),
    ("g", "kg"): Decimal("0.001"),
    ("cm", "mm"): Decimal(10),
    ("mm", "cm"): Decimal("0.1"),
}


def convert(value: object, src: str, dst: str) -> Decimal | None:
    """仅允许规则原文写明的换算；不支持的单位对返回 None。"""
    key = (str(src).strip().lower(), str(dst).strip().lower())
    if key[0] == key[1]:
        return Decimal(str(value))
    factor = _UNIT_FACTORS.get(key)
    if factor is None:
        return None
    return Decimal(str(value)) * factor


def relative_diff_le(a: object, b: object, ratio: object) -> bool | None:
    """|a-b| <= max(a,b) * ratio；两值须为正，恰好等于比例也允许。"""
    try:
        left, right, limit = Decimal(str(a)), Decimal(str(b)), Decimal(str(ratio))
    except Exception:  # noqa: BLE001 - 明确的“无法计算”
        return None
    if left <= 0 or right <= 0:
        return None
    return abs(left - right) <= max(left, right) * limit


# --------------------------------------------------------------------------
# 4. 格式 / 集合 / 文本
# --------------------------------------------------------------------------


def matches_format(value: object, pattern: str) -> bool | None:
    if value is None:
        return None
    return re.fullmatch(pattern, str(value)) is not None


def split_multi(value: str | None) -> list[str]:
    """按规则原文常见的并列分隔符切分型号/组件清单。"""
    if not value:
        return []
    return [item.strip() for item in re.split(r"[,，、;；]", str(value)) if item.strip()]


def set_equals(left: object, right: object) -> bool:
    return set(left) == set(right)  # type: ignore[arg-type]


def text_contains_all(text: object, needles: list[str]) -> bool | None:
    if not isinstance(text, str):
        return None
    return all(needle in text for needle in needles)


def text_exact(text: object, expected: str) -> bool | None:
    if not isinstance(text, str):
        return None
    return text == expected


# --------------------------------------------------------------------------
# 5. CHECKS：规则级检查算子（消费 PageFacts）
# --------------------------------------------------------------------------


@dataclass
class Res:
    """单条检查结果：ok 为 True / False / None（未知）。"""

    ok: bool | None
    code: str
    reason: str
    evidence: list[dict] = dc_field(default_factory=list)


def _find_field(panel: dict, name: str) -> dict | None:
    for item in panel.get("fields") or []:
        if item.get("name") == name:
            return item
    return None


def _has_field(panel: dict, name: str) -> bool:
    """字段“存在”= 有该行且未被判定为缺失；unreadable 仍算存在（不可读 ≠ 缺失）。"""
    item = _find_field(panel, name)
    return item is not None and item.get("status") != "missing"


def _panel_of(ctx: dict) -> dict | None:
    """返回承载目标字段的那块标签（field_pair 会写入 target_panel_id）。"""
    target = ctx.get("target_panel_id")
    for panel in ctx.get("packages") or []:
        if target and panel.get("panel_id") == target:
            return panel
    for panel in ctx.get("packages") or []:
        if _find_field(panel, "型号") is not None:
            return panel
    panels = ctx.get("packages") or []
    return panels[0] if panels else None


def _ev(panel: dict | None, fact: str) -> dict:
    panel = panel or {}
    return {
        "material_id": panel.get("_material_id"),
        "page_index": panel.get("_page_index", 1),
        "fact": fact,
    }


def _value_of(panel: dict | None, name: str) -> tuple[dict | None, str | None]:
    if panel is None:
        return None, None
    item = _find_field(panel, name)
    if item is None:
        return None, None
    return item, item.get("value")


def chk_field_pair(params: dict, ctx: dict) -> Res:
    """指定的多个字段必须出现在同一张标签上（B001 第 2 项 / R021）。"""
    names: list[str] = list(params.get("fields") or [])
    panels: list[dict] = list(ctx.get("packages") or [])
    if not panels:
        return Res(False, "PACKAGE_MISSING", "未提交包装实拍图。", [])
    holders: dict[str, set[str]] = {}
    for name in names:
        holders[name] = {str(p.get("panel_id")) for p in panels if _has_field(p, name)}
    absent = [name for name in names if not holders[name]]
    if absent:
        incomplete = [p for p in panels if p.get("region_complete") is False]
        if incomplete:
            return Res(
                None,
                "FIELD_REGION_INCOMPLETE",
                f"字段「{'、'.join(absent)}」所在区域不完整或不可读，无法确认是否缺失。",
                [_ev(incomplete[0], "标签区域不完整，无法确认缺失字段")],
            )
        return Res(
            False,
            "FIELD_MISSING",
            f"包装标签上缺少字段：{'、'.join(absent)}。",
            [_ev(panels[0], "标签可见区域内未见该字段")],
        )
    common = set.intersection(*(holders[name] for name in names))
    if not common:
        return Res(
            False,
            "FIELDS_SPLIT",
            "型号与材料编号分布在不同的标签上，不满足“同一张标签”的要求。",
            [_ev(panels[0], "多个字段分散在不同标签块")],
        )
    ctx["target_panel_id"] = sorted(common)[0]
    return Res(True, "OK", "型号与材料编号位于同一张标签。", [])


def chk_model_matches(params: dict, ctx: dict) -> Res:
    panel = _panel_of(ctx)
    field_name = params.get("field", "型号")
    item, value = _value_of(panel, field_name)
    if item is None or item.get("status") == "missing":
        return Res(False, "FIELD_MISSING", f"包装标签缺少「{field_name}」字段。", [_ev(panel, "未见型号字段")])
    if item.get("status") == "unreadable" or not value:
        return Res(None, "MODEL_UNREADABLE", "包装上的型号不可读，无法确认是否与申报一致。", [_ev(panel, "型号区域模糊")])
    declared = (ctx.get("declared") or {}).get("declared_model")
    if not declared:
        return Res(None, "DECLARED_MODEL_MISSING", "申报信息缺少 declared_model，无法比对型号。", [])
    if normalize_model_key(str(value)) != normalize_model_key(str(declared)):
        return Res(
            False,
            "MODEL_MISMATCH",
            f"包装型号「{value}」与申报型号「{declared}」不一致。",
            [_ev(panel, f"型号：{value}")],
        )
    return Res(True, "OK", "包装型号与申报型号一致。", [_ev(panel, f"型号：{value}")])


def chk_number_format(params: dict, ctx: dict) -> Res:
    panel = _panel_of(ctx)
    field_name = params.get("field", "材料编号")
    pattern = params.get("pattern", r"QLAB-[0-9]{6}")
    item, value = _value_of(panel, field_name)
    if item is None or item.get("status") == "missing":
        return Res(False, "FIELD_MISSING", f"包装标签缺少「{field_name}」字段。", [_ev(panel, "未见材料编号")])
    if item.get("status") == "unreadable" or not value:
        return Res(None, "NUMBER_UNREADABLE", "材料编号不可读，无法核对格式。", [_ev(panel, "编号区域模糊")])
    normalized = normalize_number(str(value))
    if not matches_format(normalized, pattern):
        return Res(
            False,
            "NUMBER_FORMAT_INVALID",
            f"材料编号「{value}」不符 `QLAB-` 加 6 位数字的格式。",
            [_ev(panel, f"材料编号：{value}")],
        )
    return Res(True, "OK", "材料编号格式合法。", [_ev(panel, f"材料编号：{value}")])


def chk_carrier(params: dict, ctx: dict) -> Res:
    """载体规则：>= 阈值须印制/粘贴；< 阈值可用附签但必须有可见连接关系。"""
    declared = ctx.get("declared") or {}
    size = declared.get("package_longest_edge_mm")
    if size is None:
        return Res(None, "SIZE_UNKNOWN", "申报信息缺少包装最长边尺寸，无法判定标签载体是否合规。", [])
    threshold_param = params.get("threshold_param", "small_package_threshold_mm")
    override = params.get("threshold_mm")
    threshold = override if override is not None else (ctx.get("parameters") or {}).get(threshold_param)
    if threshold is None:
        return Res(None, "PARAMETER_MISSING", f"规则参数缺少 {threshold_param}。", [])
    panel = _panel_of(ctx)
    if panel is None:
        return Res(False, "PACKAGE_MISSING", "未提交包装实拍图。", [])
    carrier = panel.get("carrier") or {}
    carrier_type = carrier.get("type")
    connected = carrier.get("connection_visible")

    try:
        size_value, threshold_value = Decimal(str(size)), Decimal(str(threshold))
    except Exception:  # noqa: BLE001 - 申报尺寸不是数字时无法比较
        return Res(None, "SIZE_UNKNOWN", "申报的包装尺寸不是有效数值，无法判定载体。", [])

    if size_value >= threshold_value:
        if carrier_type in ("printed", "sticker"):
            return Res(True, "OK", "尺寸不小于阈值，标签印制或粘贴在外包装上。", [_ev(panel, f"载体：{carrier_type}")])
        if carrier_type == "tag":
            return Res(
                False,
                "WRONG_CARRIER",
                f"包装最长边 {size}mm 不小于 {threshold}mm，标签须印制或粘贴在外包装上，不能使用附签。",
                [_ev(panel, "附签挂在包装外侧")],
            )
        return Res(None, "CARRIER_UNKNOWN", "无法确认标签的载体形式。", [_ev(panel, "载体不可辨认")])

    if carrier_type in ("printed", "sticker"):
        return Res(True, "OK", "小包装允许印制或粘贴标签。", [_ev(panel, f"载体：{carrier_type}")])
    if carrier_type == "tag":
        if connected is True:
            return Res(True, "OK", "小包装使用附签，且实拍显示附签与包装的连接关系。", [_ev(panel, "附签与包装连接可见")])
        if connected is False:
            return Res(
                False,
                "TAG_NOT_CONNECTED",
                "小包装使用附签，但实拍未显示附签与包装的连接关系。",
                [_ev(panel, "连接关系不可见")],
            )
        return Res(None, "TAG_CONNECTION_UNKNOWN", "无法确认附签与包装的连接关系。", [_ev(panel, "连接处不可辨认")])
    return Res(None, "CARRIER_UNKNOWN", "无法确认标签的载体形式。", [_ev(panel, "载体不可辨认")])


def _first_document(ctx: dict) -> dict | None:
    docs = ctx.get("documents") or []
    return docs[0] if docs else None


def chk_doc_fields(params: dict, ctx: dict) -> Res:
    doc = _first_document(ctx)
    if doc is None:
        return Res(False, "DOC_MISSING", "未提交关联证明文件。", [])
    names: list[str] = list(params.get("fields") or [])
    missing: list[str] = []
    unreadable: list[str] = []
    for name in names:
        item = _find_field(doc, name)
        if item is None or item.get("status") == "missing":
            missing.append(name)
        elif item.get("status") == "unreadable" or not item.get("value"):
            unreadable.append(name)
    if missing:
        return Res(
            False,
            "DOC_FIELD_MISSING",
            f"证明文件缺少字段：{'、'.join(missing)}。",
            [_ev(doc, "证明文件可见区域内未见该字段")],
        )
    if unreadable:
        return Res(
            None,
            "DOC_FIELD_UNREADABLE",
            f"证明文件字段不可读：{'、'.join(unreadable)}。",
            [_ev(doc, "证明文件字段模糊")],
        )
    return Res(True, "OK", "证明文件字段齐全。", [_ev(doc, "材料编号/覆盖型号/有效期齐备")])


def chk_doc_number_match(params: dict, ctx: dict) -> Res:
    doc = _first_document(ctx)
    if doc is None:
        return Res(False, "DOC_MISSING", "未提交关联证明文件。", [])
    panel = _panel_of(ctx)
    panel_item, package_number = _value_of(panel, params.get("package_field", "材料编号"))
    doc_item, doc_number = _value_of(doc, params.get("doc_field", "材料编号"))
    if panel_item is None or panel_item.get("status") == "missing":
        return Res(False, "NUMBER_MISSING", "包装上的材料编号缺失，无法与证明文件核对。", [_ev(panel, "包装未见材料编号")])
    if panel_item.get("status") == "unreadable" or not package_number:
        return Res(None, "NUMBER_UNREADABLE", "包装上的材料编号不可读，无法与证明文件核对。", [_ev(panel, "编号区域模糊")])
    if doc_item is None or not doc_number or doc_item.get("status") == "unreadable":
        return Res(None, "DOC_NUMBER_UNREADABLE", "证明文件上的材料编号不可读。", [_ev(doc, "证明文件编号模糊")])
    if normalize_number(str(package_number)) != normalize_number(str(doc_number)):
        return Res(
            False,
            "NUMBER_MISMATCH",
            f"包装编号「{package_number}」与证明文件编号「{doc_number}」不一致。",
            [_ev(panel, f"包装编号：{package_number}"), _ev(doc, f"证明编号：{doc_number}")],
        )
    return Res(True, "OK", "包装与证明文件的材料编号一致。", [_ev(doc, f"材料编号：{doc_number}")])


def chk_doc_covers_model(params: dict, ctx: dict) -> Res:
    doc = _first_document(ctx)
    if doc is None:
        return Res(False, "DOC_MISSING", "未提交关联证明文件。", [])
    item, value = _value_of(doc, params.get("field", "覆盖型号"))
    if item is None:
        return Res(False, "DOC_FIELD_MISSING", "证明文件缺少「覆盖型号」字段。", [_ev(doc, "未见覆盖型号")])
    if item.get("status") == "unreadable" or not value:
        return Res(None, "DOC_MODEL_UNREADABLE", "证明文件的覆盖型号不可读。", [_ev(doc, "覆盖型号模糊")])
    declared = (ctx.get("declared") or {}).get("declared_model")
    if not declared:
        return Res(None, "DECLARED_MODEL_MISSING", "申报信息缺少 declared_model。", [])
    if any(ch in str(value) for ch in "*＊×…" ) or "全部型号" in str(value):
        return Res(
            False,
            "DOC_MODEL_WILDCARD",
            f"覆盖型号「{value}」使用通配符或系列简称，不能替代完整型号。",
            [_ev(doc, f"覆盖型号：{value}")],
        )
    models = split_multi(str(value))
    if not any(normalize_model_key(model) == normalize_model_key(str(declared)) for model in models):
        return Res(
            False,
            "DOC_MODEL_NOT_COVERED",
            f"覆盖型号「{value}」未包含申报型号「{declared}」。",
            [_ev(doc, f"覆盖型号：{value}")],
        )
    return Res(True, "OK", "证明文件覆盖申报型号。", [_ev(doc, f"覆盖型号：{value}")])


def chk_doc_dates(params: dict, ctx: dict) -> Res:
    doc = _first_document(ctx)
    if doc is None:
        return Res(False, "DOC_MISSING", "未提交关联证明文件。", [])
    start_item, start = _value_of(doc, params.get("start_field", "有效起始日"))
    end_item, end = _value_of(doc, params.get("end_field", "有效截止日"))
    if start_item is None or end_item is None:
        return Res(False, "DOC_FIELD_MISSING", "证明文件缺少有效起始日或截止日。", [_ev(doc, "有效期字段缺失")])
    if start_item.get("status") == "missing" or end_item.get("status") == "missing":
        return Res(False, "DOC_FIELD_MISSING", "证明文件缺少有效起始日或截止日。", [_ev(doc, "有效期字段缺失")])
    if start_item.get("status") == "unreadable" or end_item.get("status") == "unreadable":
        return Res(None, "DOC_DATE_UNREADABLE", "证明文件有效期不可读。", [_ev(doc, "有效期模糊")])
    if not is_valid_date(start) or not is_valid_date(end):
        return Res(
            False,
            "DOC_DATE_INVALID",
            f"证明文件有效期不是合法公历日期：{start} ~ {end}。",
            [_ev(doc, f"有效期：{start} ~ {end}")],
        )
    if parse_date(start) > parse_date(end):
        return Res(
            False,
            "DOC_DATE_ORDER_BAD",
            f"证明文件有效起始日 {start} 晚于截止日 {end}。",
            [_ev(doc, f"有效期：{start} ~ {end}")],
        )
    review = ctx.get("review_date")
    if not is_valid_date(review):
        return Res(None, "REVIEW_DATE_INVALID", "审核基准日期缺失或非法。", [])
    if not date_window_ok(review, start, end):
        return Res(
            False,
            "DOC_EXPIRED",
            f"审核日 {review} 不在证明文件有效期 {start} ~ {end} 内。",
            [_ev(doc, f"有效期：{start} ~ {end}")],
        )
    return Res(True, "OK", "证明文件在审核日有效。", [_ev(doc, f"有效期：{start} ~ {end}")])


def chk_material_conflict(params: dict, ctx: dict) -> Res:
    """同对象存在多份有效材料且互相矛盾 → 冲突（转 ambiguous，优先于一般违规）。"""
    numbers: dict[str, list[dict]] = {}
    for panel in ctx.get("packages") or []:
        item = _find_field(panel, "材料编号")
        if item and item.get("value"):
            key = normalize_number(str(item["value"]))
            numbers.setdefault(key, []).append(panel)
    if len(numbers) > 1:
        detail = "、".join(sorted(numbers))
        return Res(
            False,
            "MATERIAL_CONFLICT",
            f"同一包装上的多份有效标签给出不同材料编号（{detail}），材料互相矛盾。",
            [_ev(panel, f"材料编号：{item.get('value')}")
             for panels in numbers.values() for panel in panels[:1]
             for item in [_find_field(panel, "材料编号")] if item],
        )

    ranges: dict[str, set[tuple[str, str]]] = {}
    for doc in ctx.get("documents") or []:
        _, number = _value_of(doc, "材料编号")
        _, start = _value_of(doc, "有效起始日")
        _, end = _value_of(doc, "有效截止日")
        if number and start and end:
            ranges.setdefault(normalize_number(str(number)), set()).add((str(start), str(end)))
    for number, windows in ranges.items():
        if len(windows) > 1:
            detail = "、".join(f"{a}~{b}" for a, b in sorted(windows))
            return Res(
                False,
                "MATERIAL_CONFLICT",
                f"材料编号 {number} 存在多份未作废且有效期不同的证明文件（{detail}）。",
                [],
            )
    return Res(True, "OK", "未发现同对象材料冲突。", [])


CHECKS = {
    "field_pair": chk_field_pair,
    "model_matches": chk_model_matches,
    "number_format": chk_number_format,
    "carrier": chk_carrier,
    "doc_fields": chk_doc_fields,
    "doc_number_match": chk_doc_number_match,
    "doc_covers_model": chk_doc_covers_model,
    "doc_dates": chk_doc_dates,
    "material_conflict": chk_material_conflict,
}


# --------------------------------------------------------------------------
# 6. F03 字段完整性与格式 / F07 参数与数值关系
# --------------------------------------------------------------------------

_BATCH_RE = re.compile(r"^([0-9]{8})-([0-9]{3})$")
_QUANTITY_RE = re.compile(r"^([1-9][0-9]*)件$")
_CAPACITY_RE = re.compile(r"^([0-9]+(?:\.[0-9]+)?)\s*(ml|l)$")
_WEIGHT_RE = re.compile(r"^([0-9]+(?:\.[0-9]+)?)\s*([a-z]+)$")
_RANGE_RE = re.compile(
    r"^([0-9]+(?:\.[0-9]+)?)\s*([a-z]+)?\s*[-~至]\s*([0-9]+(?:\.[0-9]+)?)\s*([a-z]+)?$"
)
_PERCENT_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*%")


def _locate(ctx: dict, name: str) -> tuple[dict | None, dict | None]:
    """在包装各块的字段里找第一个同名字段（F03 的字段不要求与型号同块）。"""
    for panel in ctx.get("packages") or []:
        item = _find_field(panel, name)
        if item is not None:
            return panel, item
    return None, None


def _readable(panel: dict | None, item: dict | None, name: str) -> Res | None:
    """统一处理“缺失/不可读”，返回 Res 表示需要短路；返回 None 表示可以继续。"""
    if item is None or item.get("status") == "missing":
        return Res(False, "FIELD_MISSING", f"包装缺少「{name}」字段。", [_ev(panel, f"未见{name}")])
    if item.get("status") == "unreadable" or item.get("value") in (None, ""):
        return Res(None, "FIELD_UNREADABLE", f"「{name}」不可读，无法核对。", [_ev(panel, f"{name}模糊")])
    return None


def chk_batch_code(params: dict, ctx: dict) -> Res:
    name = params.get("field", "批次号")
    panel, item = _locate(ctx, name)
    blocked = _readable(panel, item, name)
    if blocked:
        return blocked
    value = str(item["value"]).strip()
    matched = _BATCH_RE.match(value)
    if not matched:
        return Res(
            False,
            "BATCH_FORMAT_INVALID",
            f"批次号「{value}」不是“8 位日期 + 半角连字符 + 3 位流水号”的结构。",
            [_ev(panel, f"{name}：{value}")],
        )
    date_part = matched.group(1)
    iso = f"{date_part[:4]}-{date_part[4:6]}-{date_part[6:]}"
    if not is_valid_date(iso):
        return Res(
            False,
            "BATCH_DATE_INVALID",
            f"批次号「{value}」中的日期 {iso} 不是真实公历日期。",
            [_ev(panel, f"{name}：{value}")],
        )
    return Res(True, "OK", f"批次号「{value}」结构合法。", [_ev(panel, f"{name}：{value}")])


def chk_quantity_text(params: dict, ctx: dict) -> Res:
    name = params.get("field", "件数")
    panel, item = _locate(ctx, name)
    blocked = _readable(panel, item, name)
    if blocked:
        return blocked
    value = str(item["value"]).strip()
    if not _QUANTITY_RE.match(value):
        return Res(
            False,
            "QUANTITY_FORMAT_INVALID",
            f"件数「{value}」不是不带小数点的正整数后接“件”。",
            [_ev(panel, f"{name}：{value}")],
        )
    return Res(True, "OK", f"件数「{value}」格式合法。", [_ev(panel, f"{name}：{value}")])


def chk_url_format(params: dict, ctx: dict) -> Res:
    name = params.get("field", "支持地址")
    panel, item = _locate(ctx, name)
    blocked = _readable(panel, item, name)
    if blocked:
        return blocked
    value = str(item["value"]).strip()
    if not value.lower().startswith("https://"):
        return Res(
            False,
            "URL_SCHEME_INVALID",
            f"支持地址「{value}」未以 https:// 开头。",
            [_ev(panel, f"{name}：{value}")],
        )
    host = re.split(r"[/?#]", value[len("https://"):])[0].strip()
    if not host or " " in host:
        return Res(
            False,
            "URL_HOST_EMPTY",
            f"支持地址「{value}」缺少非空主机名。",
            [_ev(panel, f"{name}：{value}")],
        )
    return Res(True, "OK", f"支持地址「{value}」满足协议与主机名要求。", [_ev(panel, f"{name}：{value}")])


def chk_date_pair_order(params: dict, ctx: dict) -> Res:
    start_name = params.get("start_field", "启用日")
    end_name = params.get("end_field", "截止日")
    start_panel, start_item = _locate(ctx, start_name)
    end_panel, end_item = _locate(ctx, end_name)
    if start_item is None or end_item is None:
        missing = start_name if start_item is None else end_name
        panel = start_panel or end_panel
        return Res(
            False,
            "DATE_PAIR_INCOMPLETE",
            f"只给出了「{missing}」，而规则要求同时给出启用日与截止日。",
            [_ev(panel, f"仅见{start_name if start_item is not None else end_name}")],
        )
    if start_item.get("status") in ("unreadable", "missing") or end_item.get("status") in ("unreadable", "missing"):
        return Res(None, "DATE_UNREADABLE", "启用日或截止日不可读。", [_ev(start_panel, "日期模糊")])
    start, end = str(start_item["value"]), str(end_item["value"])
    if not is_valid_date(start) or not is_valid_date(end):
        return Res(
            False,
            "DATE_INVALID",
            f"启用日/截止日不是合法公历日期：{start} / {end}。",
            [_ev(start_panel, f"{start_name}：{start}"), _ev(end_panel, f"{end_name}：{end}")],
        )
    if parse_date(start) > parse_date(end):
        return Res(
            False,
            "DATE_ORDER_BAD",
            f"启用日 {start} 晚于截止日 {end}。",
            [_ev(start_panel, f"{start_name}：{start}"), _ev(end_panel, f"{end_name}：{end}")],
        )
    return Res(True, "OK", f"启用日 {start} 不晚于截止日 {end}。", [_ev(start_panel, f"{start_name}：{start}")])


def chk_bilingual_fields(params: dict, ctx: dict) -> Res:
    names: list[str] = list(params.get("fields") or ["产品名称", "Product Name"])
    missing: list[str] = []
    unreadable: list[str] = []
    panels: list[dict] = []
    for name in names:
        panel, item = _locate(ctx, name)
        if item is None or item.get("status") == "missing":
            missing.append(name)
        elif item.get("status") == "unreadable":
            unreadable.append(name)
        elif not str(item.get("value") or "").strip():
            missing.append(name)
        else:
            panels.append(panel)
    if missing:
        return Res(
            False,
            "BILINGUAL_FIELD_MISSING",
            f"双语包装缺少非空字段：{'、'.join(missing)}。",
            [_ev(panels[0] if panels else None, "双语字段不成对")],
        )
    if unreadable:
        return Res(
            None,
            "BILINGUAL_FIELD_UNREADABLE",
            f"双语包装字段不可读：{'、'.join(unreadable)}。",
            [_ev(panels[0] if panels else None, "字段模糊")],
        )
    return Res(True, "OK", "双语版本的两个名称字段都存在且非空。", [_ev(panels[0], "产品名称 / Product Name")])


def _parse_capacity(value: str) -> tuple[Decimal | None, str | None]:
    matched = _CAPACITY_RE.match(value.strip().lower())
    if not matched:
        return None, None
    number, unit = Decimal(matched.group(1)), matched.group(2)
    return (number * 1000 if unit == "l" else number), unit


def chk_capacity_match(params: dict, ctx: dict) -> Res:
    name = params.get("field", "容量")
    declared_key = params.get("declared", "declared_capacity_ml")
    panel, item = _locate(ctx, name)
    blocked = _readable(panel, item, name)
    if blocked:
        return blocked
    declared = (ctx.get("declared") or {}).get(declared_key)
    if declared is None:
        return Res(None, "DECLARED_CAPACITY_MISSING", "申报信息缺少 declared_capacity_ml，无法核对容量。", [])
    value = str(item["value"]).strip()
    amount, unit = _parse_capacity(value)
    if unit is None:
        return Res(
            False,
            "CAPACITY_FORMAT_INVALID",
            f"容量「{value}」不是 mL 或 L 的数值表达，规则不允许其他单位。",
            [_ev(panel, f"{name}：{value}")],
        )
    try:
        declared_amount = Decimal(str(declared))
    except Exception:  # noqa: BLE001
        return Res(None, "DECLARED_CAPACITY_INVALID", "申报容量不是有效数值。", [])
    if amount != declared_amount:
        return Res(
            False,
            "CAPACITY_MISMATCH",
            f"包装容量 {value}（={amount} mL）与申报容量 {declared_amount} mL 不一致。",
            [_ev(panel, f"{name}：{value}")],
        )
    return Res(True, "OK", f"包装容量 {value} 与申报一致。", [_ev(panel, f"{name}：{value}")])


def _parse_weight(value: str) -> tuple[Decimal | None, str | None]:
    matched = _WEIGHT_RE.match(value.strip().lower())
    if not matched:
        return None, None
    number, unit = Decimal(matched.group(1)), matched.group(2)
    if unit not in ("g", "kg"):
        return None, unit
    return (number * 1000 if unit == "kg" else number), unit


def chk_weights_order(params: dict, ctx: dict) -> Res:
    net_name = params.get("net", "净重")
    gross_name = params.get("gross", "总重")
    net_panel, net_item = _locate(ctx, net_name)
    gross_panel, gross_item = _locate(ctx, gross_name)
    if net_item is None and gross_item is None:
        return Res(False, "FIELD_MISSING", f"包装未给出「{net_name}」「{gross_name}」。", [])
    if net_item is None or gross_item is None:
        # 规则前提是“同时给出”；只有一项时本条不产生约束（与 R017 的“只给一端不满足”不同）
        return Res(True, "OK", f"包装只给出{net_name if net_item is not None else gross_name}，本条不约束。", [])
    if net_item.get("status") in ("unreadable", "missing") or gross_item.get("status") in ("unreadable", "missing"):
        return Res(None, "WEIGHT_UNREADABLE", "净重或总重不可读。", [_ev(net_panel, "重量模糊")])
    net, net_unit = _parse_weight(str(net_item["value"]))
    gross, gross_unit = _parse_weight(str(gross_item["value"]))
    if net_unit not in ("g", "kg") or gross_unit not in ("g", "kg"):
        return Res(
            False,
            "WEIGHT_UNIT_INVALID",
            f"净重/总重使用了非 g/kg 单位：{net_item['value']} / {gross_item['value']}。",
            [_ev(net_panel, f"{net_name}：{net_item['value']}")],
        )
    if net is None or gross is None:
        return Res(False, "WEIGHT_FORMAT_INVALID", "净重或总重不是有效数值。", [_ev(net_panel, "重量格式非法")])
    if net <= 0 or gross <= 0:
        return Res(
            False,
            "WEIGHT_NOT_POSITIVE",
            f"净重/总重须为正数，当前为 {net}g / {gross}g。",
            [_ev(net_panel, f"{net_name}：{net_item['value']}"), _ev(gross_panel, f"{gross_name}：{gross_item['value']}")],
        )
    if net > gross:
        return Res(
            False,
            "WEIGHT_ORDER_BAD",
            f"净重 {net}g 大于总重 {gross}g。",
            [_ev(net_panel, f"{net_name}：{net_item['value']}"), _ev(gross_panel, f"{gross_name}：{gross_item['value']}")],
        )
    return Res(True, "OK", f"净重 {net}g 不大于总重 {gross}g。", [_ev(net_panel, f"{net_name}：{net_item['value']}")])


def chk_height_range(params: dict, ctx: dict) -> Res:
    name = params.get("field", "可调高度")
    declared_key = params.get("declared", "declared_height_cm")
    panel, item = _locate(ctx, name)
    blocked = _readable(panel, item, name)
    if blocked:
        return blocked
    declared = (ctx.get("declared") or {}).get(declared_key)
    if declared is None:
        return Res(None, "DECLARED_HEIGHT_MISSING", "申报信息缺少 declared_height_cm。", [])
    value = str(item["value"]).strip().lower()
    matched = _RANGE_RE.match(value)
    if not matched:
        return Res(
            False,
            "RANGE_FORMAT_INVALID",
            f"可调高度「{item['value']}」不是“下限-上限 单位”的区间表达。",
            [_ev(panel, f"{name}：{item['value']}")],
        )
    low, low_unit, high, high_unit = matched.groups()
    unit = (high_unit or low_unit or "cm").lower()
    if unit not in ("cm", "mm"):
        return Res(
            False,
            "RANGE_UNIT_INVALID",
            f"可调高度使用了非 cm/mm 单位：{unit}。",
            [_ev(panel, f"{name}：{item['value']}")],
        )
    factor = Decimal(1) if unit == "cm" else Decimal("0.1")
    low_cm, high_cm = Decimal(low) * factor, Decimal(high) * factor
    target = Decimal(str(declared))
    if low_cm > high_cm:
        return Res(False, "RANGE_ORDER_BAD", f"可调高度区间 {low}~{high} 上下限倒置。", [_ev(panel, f"{name}：{item['value']}")])
    if not (low_cm <= target <= high_cm):
        return Res(
            False,
            "RANGE_NOT_CONTAIN",
            f"可调高度 {low_cm}~{high_cm}cm 未包含申报值 {target}cm。",
            [_ev(panel, f"{name}：{item['value']}")],
        )
    return Res(True, "OK", f"可调高度区间包含申报值 {target}cm。", [_ev(panel, f"{name}：{item['value']}")])


def chk_percentages_sum(params: dict, ctx: dict) -> Res:
    name = params.get("field", "填充物")
    expected = Decimal(str(params.get("expected_sum", 100)))
    expected_count = int(params.get("expected_count", 3))
    panel, item = _locate(ctx, name)
    blocked = _readable(panel, item, name)
    if blocked:
        return blocked
    value = str(item["value"])
    numbers = [Decimal(x) for x in _PERCENT_RE.findall(value)]
    if len(numbers) != expected_count:
        return Res(
            False,
            "PERCENT_COUNT_INVALID",
            f"三类填充物应恰好给出 {expected_count} 个百分比，实际 {len(numbers)} 个（缺失值不得当作零）。",
            [_ev(panel, f"{name}：{value}")],
        )
    if any(n < 0 or n > 100 for n in numbers):
        return Res(False, "PERCENT_OUT_OF_RANGE", f"百分比超出 0—100：{numbers}。", [_ev(panel, f"{name}：{value}")])
    total = sum(numbers, Decimal(0))
    if total != expected:
        return Res(
            False,
            "PERCENT_SUM_INVALID",
            f"三类填充物百分比合计为 {total}%，不等于 {expected}%。",
            [_ev(panel, f"{name}：{value}")],
        )
    return Res(True, "OK", f"三类填充物百分比合计恰好 {expected}%。", [_ev(panel, f"{name}：{value}")])


def chk_two_face_weights(params: dict, ctx: dict) -> Res:
    name = params.get("field", "标称重量")
    faces: list[str] = list(params.get("faces") or ["front", "back"])
    ratio = Decimal(str(params.get("ratio", "0.01")))
    located: dict[str, tuple[dict, dict]] = {}
    for panel in ctx.get("packages") or []:
        face = panel.get("_face_id")
        item = _find_field(panel, name)
        if face in faces and item is not None and face not in located:
            located[face] = (panel, item)
    if len(located) < 2:
        got = "、".join(sorted(located)) or "无"
        return Res(None, "WEIGHT_FACE_MISSING", f"未能同时取得正面与背面的标称重量（仅见：{got}）。", [])
    weights: dict[str, Decimal] = {}
    for face in faces:
        panel, item = located[face]
        if item.get("status") in ("unreadable", "missing"):
            return Res(None, "WEIGHT_UNREADABLE", f"{face} 面的标称重量不可读。", [_ev(panel, f"{name}模糊")])
        amount, unit = _parse_weight(str(item["value"]))
        if unit not in ("g", "kg") or amount is None:
            return Res(
                False,
                "WEIGHT_UNIT_INVALID",
                f"{face} 面标称重量「{item['value']}」不是 g/kg 表达。",
                [_ev(panel, f"{name}：{item['value']}")],
            )
        weights[face] = amount
    if any(w <= 0 for w in weights.values()):
        return Res(False, "WEIGHT_NOT_POSITIVE", f"标称重量须大于零：{weights}。", [])
    front, back = weights[faces[0]], weights[faces[1]]
    larger = max(front, back)
    if abs(front - back) > larger * ratio:
        return Res(
            False,
            "WEIGHT_DIFF_EXCEEDS",
            f"正面 {front}g 与背面 {back}g 相差 {abs(front - back)}g，超过较大值的 {ratio:.0%}。",
            [_ev(located[faces[0]][0], f"{name}：{front}g"), _ev(located[faces[1]][0], f"{name}：{back}g")],
        )
    return Res(True, "OK", f"正面 {front}g 与背面 {back}g 相差不超过 {ratio:.0%}。", [_ev(located[faces[0]][0], f"{name}：{front}g")])


def chk_use_within_days(params: dict, ctx: dict) -> Res:
    name = params.get("field", "生产日期")
    days = int(params.get("days", 30))
    declared = ctx.get("declared") or {}
    review = ctx.get("review_date")
    if not is_valid_date(review):
        return Res(None, "REVIEW_DATE_INVALID", "审核基准日期缺失或非法。", [])
    production = declared.get("production_date")
    panel, item = _locate(ctx, name)
    if production is None and item is not None and item.get("status") == "value":
        production = item.get("value")
    if production is None:
        if item is not None and item.get("status") == "unreadable":
            return Res(None, "PRODUCTION_DATE_UNREADABLE", "生产日期不可读。", [_ev(panel, "生产日期模糊")])
        return Res(None, "PRODUCTION_DATE_MISSING", "无法确定生产日期。", [])
    if not is_valid_date(production):
        return Res(False, "PRODUCTION_DATE_INVALID", f"生产日期「{production}」不是合法公历日期。", [_ev(panel, f"{name}：{production}")])
    deadline = add_days(production, days)
    if parse_date(review) < parse_date(production):
        return Res(
            False,
            "REVIEW_BEFORE_PRODUCTION",
            f"审核日 {review} 早于生产日 {production}。",
            [_ev(panel, f"{name}：{production}")],
        )
    if parse_date(review) > parse_date(deadline):
        return Res(
            False,
            "REVIEW_TOO_LATE",
            f"审核日 {review} 晚于生产日加 {days} 天（{deadline}）。",
            [_ev(panel, f"{name}：{production}")],
        )
    return Res(True, "OK", f"审核日 {review} 落在 {production} 起 {days} 天内。", [_ev(panel, f"{name}：{production}")])


# --------------------------------------------------------------------------
# F02 商品身份与型号：R007—R012
# --------------------------------------------------------------------------

_SEPARATORS = "、,，;；/|"


def _split_models(value: object) -> list[str]:
    """把 ``EDU-1、EDU-2`` 这类并列写成拆成型号列表（只拆分隔符，不拆空格）。"""
    text = str(value or "")
    for separator in _SEPARATORS:
        text = text.replace(separator, ",")
    return [part.strip() for part in text.split(",") if part.strip()]


def _declared_components(ctx: dict) -> list[str]:
    items = (ctx.get("declared") or {}).get("declared_component_models")
    models: list[str] = []
    for item in items or []:
        model = item.get("model") if isinstance(item, dict) else item
        if model not in (None, ""):
            models.append(str(model))
    return models


def _listed_models(ctx: dict, names: tuple[str, ...] = ("型号", "组件型号")) -> tuple[list[str], bool]:
    """包装上出现的全部型号值（含并列写法）以及是否出现不可读的型号区域。"""
    values: list[str] = []
    unreadable = False
    for panel in ctx.get("packages") or []:
        for item in panel.get("fields") or []:
            if item.get("name") not in names:
                continue
            status = item.get("status")
            if status in (None, "value") and item.get("value") not in (None, ""):
                values.extend(_split_models(item.get("value")))
            elif status not in (None, "value", "missing"):
                unreadable = True
    return values, unreadable


def chk_component_set(params: dict, ctx: dict) -> Res:
    """R008：套装外包装组件型号集合须等于申报清单（重复不增加覆盖）。"""
    panels = ctx.get("packages") or []
    declared = _declared_components(ctx)
    if not declared:
        return Res(None, "COMPONENTS_UNDECLARED", "申报信息缺少套装组件型号清单，无法核对集合。", [])
    listed, unreadable = _listed_models(ctx)
    if not listed:
        code = "COMPONENT_LIST_UNREADABLE" if unreadable else "COMPONENT_LIST_ABSENT"
        reason = "外包装上的组件型号清单不可读。" if unreadable else "外包装上未见到组件型号清单，无法确认集合。"
        return Res(None, code, reason, [_ev(panels[0], "组件型号清单区域")] if panels else [])
    if unreadable:
        return Res(None, "COMPONENT_LIST_PARTIAL", "组件型号清单只有部分可读，不能确认集合是否完整。",
                   [_ev(panels[0], "清单部分区域不可读")])
    want = {normalize_model_key(model) for model in declared}
    got = {normalize_model_key(model) for model in listed}
    if want == got:
        return Res(True, "OK", f"组件型号集合与申报一致（{len(got)} 个型号）。",
                   [_ev(panels[0], "组件型号：" + "、".join(sorted(got)))])
    details: list[str] = []
    if want - got:
        details.append("缺少 " + "、".join(sorted(want - got)))
    if got - want:
        details.append("多出 " + "、".join(sorted(got - want)))
    return Res(False, "COMPONENT_SET_MISMATCH", "套装组件型号集合与申报不一致：" + "；".join(details) + "。",
               [_ev(panels[0], "组件型号：" + "、".join(sorted(got)))])


def chk_serials(params: dict, ctx: dict) -> Res:
    """R009：申报独立销售多件时，每件须有可读且互不相同的序列号。"""
    panels = ctx.get("packages") or []
    qty = (ctx.get("declared") or {}).get("declared_quantity")
    if isinstance(qty, bool) or not isinstance(qty, int) or qty <= 1:
        return Res(None, "QUANTITY_UNKNOWN", "申报件数缺失或不是多件，无法确定应提交几个序列号。", [])
    serials: list[str] = []
    unreadable = False
    for panel in panels:
        for item in panel.get("fields") or []:
            if item.get("name") not in ("序列号", "SN"):
                continue
            status = item.get("status")
            if status in (None, "value") and item.get("value"):
                serials.append(normalize_number(str(item["value"])))
            elif status not in (None, "value", "missing"):
                unreadable = True
    if unreadable:
        return Res(None, "SERIAL_UNREADABLE", "部分序列号不可读，无法确认是否互不相同。",
                   [_ev(panels[0], "序列号区域模糊")])
    if len(serials) < qty:
        return Res(False, "SERIAL_MISSING", f"申报 {qty} 件，只见到 {len(serials)} 个可读序列号。",
                   [_ev(panels[0], f"可见序列号 {len(serials)} 个")])
    if len(set(serials)) != len(serials):
        return Res(False, "SERIAL_DUPLICATE", "存在重复序列号，各件必须互不相同。",
                   [_ev(panels[0], "序列号：" + "、".join(serials))])
    return Res(True, "OK", f"{len(serials)} 个序列号互不相同。",
               [_ev(panels[0], "序列号：" + "、".join(serials))])


def _usable(item: dict | None) -> bool:
    return item is not None and item.get("status") in (None, "value") and item.get("value") not in (None, "")


def chk_model_primary(params: dict, ctx: dict) -> Res:
    """R010：同列主型号与兼容型号时，申报型号必须匹配“主型号”。"""
    declared = (ctx.get("declared") or {}).get("declared_model")
    if not declared:
        return Res(None, "DECLARED_MODEL_MISSING", "申报信息缺少 declared_model，无法核对主型号。", [])
    primary_panel, primary = _locate(ctx, params.get("primary_field", "主型号"))
    compat_panel, compat = _locate(ctx, params.get("compat_field", "兼容型号"))
    if _usable(primary):
        if normalize_model_key(str(primary["value"])) == normalize_model_key(str(declared)):
            return Res(True, "OK", "申报型号与包装主型号一致。", [_ev(primary_panel, f"主型号：{primary['value']}")])
        return Res(False, "MODEL_MISMATCH",
                   f"包装主型号「{primary['value']}」与申报型号「{declared}」不一致。",
                   [_ev(primary_panel, f"主型号：{primary['value']}")])
    if primary is not None and primary.get("status") != "missing":
        return Res(None, "MODEL_UNREADABLE", "包装主型号不可读，无法确认是否与申报一致。",
                   [_ev(primary_panel, "主型号模糊")])
    if _usable(compat):
        listed = _split_models(compat.get("value"))
        keys = {normalize_model_key(model) for model in listed}
        if normalize_model_key(str(declared)) in keys:
            return Res(False, "MODEL_ONLY_COMPATIBLE",
                       f"申报型号「{declared}」只出现在兼容型号列表中，不满足“匹配主型号”。",
                       [_ev(compat_panel, f"兼容型号：{compat['value']}")])
        return Res(False, "MODEL_MISMATCH",
                   f"包装只列出兼容型号「{compat['value']}」，未列出申报型号「{declared}」。",
                   [_ev(compat_panel, f"兼容型号：{compat['value']}")])
    if compat is not None and compat.get("status") != "missing":
        return Res(None, "MODEL_UNREADABLE", "包装型号字段不可读。", [_ev(compat_panel, "型号模糊")])
    return Res(None, "MODEL_FIELDS_MISSING", "包装上未见到“主型号”或“兼容型号”字段，无法按主型号核对。", [])


def chk_replacement(params: dict, ctx: dict) -> Res:
    """R011：包装使用旧型号时，证明文件须写明 old_model → declared_model 的一对一替代关系。"""
    declared = ctx.get("declared") or {}
    old = declared.get("old_model")
    new = declared.get("declared_model")
    if not old or not new:
        return Res(None, "MODEL_UNDECLARED", "申报信息缺少 old_model 或 declared_model，无法判断是否使用旧型号。", [])
    package_panel, package_item = _locate(ctx, params.get("package_field", "型号"))
    if package_item is not None and package_item.get("status") not in (None, "value", "missing"):
        return Res(None, "PACKAGE_MODEL_UNREADABLE", "包装型号不可读，无法判断是否使用旧型号。",
                   [_ev(package_panel, "型号模糊")])
    package_model = package_item.get("value") if _usable(package_item) else None
    if package_model is None:
        return Res(None, "PACKAGE_MODEL_MISSING", "包装上未见到型号，无法判断是否使用旧型号。", [])
    if normalize_model_key(str(package_model)) != normalize_model_key(str(old)):
        return Res(True, "OK", "包装未使用旧型号，本条不约束。", [_ev(package_panel, f"型号：{package_model}")])

    doc = _first_document(ctx)
    if doc is None:
        return Res(None, "DOC_MISSING", "未提交证明文件，无法核对旧型号的替代关系。", [])
    item = _find_field(doc, params.get("doc_field", "覆盖型号")) or _find_field(doc, "替代关系")
    if item is None or item.get("status") == "missing":
        return Res(False, "REPLACEMENT_MISSING", "证明文件未写明旧型号与申报型号的替代关系。",
                   [_ev(doc, "未见过渡说明")])
    if item.get("status") not in (None, "value") or not item.get("value"):
        return Res(None, "REPLACEMENT_UNREADABLE", "证明文件中的覆盖型号/替代关系不可读。",
                   [_ev(doc, "替代关系模糊")])
    text = str(item["value"])
    folded = normalize_model_key(text) or ""
    has_old = normalize_model_key(str(old)) in folded
    has_new = normalize_model_key(str(new)) in folded
    has_relation = any(token in text for token in ("替代", "→", "->", "改为"))
    if not (has_old and has_new):
        return Res(False, "REPLACEMENT_INCOMPLETE",
                   f"证明文件「{text}」未同时写明旧型号「{old}」与申报型号「{new}」。",
                   [_ev(doc, f"覆盖型号：{text}")])
    if not has_relation:
        return Res(False, "REPLACEMENT_NO_RELATION",
                   f"证明文件「{text}」只并列了两个型号，未写明替代关系。",
                   [_ev(doc, f"覆盖型号：{text}")])
    return Res(True, "OK", "证明文件写明了旧型号到申报型号的替代关系。", [_ev(doc, f"覆盖型号：{text}")])


def _confusable(folded: str) -> str:
    """只把字母 O/I 折成数字 0/1，用来识别“只差形近字符”的型号。"""
    return folded.replace("o", "0").replace("i", "1")


def chk_model_strict(params: dict, ctx: dict) -> Res:
    """R012：型号含数字 0/1 时按字符身份匹配，不接受字母 O/I 代替。"""
    panel = _panel_of(ctx)
    name = params.get("field", "型号")
    item, value = _value_of(panel, name)
    blocked = _readable(panel, item, name)
    if blocked:
        return blocked
    declared = (ctx.get("declared") or {}).get("declared_model")
    if not declared:
        return Res(None, "DECLARED_MODEL_MISSING", "申报信息缺少 declared_model，无法比对型号。", [])
    left = normalize_model_key(str(value))
    right = normalize_model_key(str(declared))
    if left == right:
        return Res(True, "OK", "型号按字符身份与申报一致。", [_ev(panel, f"型号：{value}")])
    if left is not None and right is not None and _confusable(left) == _confusable(right):
        return Res(False, "MODEL_CHAR_AMBIGUOUS",
                   f"包装型号「{value}」与申报「{declared}」只在数字 0/1 与字母 O/I 上不同，按字符身份不接受。",
                   [_ev(panel, f"型号：{value}")])
    return Res(False, "MODEL_MISMATCH", f"包装型号「{value}」与申报型号「{declared}」不一致。",
               [_ev(panel, f"型号：{value}")])


CHECKS.update(
    {
        "batch_code_format": chk_batch_code,
        "quantity_text": chk_quantity_text,
        "url_format": chk_url_format,
        "date_pair_order": chk_date_pair_order,
        "bilingual_fields": chk_bilingual_fields,
        "capacity_match": chk_capacity_match,
        "weights_order": chk_weights_order,
        "height_range": chk_height_range,
        "percentages_sum": chk_percentages_sum,
        "two_face_weights": chk_two_face_weights,
        "use_within_days": chk_use_within_days,
        "component_set": chk_component_set,
        "serials": chk_serials,
        "model_primary": chk_model_primary,
        "replacement": chk_replacement,
        "model_strict": chk_model_strict,
    }
)


# --------------------------------------------------------------------------
# F06 警示与说明内容：R031—R036
# --------------------------------------------------------------------------

#: 只保留文字与数字，用于中文文案比对（去掉空格、换行、标点）。
_SQUASH_RE = re.compile(r"[\W_]+", re.UNICODE)


def _squash(text: object) -> str:
    return _SQUASH_RE.sub("", str(text or ""))


def _plain(text: object) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _texts(ctx: dict) -> list[dict]:
    return [item for item in (ctx.get("texts") or []) if item.get("text")]


def _any_unreadable_text(ctx: dict) -> bool:
    for item in _texts(ctx):
        if "{MASK}" in str(item.get("text") or ""):
            return True
    for panel in (ctx.get("packages") or []) + (ctx.get("documents") or []):
        for field in panel.get("fields") or []:
            if field.get("status") not in (None, "value", "missing"):
                return True
    return False


def _hit(ctx: dict, needle: str, *, squash: bool = True) -> dict | None:
    target = _squash(needle) if squash else _plain(needle)
    if not target:
        return None
    for item in _texts(ctx):
        hay = _squash(item["text"]) if squash else _plain(item["text"])
        if target in hay:
            return item
    return None


def _text_evidence(ctx: dict, hit: dict | None, fact: str) -> list[dict]:
    panel = _panel_of(ctx)
    material_id = (hit or {}).get("material_id") or (panel or {}).get("_material_id")
    page_index = (hit or {}).get("page_index", (panel or {}).get("_page_index", 1))
    return [{"material_id": material_id, "page_index": page_index, "fact": fact}]


def chk_text_required(params: dict, ctx: dict) -> Res:
    """R031：固定文案须完整出现（允许字符间换行，不允许缺字或只写缩写）。"""
    phrase = params.get("phrase", "")
    partials: list[str] = list(params.get("partials") or [])
    hit = _hit(ctx, phrase)
    if hit is not None:
        return Res(True, "OK", f"包装完整出现「{phrase}」。", _text_evidence(ctx, hit, f"警示语：{phrase}"))
    for partial in partials:
        partial_hit = _hit(ctx, partial)
        if partial_hit is not None:
            return Res(False, "TEXT_INCOMPLETE",
                       f"包装只出现「{partial}」，未完整出现「{phrase}」。",
                       _text_evidence(ctx, partial_hit, f"警示语：{partial}"))
    if not _texts(ctx) or _any_unreadable_text(ctx):
        return Res(None, "TEXT_UNREADABLE", f"包装文字不可读，无法确认是否出现「{phrase}」。",
                   _text_evidence(ctx, None, "警示语区域模糊"))
    return Res(False, "TEXT_MISSING", f"包装未出现「{phrase}」。", _text_evidence(ctx, None, "未见到该警示语"))


def chk_text_exclusive(params: dict, ctx: dict) -> Res:
    """R032：出现限制性文案时，不得同时出现相反的许可文案。"""
    premise = params.get("premise", "")
    forbidden = params.get("forbidden", "")
    premise_hit = _hit(ctx, premise)
    forbidden_hit = _hit(ctx, forbidden)
    if premise_hit is not None and forbidden_hit is not None:
        return Res(False, "TEXT_CONFLICT",
                   f"同一包装同时出现「{premise}」与「{forbidden}」。",
                   _text_evidence(ctx, premise_hit, f"警示语：{premise}")
                   + _text_evidence(ctx, forbidden_hit, f"警示语：{forbidden}"))
    if premise_hit is None:
        if _any_unreadable_text(ctx):
            return Res(None, "TEXT_UNREADABLE", f"无法确认包装是否出现「{premise}」。",
                       _text_evidence(ctx, None, "警示语区域模糊"))
        return Res(True, "OK", f"包装未出现「{premise}」，本条不约束。", [])
    return Res(True, "OK", f"出现「{premise}」，未见相反文案。", _text_evidence(ctx, premise_hit, f"警示语：{premise}"))


def chk_sequence_steps(params: dict, ctx: dict) -> Res:
    """R033：步骤须按序编号且不重复。"""
    steps: list[list[str]] = [[str(a), str(b)] for a, b in (params.get("steps") or [])]
    corpus = "".join(_squash(item["text"]) for item in _texts(ctx))
    if not corpus:
        return Res(None, "TEXT_UNREADABLE", "组装说明不可读，无法核对步骤顺序。",
                   _text_evidence(ctx, None, "组装说明模糊"))
    positions: list[int] = []
    for number, label in steps:
        token = number + _squash(label)
        index = corpus.find(token)
        if index < 0:
            return Res(False, "STEP_MISSING", f"组装说明缺少步骤「{number} {label}」。",
                       _text_evidence(ctx, None, f"未见步骤 {number}"))
        positions.append(index)
    for number, label in steps:
        token = number + _squash(label)
        if corpus.count(token) > 1:
            return Res(False, "STEP_DUPLICATE", f"步骤编号「{number} {label}」重复出现。",
                       _text_evidence(ctx, None, f"步骤 {number} 重复"))
    if positions != sorted(positions):
        return Res(False, "STEP_ORDER", "组装说明的步骤次序与要求不一致。",
                   _text_evidence(ctx, None, "步骤次序颠倒"))
    return Res(True, "OK", "组装说明按序给出三个步骤。", _text_evidence(ctx, None, "1 连接底座 / 2 固定主体 / 3 检查连接"))


def chk_detach_pair(params: dict, ctx: dict) -> Res:
    """R034：收纳可拆卸商品须同时给出“使用时不可拆卸”“收纳时可拆卸”，且不得互换。"""
    pair = list(params.get("phrases") or [])
    if len(pair) != 2:
        return Res(None, "SPEC_INVALID", "算子参数需给出两个条件句。", [])
    in_use, in_storage = pair
    hit_use = _hit(ctx, in_use)
    hit_storage = _hit(ctx, in_storage)
    if hit_use is not None and hit_storage is not None:
        return Res(True, "OK", "说明同时给出使用与收纳两种状态的拆卸要求。",
                   _text_evidence(ctx, hit_use, f"说明：{in_use}")
                   + _text_evidence(ctx, hit_storage, f"说明：{in_storage}"))
    if hit_use is None and hit_storage is None and _any_unreadable_text(ctx):
        return Res(None, "TEXT_UNREADABLE", "拆卸说明不可读，无法确认两个条件是否齐备。",
                   _text_evidence(ctx, None, "说明区域模糊"))
    missing = in_use if hit_use is None else in_storage
    return Res(False, "DETACH_PAIR_MISSING", f"说明缺少条件「{missing}」，或两条条件被互换。",
               _text_evidence(ctx, hit_use or hit_storage, "拆卸说明不完整"))


def chk_language_warning(params: dict, ctx: dict) -> Res:
    """R035：language_mode 与关键句一致（英文按原文大小写精确比较）。"""
    mode = (ctx.get("declared") or {}).get("language_mode")
    mapping: dict = params.get("map") or {}
    if mode not in mapping:
        return Res(None, "LANGUAGE_UNKNOWN", "申报信息缺少可识别的 language_mode，无法确定应出现哪种语言的警示句。", [])
    required = mapping[mode]
    if isinstance(required, str):
        required = [required]
    missing: list[str] = []
    hits: list[dict] = []
    for phrase in required:
        squash = not any(char.isascii() for char in phrase)
        item = _hit(ctx, phrase, squash=squash)
        if item is None:
            missing.append(phrase)
        else:
            hits.append(item)
    if missing:
        return Res(False, "WARNING_MISSING",
                   f"language_mode 为「{mode}」，但包装未出现：{'、'.join(missing)}。",
                   _text_evidence(ctx, hits[0] if hits else None, "警示句缺失"))
    return Res(True, "OK", f"包装出现了「{mode}」要求的关键句。",
               _text_evidence(ctx, hits[0] if hits else None, f"警示句：{'、'.join(required)}"))


def chk_negation_warning(params: dict, ctx: dict) -> Res:
    """R036：否定词不得缺失（“请勿倒置”不能写成“请倒置”或“倒置”）。"""
    required = params.get("required", "请勿倒置")
    weak: list[str] = list(params.get("weak") or ["请倒置", "倒置"])
    hit = _hit(ctx, required)
    if hit is not None:
        return Res(True, "OK", f"包装出现「{required}」。", _text_evidence(ctx, hit, f"警示语：{required}"))
    for phrase in weak:
        weak_hit = _hit(ctx, phrase)
        if weak_hit is not None:
            return Res(False, "NEGATION_MISSING",
                       f"包装只出现「{phrase}」，缺少否定词。",
                       _text_evidence(ctx, weak_hit, f"警示语：{phrase}"))
    if not _texts(ctx) or _any_unreadable_text(ctx):
        return Res(None, "NEGATION_UNKNOWN", "否定词区域被遮挡或模糊，无法确认。",
                   _text_evidence(ctx, None, "警示语区域模糊"))
    return Res(False, "TEXT_MISSING", f"包装未出现「{required}」。", _text_evidence(ctx, None, "未见到倒置警示"))


CHECKS.update(
    {
        "text_required": chk_text_required,
        "text_exclusive": chk_text_exclusive,
        "sequence_steps": chk_sequence_steps,
        "detach_pair": chk_detach_pair,
        "language_warning": chk_language_warning,
        "negation_warning": chk_negation_warning,
    }
)


# --------------------------------------------------------------------------- #
# F08 证明文件结构与时效：首页编号 / 覆盖型号逐项 / 作废 / 版本 / 撤回日
# --------------------------------------------------------------------------- #
def _doc_home(params: dict, ctx: dict) -> dict | None:
    """证明文件的“首页”：页号最小的一页（page_index 从 1 开始）。"""
    docs = ctx.get("documents") or []
    if not docs:
        return None
    return min(docs, key=lambda p: (int(p.get("_page_index") or 1), str(p.get("_material_id") or "")))


def _doc_texts(ctx: dict, doc: dict) -> list[str]:
    material_id = doc.get("_material_id")
    return [
        str(text.get("text") or "")
        for text in (ctx.get("texts") or [])
        if text.get("material_id") == material_id
    ]


def chk_doc_home_number(params: dict, ctx: dict) -> Res:
    """R043：证明文件**首页**须有非空“材料编号”字段；文件名/二维码/页脚流水号不能替代。"""
    doc = _doc_home(params, ctx)
    if doc is None:
        return Res(False, "DOC_MISSING", "未提交关联证明文件。", [])
    item = _find_field(doc, params.get("field", "材料编号"))
    if item is None or item.get("status") == "missing":
        if item is None and doc.get("region_complete") is False:
            return Res(None, "DOC_LAYOUT_UNKNOWN", "证明文件首页版面不完整，无法确认是否印有材料编号。",
                       [_ev(doc, "首页版面不完整")])
        return Res(False, "DOC_HOME_NUMBER_MISSING",
                   "证明文件首页没有“材料编号”字段（文件名、二维码、页脚流水号不能替代首页字段）。",
                   [_ev(doc, "首页未见材料编号字段")])
    if item.get("status") == "unreadable" or not item.get("value"):
        return Res(None, "DOC_HOME_NUMBER_UNREADABLE", "证明文件首页的材料编号不可读。",
                   [_ev(doc, "材料编号模糊")])
    return Res(True, "OK", f"证明文件首页材料编号 {item['value']}。",
               [_ev(doc, f"材料编号：{item['value']}")])


def chk_covers_listed(params: dict, ctx: dict) -> Res:
    """R045：覆盖型号须**逐项列出完整型号**并包含 declared_model；通配符/系列名/“全部型号”不满足。"""
    doc = _doc_home(params, ctx)
    if doc is None:
        return Res(False, "DOC_MISSING", "未提交关联证明文件。", [])
    item = _find_field(doc, params.get("field", "覆盖型号"))
    if item is None or item.get("status") == "missing":
        if item is None and doc.get("region_complete") is False:
            return Res(None, "COVERS_UNREADABLE", "证明文件版面不完整，无法确认覆盖型号。",
                       [_ev(doc, "版面不完整")])
        return Res(False, "COVERS_MISSING", "证明文件没有“覆盖型号”字段。", [_ev(doc, "未见覆盖型号")])
    if item.get("status") == "unreadable" or not item.get("value"):
        return Res(None, "COVERS_UNREADABLE", "证明文件的覆盖型号不可读。", [_ev(doc, "覆盖型号模糊")])
    raw = str(item.get("value"))
    if any(ch in raw for ch in "*＊×…") or any(
        word in raw for word in ("全部型号", "全型号", "所有型号", "系列", "全系")
    ):
        return Res(False, "COVERS_NOT_EXPLICIT",
                   f"覆盖型号「{raw}」使用通配符、系列名或“全部型号”，不是逐项完整型号。",
                   [_ev(doc, f"覆盖型号：{raw}")])
    if "等" in raw:
        return Res(False, "COVERS_INCOMPLETE", f"覆盖型号「{raw}」用“等”概括，未逐项列出完整型号。",
                   [_ev(doc, f"覆盖型号：{raw}")])
    declared = (ctx.get("declared") or {}).get("declared_model")
    if declared in (None, ""):
        return Res(None, "DECLARED_MODEL_MISSING", "申报信息缺少 declared_model。", [])
    models = split_multi(raw)
    if not any(normalize_model_key(model) == normalize_model_key(str(declared)) for model in models):
        return Res(False, "COVERS_NOT_INCLUDE",
                   f"覆盖型号{'、'.join(models)}未包含申报型号 {declared}。",
                   [_ev(doc, f"覆盖型号：{raw}")])
    return Res(True, "OK", f"覆盖型号已逐项列出且包含申报型号 {declared}。",
               [_ev(doc, f"覆盖型号：{raw}")])


def chk_doc_voided(params: dict, ctx: dict) -> Res:
    """R046：清晰“作废”标记 → reject（不论有效期）；模糊到无法确认 → ambiguous。"""
    doc = _doc_home(params, ctx)
    if doc is None:
        return Res(False, "DOC_MISSING", "未提交关联证明文件。", [])
    material_id = doc.get("_material_id")
    for panel in ctx.get("documents") or []:
        if panel.get("_material_id") != material_id:
            continue
        if panel.get("voided") is True:
            return Res(False, "DOC_VOIDED", "证明文件带清晰“作废”标记，不满足本条。",
                       [_ev(panel, "证明文件标注作废")])
        for name in ("作废", "状态", "标记"):
            item = _find_field(panel, name)
            if item is not None and item.get("status") == "unreadable":
                return Res(None, "DOC_VOID_UNREADABLE", f"证明文件的“{name}”标记不可读，无法确认是否作废。",
                           [_ev(panel, f"{name}：不可读")])
    texts = _doc_texts(ctx, doc)
    clear = [text for text in texts if "作废" in text and "{" not in text]
    if clear:
        return Res(False, "DOC_VOIDED", "证明文件出现清晰“作废”标记，不满足本条。",
                   [_ev(doc, clear[0])])
    fuzzy = [text for text in texts if "作废" in text]
    if fuzzy:
        return Res(None, "DOC_VOID_UNREADABLE", "证明文件上疑似“作废”标记但无法辨认。",
                   [_ev(doc, fuzzy[0])])
    return Res(True, "OK", "证明文件没有作废标记。", [_ev(doc, "未见作废标记")])


def chk_doc_version(params: dict, ctx: dict) -> Res:
    """R047：证明文件“版本”须与 required_document_version 完全一致（高低版本不自动替代）。"""
    doc = _doc_home(params, ctx)
    if doc is None:
        return Res(False, "DOC_MISSING", "未提交关联证明文件。", [])
    required = (ctx.get("declared") or {}).get("required_document_version")
    if required in (None, ""):
        return Res(None, "REQUIRED_VERSION_MISSING", "申报信息缺少 required_document_version。", [])
    item, value = _value_of(doc, params.get("field", "版本"))
    if item is None or item.get("status") == "missing":
        return Res(False, "DOC_VERSION_MISSING", "证明文件未标注“版本”。", [_ev(doc, "未见版本字段")])
    if item.get("status") == "unreadable" or not value:
        return Res(None, "DOC_VERSION_UNREADABLE", "证明文件的版本不可读。", [_ev(doc, "版本模糊")])
    if _nfkc(str(value)).strip() != _nfkc(str(required)).strip():
        return Res(False, "DOC_VERSION_MISMATCH",
                   f"证明文件版本「{value}」与申报要求「{required}」不一致。",
                   [_ev(doc, f"版本：{value}")])
    return Res(True, "OK", f"证明文件版本 {value} 与申报一致。", [_ev(doc, f"版本：{value}")])


def chk_doc_withdrawal(params: dict, ctx: dict) -> Res:
    """R048：撤回日前可按有效期判断；撤回日当天及之后 reject；撤回日早于签发日 ambiguous。"""
    doc = _doc_home(params, ctx)
    if doc is None:
        return Res(False, "DOC_MISSING", "未提交关联证明文件。", [])
    declared = ctx.get("declared") or {}
    withdrawal = declared.get("withdrawal_date")
    review = ctx.get("review_date")
    if withdrawal in (None, ""):
        return Res(True, "OK", "任务未提供撤回日期，本条无不满足项。", [_ev(doc, "未提供撤回日期")])
    if not is_valid_date(str(withdrawal)):
        return Res(False, "WITHDRAWAL_DATE_INVALID", f"撤回日期「{withdrawal}」不是合法公历日期。",
                   [_ev(doc, f"撤回日期：{withdrawal}")])
    if not is_valid_date(review):
        return Res(None, "REVIEW_DATE_INVALID", "审核基准日期缺失或非法。", [])
    _, issued = _value_of(doc, params.get("issued_field", "签发日"))
    if is_valid_date(issued) and parse_date(str(issued)) > parse_date(str(withdrawal)):
        return Res(None, "WITHDRAWAL_BEFORE_ISSUE",
                   f"撤回日期 {withdrawal} 早于签发日 {issued}，材料自相矛盾。",
                   [_ev(doc, f"撤回日 {withdrawal} 早于签发日 {issued}")])
    if parse_date(str(review)) < parse_date(str(withdrawal)):
        return Res(True, "OK", f"审核日 {review} 早于撤回日 {withdrawal}，可按有效期判断。",
                   [_ev(doc, f"撤回日期：{withdrawal}")])
    return Res(False, "DOC_WITHDRAWN", f"审核日 {review} 不早于撤回日 {withdrawal}，证明文件已撤回。",
               [_ev(doc, f"撤回日期：{withdrawal}")])


CHECKS.update(
    {
        "doc_home_number": chk_doc_home_number,
        "covers_listed": chk_covers_listed,
        "doc_voided": chk_doc_voided,
        "doc_version": chk_doc_version,
        "doc_withdrawal": chk_doc_withdrawal,
    }
)


# --------------------------------------------------------------------------- #
# F09 跨材料关系核验：三方编号 / 组件配对 / 批次区间 / 规格对应 / 附图锚点 / 主体冲突
# --------------------------------------------------------------------------- #
def _declared_pairs(ctx: dict) -> dict[str, str]:
    pairs: dict[str, str] = {}
    for item in (ctx.get("declared") or {}).get("declared_components") or []:
        if isinstance(item, dict) and item.get("component_id") and item.get("model"):
            pairs[str(item["component_id"])] = str(item["model"])
        elif isinstance(item, str) and item.strip():
            pairs[str(len(pairs) + 1)] = item.strip()
    return pairs


def chk_triple_number(params: dict, ctx: dict) -> Res:
    """R049：包装、证明首页、申报三方材料编号一致；仅两方一致不满足。"""
    declared_raw = (ctx.get("declared") or {}).get("declared_material_number")
    doc = _first_document(ctx)
    if doc is None:
        return Res(False, "DOC_MISSING", "未提交关联证明文件。", [])
    package, package_item = _locate(ctx, "材料编号")
    if package is None or package_item is None or package_item.get("status") == "missing":
        return Res(False, "PACKAGE_NUMBER_MISSING", "包装上没有材料编号，无法三方核对。",
                   [_ev(package, "包装未见材料编号")])
    doc_item, doc_value = _value_of(doc, "材料编号")
    if doc_item is None or doc_item.get("status") == "missing":
        return Res(False, "DOC_NUMBER_MISSING", "证明文件首页没有材料编号，无法三方核对。",
                   [_ev(doc, "证明文件未见材料编号")])
    if declared_raw in (None, ""):
        return Res(None, "DECLARED_NUMBER_MISSING", "申报信息缺少 declared_material_number，无法三方核对。", [])
    package_value = package_item.get("value")
    if package_item.get("status") == "unreadable" or not package_value:
        return Res(None, "PACKAGE_NUMBER_UNREADABLE", "包装上的材料编号不可读。", [_ev(package, "编号模糊")])
    if doc_item.get("status") == "unreadable" or not doc_value:
        return Res(None, "DOC_NUMBER_UNREADABLE", "证明文件上的材料编号不可读。", [_ev(doc, "编号模糊")])
    declared = str(declared_raw)
    values = {
        "包装": str(package_value),
        "证明": str(doc_value),
        "申报": declared,
    }
    keys = {normalize_number(value) for value in values.values()}
    if len(keys) > 1:
        detail = "、".join(f"{name} {value}" for name, value in values.items())
        return Res(False, "TRIPLE_NUMBER_MISMATCH", f"三方材料编号不一致（{detail}）。",
                   [_ev(package, f"包装编号：{values['包装']}"), _ev(doc, f"证明编号：{values['证明']}")])
    return Res(True, "OK", f"三方材料编号一致：{declared}。", [_ev(doc, f"材料编号：{declared}")])


def chk_component_pairs(params: dict, ctx: dict) -> Res:
    """R050：证明组件表的 component_id→型号 配对须与申报清单逐项一致（集合相同但配对不同仍不符合）。"""
    doc = _first_document(ctx)
    if doc is None:
        return Res(False, "DOC_MISSING", "未提交关联证明文件。", [])
    declared = _declared_pairs(ctx)
    if not declared:
        return Res(None, "COMPONENTS_UNDECLARED", "申报信息缺少 declared_components，无法逐项核对。", [])
    grid = doc.get("_grid") or {}
    cells = grid.get("cells") or []
    if not cells:
        for line in ctx.get('texts') or []:
            if line.get('material_id') != doc.get('_material_id') or line.get('page_index') != doc.get('_page_index'):
                continue
            match = re.fullmatch(r'\s*([A-Za-z0-9_-]+)\s*(?:→|->)\s*(.*?)\s*', line.get('text', ''))
            if match:
                component, model = match.groups()
                cells.append({'row_id': component, 'col_id': model,
                              'state': 'present' if model else 'unreadable'})
    if not cells:
        return Res(None, "COMPONENT_TABLE_MISSING", "证明文件中没有可识别的组件-型号对应表。",
                   [_ev(doc, "未见组件表")])
    pairs: dict[str, str] = {}
    unreadable: list[dict] = []
    for cell in cells:
        state = cell.get("state")
        if state == "present":
            cid, model = str(cell.get('row_id')), str(cell.get('col_id'))
            if cid not in declared or normalize_model_key(model) != normalize_model_key(declared[cid]):
                return Res(False, 'COMPONENT_PAIR_MISMATCH', f'组件 {cid} 对应 {model}，与申报不一致。',
                           [_ev(doc, f'{cid} → {model}')])
            pairs[str(cell.get("row_id"))] = str(cell.get("col_id"))
        elif state == "unreadable":
            unreadable.append(cell)
    if unreadable:
        return Res(None, "COMPONENT_CELL_UNREADABLE",
                   f"组件表有 {len(unreadable)} 个格子不可读，无法确认完整配对。",
                   [_ev(doc, "组件表存在斜纹不可读格")])
    if set(pairs) != set(declared):
        missing = sorted(set(declared) - set(pairs))
        extra = sorted(set(pairs) - set(declared))
        return Res(False, "COMPONENT_SET_MISMATCH",
                   f"组件集合不一致（缺：{missing or '无'}；多：{extra or '无'}）。",
                   [_ev(doc, "组件表集合与申报不同")])
    for cid, declared_model in declared.items():
        if normalize_model_key(pairs[cid]) != normalize_model_key(declared_model):
            return Res(False, "COMPONENT_PAIR_MISMATCH",
                       f"组件 {cid} 在证明中对应 {pairs[cid]}，而申报为 {declared_model} 仍不符合。",
                       [_ev(doc, f"{cid} → {pairs[cid]}")])
    return Res(True, "OK", "组件-型号配对与申报清单逐项一致。", [_ev(doc, "组件表配对一致")])


def _parse_interval(text: object) -> tuple[int, int] | None:
    match = re.match(r"^\s*(\d+)\s*[-~—–至到]\s*(\d+)\s*$", str(text or ""))
    if match is None:
        return None
    low, high = int(match.group(1)), int(match.group(2))
    return (low, high) if low <= high else None


def chk_batch_in_interval(params: dict, ctx: dict) -> Res:
    """R051：包装数字批次号须落在证明给出的数字闭区间内；仅非负整数，前导零不影响比较。"""
    doc = _first_document(ctx)
    if doc is None:
        return Res(False, "DOC_MISSING", "未提交关联证明文件。", [])
    package, batch_item = _locate(ctx, params.get("field", "批次号"))
    if batch_item is None or batch_item.get("status") == "missing":
        return Res(False, "BATCH_MISSING", "包装上没有批次号。", [_ev(package, "未见批次号")])
    if batch_item.get("status") == "unreadable" or not batch_item.get("value"):
        return Res(None, "BATCH_UNREADABLE", "包装批次号不可读。", [_ev(package, "批次号模糊")])
    raw = str(batch_item["value"]).strip()
    if not re.fullmatch(r"\d+", raw):
        return Res(False, "BATCH_NOT_NUMBER", f"批次号「{raw}」不是非负整数。",
                   [_ev(package, f"批次号：{raw}")])
    range_item, range_value = _value_of(doc, params.get("range_field", "批次范围"))
    interval = _parse_interval(range_value) if range_item is not None else None
    if interval is None:
        low_item, low_value = _value_of(doc, params.get("low_field", "起始批次"))
        high_item, high_value = _value_of(doc, params.get("high_field", "结束批次"))
        if low_value and high_value and str(low_value).strip().isdigit() and str(high_value).strip().isdigit():
            interval = (int(str(low_value)), int(str(high_value)))
    if interval is None:
        return Res(None, "BATCH_RANGE_UNKNOWN", "证明文件没有给出可读的批次号区间。",
                   [_ev(doc, "未见批次区间")])
    value = int(raw)
    if not (interval[0] <= value <= interval[1]):
        return Res(False, "BATCH_OUT_OF_RANGE",
                   f"批次号 {value} 不在证明给出的区间 {interval[0]}~{interval[1]} 内。",
                   [_ev(package, f"批次号：{raw}"), _ev(doc, f"批次区间：{interval[0]}~{interval[1]}")])
    return Res(True, "OK", f"批次号 {value} 在区间 {interval[0]}~{interval[1]} 内。",
               [_ev(doc, f"批次区间：{interval[0]}~{interval[1]}")])


def chk_spec_match(params: dict, ctx: dict) -> Res:
    """R052：declared_model 对应的证明规格须等于包装规格，不得借用同文件另一型号的规格。"""
    doc = _first_document(ctx)
    if doc is None:
        return Res(False, "DOC_MISSING", "未提交关联证明文件。", [])
    package = _panel_of(ctx)
    item, value = _value_of(doc, params.get("doc_field", "规格"))
    if item is None or item.get("status") == "missing":
        return Res(None, "SPEC_ROW_MISSING", "证明文件没有按型号给出的“规格”行，无法核对。",
                   [_ev(doc, "未见规格行")])
    if item.get("status") == "unreadable" or not value:
        return Res(None, "SPEC_UNREADABLE", "证明文件的规格不可读。", [_ev(doc, "规格模糊")])
    package_item, package_value = _value_of(package, params.get("package_field", "规格"))
    if package_item is None or package_item.get("status") == "missing":
        return Res(False, "PACKAGE_SPEC_MISSING", "包装上没有规格，无法与证明规格核对。",
                   [_ev(package, "包装未见规格")])
    if package_item.get("status") == "unreadable" or not package_value:
        return Res(None, "PACKAGE_SPEC_UNREADABLE", "包装规格不可读。", [_ev(package, "规格模糊")])
    if str(value).strip().casefold() != str(package_value).strip().casefold():
        return Res(False, "SPEC_MISMATCH",
                   f"证明规格「{value}」与包装规格「{package_value}」不一致。",
                   [_ev(doc, f"证明规格：{value}"), _ev(package, f"包装规格：{package_value}")])
    return Res(True, "OK", f"证明规格与包装规格一致：{value}。", [_ev(doc, f"规格：{value}")])


def chk_anchor_fields(params: dict, ctx: dict) -> Res:
    """R053：包装实拍图上的主型号与材料编号须同时与证明附图中的可见字段匹配（仅版式相似不算）。"""
    doc = _first_document(ctx)
    if doc is None:
        return Res(False, "DOC_MISSING", "未提交关联证明文件。", [])
    package = _panel_of(ctx)
    if package is None:
        return Res(False, "PACKAGE_MISSING", "没有包装实拍图。", [])
    model_item, model_value = _value_of(package, "主型号")
    if model_item is None:
        model_item, model_value = _value_of(package, "型号")
    number_item, number_value = _value_of(package, "材料编号")
    doc_model_item, doc_model = _value_of(doc, "型号")
    doc_number_item, doc_number = _value_of(doc, "材料编号")
    triples = [
        ("主型号", model_item, model_value, doc_model_item, doc_model, normalize_model_key),
        ("材料编号", number_item, number_value, doc_number_item, doc_number, normalize_number),
    ]
    for name, pkg_item, pkg_value, doc_item, doc_value, normalize in triples:
        if pkg_item is None or pkg_item.get("status") == "missing" or doc_item is None \
                or doc_item.get("status") == "missing":
            return Res(None, "ANCHOR_FIELD_MISSING", f"{name}在包装或证明附图中缺失，无法核对锚点。",
                       [_ev(package, f"包装未见{name}")])
        if pkg_item.get("status") == "unreadable" or not pkg_value \
                or doc_item.get("status") == "unreadable" or not doc_value:
            return Res(None, "ANCHOR_UNREADABLE", f"{name}在包装或证明附图中不可读。",
                       [_ev(package, f"{name}模糊")])
        if normalize(str(pkg_value)) != normalize(str(doc_value)):
            return Res(False, "ANCHOR_MISMATCH",
                       f"包装上的{name}「{pkg_value}」与证明附图「{doc_value}」不匹配。",
                       [_ev(package, f"{name}：{pkg_value}"), _ev(doc, f"证明附图{name}：{doc_value}")])
    return Res(True, "OK", "包装主型号与材料编号均与证明附图中的字段匹配。",
               [_ev(doc, f"证明附图：{doc_model} / {doc_number}")])


def chk_contact_conflict(params: dict, ctx: dict) -> Res:
    """R054：两份均未作废且编号相同的证明文件，若联系方名称不同 → 冲突（ambiguous），不得自行择优。"""
    documents = ctx.get("documents") or []
    grouped: dict[str, list[tuple[dict, dict | None]]] = {}
    for panel in documents:
        number_item = _find_field(panel, "材料编号")
        if number_item is None or not number_item.get("value"):
            continue
        contact_item = _find_field(panel, params.get("contact_field", "联系方名称"))
        key = normalize_number(str(number_item["value"]))
        grouped.setdefault(key, []).append((panel, contact_item))
    for key, entries in grouped.items():
        if len(entries) < 2:
            continue
        names: set[str] = set()
        for panel, contact_item in entries:
            if contact_item is None or contact_item.get("status") in ("missing", "unreadable") \
                    or not contact_item.get("value"):
                names.add("不可读")
                continue
            names.add(str(contact_item["value"]).strip())
        if len(names) >= 2:
            detail = "、".join(sorted(names))
            evidence = []
            for panel, contact_item in entries:
                shown = contact_item.get("value") if contact_item else "不可读"
                evidence.append(_ev(panel, f"联系方：{shown}"))
            return Res(None, "CONTACT_CONFLICT",
                       f"材料编号 {key} 的多份有效证明文件联系方不同（{detail}），材料冲突。",
                       evidence)
    return Res(True, "OK", "未发现同编号不同主体的证明文件。", [_ev(_first_document(ctx), "未发现编号冲突")])


CHECKS.update(
    {
        "triple_number": chk_triple_number,
        "component_pairs": chk_component_pairs,
        "batch_in_interval": chk_batch_in_interval,
        "spec_match": chk_spec_match,
        "anchor_fields": chk_anchor_fields,
        "contact_conflict": chk_contact_conflict,
    }
)


# --------------------------------------------------------------------------- #
# F10 适用条件与规则边界：方案择一 / 前缀随生产日 / 同级冲突 / 未定义阈值
# --------------------------------------------------------------------------- #
def chk_number_scheme(params: dict, ctx: dict) -> Res:
    """R057：编号可在包装上、也可在带连接关系的固定附签上；任一方案完整满足即可，不得拼接。"""
    panel, item = _locate(ctx, params.get("field", "材料编号"))
    if item is None or panel is None:
        return Res(False, "NUMBER_MISSING", "包装与附签上都没有材料编号。", [])
    carrier = panel.get("carrier") or {}
    kind = carrier.get("type")
    connected = carrier.get("connection_visible")
    if item.get("status") == "missing":
        return Res(False, "NUMBER_MISSING", "包装与附签上都没有材料编号。", [_ev(panel, "未见材料编号")])
    if item.get("status") == "unreadable" or not item.get("value"):
        return Res(None, "NUMBER_UNREADABLE", "材料编号不可读。", [_ev(panel, "编号模糊")])
    if kind in ("printed", "sticker"):
        return Res(True, "OK", f"材料编号直接标注在包装上：{item['value']}。",
                   [_ev(panel, f"材料编号：{item['value']}")])
    if kind == "tag":
        if connected is True:
            return Res(True, "OK", "材料编号位于固定附签，且附签与包装的连接关系清晰。",
                       [_ev(panel, f"附签材料编号：{item['value']}")])
        if connected is None:
            return Res(None, "TAG_CONNECTION_UNKNOWN", "材料编号在附签上，但无法确认附签与包装的连接关系。",
                       [_ev(panel, "附签连接不可确认")])
        return Res(False, "TAG_NOT_CONNECTED", "材料编号只在未与包装连接的附签上，两种方案都不完整。",
                   [_ev(panel, "附签未连接包装")])
    return Res(None, "CARRIER_UNKNOWN", "无法确认材料编号的载体形态。", [_ev(panel, "载体不明")])


def chk_model_prefix_by_date(params: dict, ctx: dict) -> Res:
    """R058：生产日期早于 2026-01-01 型号前缀 OLD-，当天及之后 NEW-；大小写精确。"""
    declared = ctx.get("declared") or {}
    production = declared.get("production_date")
    if not is_valid_date(production):
        return Res(None, "PRODUCTION_DATE_MISSING", "缺少合法生产日期，无法确定应使用哪个型号前缀。", [])
    package = _panel_of(ctx)
    item, model = _value_of(package, params.get("field", "型号"))
    if item is None or item.get("status") == "missing":
        return Res(False, "MODEL_MISSING", "包装上没有型号，无法核对前缀。", [_ev(package, "未见型号")])
    if item.get("status") == "unreadable" or not model:
        return Res(None, "MODEL_UNREADABLE", "包装型号不可读。", [_ev(package, "型号模糊")])
    expected = "OLD-" if parse_date(str(production)) < parse_date("2026-01-01") else "NEW-"
    if not str(model).startswith(expected):
        return Res(False, "MODEL_PREFIX_MISMATCH",
                   f"生产日期 {production} 要求型号以 {expected} 开头，实际为 {model}。",
                   [_ev(package, f"型号：{model}")])
    return Res(True, "OK", f"生产日期 {production} 对应前缀 {expected}，型号 {model} 符合。",
               [_ev(package, f"型号：{model}")])


def chk_practice_circle(params: dict, ctx: dict) -> Res:
    """R059：所有练习盒正面展示空心圆，又规定蓝色练习盒正面不得出现空心圆（同级冲突，未给优先级）。"""
    declared = ctx.get("declared") or {}
    color = str(declared.get("declared_color_version") or "")
    if "蓝" in color:
        return Res(None, "PRACTICE_CIRCLE_CONFLICT",
                   "本条要求练习盒正面展示空心圆，又规定蓝色练习盒正面不得出现空心圆；两项同级且未指定优先级，"
                   "申报为蓝色时无法同时满足。",
                   [_ev(_panel_of(ctx), f"申报颜色：{color}")])
    fronts = [panel for panel in (ctx.get("packages") or []) if (panel.get("_face_id") or "") == "front"]
    if not fronts:
        return Res(None, "FRONT_VIEW_MISSING", "没有包装正面视图，无法确认空心圆。", [])
    marks: list[dict] = []
    for panel in fronts:
        marks.extend(panel.get("_marks") or [])
    if not marks:
        return Res(None, "MARKS_UNKNOWN", "正面没有可识别的标志数据，无法确认空心圆。",
                   [_ev(fronts[0], "标志未识别")])
    circles = [
        mark for mark in marks
        if str(mark.get("shape")) == "circle" and mark.get("outline_only") is True and not mark.get("inner_text")
    ]
    if not circles:
        return Res(False, "CIRCLE_MISSING", "练习盒正面没有闭合空心圆标志。",
                   [_ev(fronts[0], "未见空心圆")])
    return Res(True, "OK", "练习盒正面展示空心圆标志。", [_ev(fronts[0], "空心圆可见")])


def chk_small_box_model(params: dict, ctx: dict) -> Res:
    """R060：较小练习盒可把型号放在附签，其他须放在外包装；本条未定义“较小”的阈值。"""
    declared = ctx.get("declared") or {}
    size = declared.get("package_longest_edge_mm")
    on_package: list[tuple[dict, dict]] = []
    on_tag: list[tuple[dict, dict]] = []
    unreadable = False
    missing = True
    for panel in ctx.get("packages") or []:
        item = _find_field(panel, params.get("field", "型号"))
        if item is None or item.get("status") == "missing":
            continue
        missing = False
        if item.get("status") == "unreadable":
            unreadable = True
            continue
        if (panel.get("carrier") or {}).get("type") == "tag":
            on_tag.append((panel, item))
        else:
            on_package.append((panel, item))
    if on_package:
        panel, item = on_package[0]
        return Res(True, "OK", f"型号标注在外包装上：{item.get('value')}。",
                   [_ev(panel, f"型号：{item.get('value')}")])
    if unreadable:
        return Res(None, "MODEL_UNREADABLE", "包装型号不可读，无法确认位置方案。", [])
    if on_tag:
        panel, item = on_tag[0]
        if (panel.get("carrier") or {}).get("connection_visible") is not True:
            return Res(False, "TAG_NOT_CONNECTED", "型号在附签上，且未显示附签与包装的连接关系。",
                       [_ev(panel, "附签未显示连接")])
        if size in (None, ""):
            return Res(None, "SIZE_UNDEFINED",
                       "型号只在附签上，而本条未定义“较小”的尺寸范围，无法判断该方案是否适用。",
                       [_ev(panel, "申报缺少包装尺寸")])
        return Res(None, "SIZE_THRESHOLD_UNDEFINED",
                   f"申报包装最长边为 {size}mm，但本条未定义“较小”的阈值，无法判断附签方案是否可用。",
                   [_ev(panel, f"包装最长边：{size}mm")])
    if missing:
        return Res(False, "MODEL_MISSING", "包装上未标注型号。", [_ev(None, "未见型号")])
    return Res(False, "MODEL_MISSING", "包装上未标注型号。", [_ev(None, "未见型号")])


CHECKS.update(
    {
        "number_scheme": chk_number_scheme,
        "model_prefix_by_date": chk_model_prefix_by_date,
        "practice_circle": chk_practice_circle,
        "small_box_model": chk_small_box_model,
    }
)
