"""[Owner: Role B] 解析标注指令 target，定位文本行或矩阵格 bbox，返回 (value, status, bbox)。

``locate_target`` 的 ``status`` 使用**标注协议**的三值词表（与 ``facts`` 字段的
``value/unreadable/missing/invalid`` 不同）：

- ``value``        目标可读且值已取到（“完整字段行”返回含字段名的原文，如 ``型号：EDU-753``）
- ``unreadable``   目标读不出，``value`` 必须为 ``None``
- ``invalid_value`` 读得出但格式违规（如 ``QLAB-75382`` 不是 ``QLAB-`` 6 位数字）

标注协议没有 ``missing``：目标字段确无时，本定位器返回 ``(None, "unreadable", bbox)``，
并把“缺失 vs 不可读”的最终判定交给 A 侧算子依据 facts 的 ``missing/unreadable`` 区分。
"""

from __future__ import annotations

import re
from datetime import date

#: 与 facts/builder 共用的字段名词典；匹配指令里出现的字段名。
_FIELD_NAMES = (
    "材料编号", "覆盖型号", "有效起始日", "有效截止日", "主型号", "兼容型号",
    "型号", "批次号", "标称重量", "净重", "总重", "序列号", "组件型号",
    "容量", "规格", "生产日期", "产品名称", "Product Name", "件数",
    "支持地址", "启用日", "截止日", "填充物", "可调高度", "签发日",
    "版本", "联系方名称", "起始批次", "结束批次", "批次范围", "替代关系",
    "状态", "标记", "作废",
)

_ID_TOKEN = re.compile(r"([A-Za-z][A-Za-z0-9]*-?[0-9]+)")

_FULL_PAGE = [0.0, 0.0, 1.0, 1.0]


def _target_field(instruction: str) -> str | None:
    """从自然语言指令里取最长的字段名（避免“主型号”被截成“型号”）。"""
    text = instruction or ""
    for name in sorted(_FIELD_NAMES, key=len, reverse=True):
        if name in text:
            return name
    return None


def _is_grid_instruction(instruction: str, params: dict) -> bool:
    text = instruction or ""
    if any(key in text for key in ("矩阵", "组件表", "对应表", "格")):
        return True
    return bool((params or {}).get("row_id") or (params or {}).get("component_id"))


def _field_value(field: dict) -> str | None:
    """目标为“完整字段行”时返回含字段名的原文；raw 缺失才退化为 ``name：value``。"""
    raw = field.get("raw")
    if raw:
        return str(raw)
    name = field.get("name")
    value = field.get("value")
    if value not in (None, ""):
        return f"{name}：{value}" if name else str(value)
    return None


def _locate_field(page_facts: dict, name: str) -> tuple[str | None, str, list[float]]:
    panels = page_facts.get("panels") or []
    fallback_box = _FULL_PAGE
    for panel in panels:
        for field in panel.get("fields") or []:
            if field.get("name") != name:
                continue
            box = field.get("bbox") or panel.get("bbox") or fallback_box
            if field.get("status") == "unreadable":
                for occlusion in page_facts.get('occlusions') or []:
                    cover = occlusion.get('bbox')
                    if cover and occlusion.get('covers_field') == name and min(box[3], cover[3]) > max(box[1], cover[1]):
                        box = [min(box[0], cover[0]), min(box[1], cover[1]),
                               max(box[2], cover[2]), max(box[3], cover[3])]
                return None, "unreadable", box
            if field.get("status") == "invalid":
                return field.get("value"), "invalid_value", box
            value = _field_value(field)
            if value not in (None, ""):
                raw_value = str(field.get('value') or '').strip()
                valid = True
                if name == '材料编号':
                    valid = re.fullmatch(r'QLAB-[0-9]{6}', raw_value) is not None
                elif name in {'生产日期', '有效起始日', '有效截止日', '启用日', '截止日', '签发日'}:
                    try:
                        valid = re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', raw_value) is not None
                        date.fromisoformat(raw_value)
                    except ValueError:
                        valid = False
                if not valid:
                    return value, 'invalid_value', box
                return value, "value", box
            return None, "unreadable", box
        if fallback_box is _FULL_PAGE:
            fallback_box = panel.get("bbox") or _FULL_PAGE
    return None, "unreadable", fallback_box


def _locate_grid(page_facts: dict, instruction: str, params: dict) -> tuple[str | None, str, list[float]]:
    grid = page_facts.get("grid")
    if not isinstance(grid, dict):
        return None, "unreadable", _FULL_PAGE
    params = params or {}
    row_id = params.get("row_id") or params.get("component_id")
    col_id = params.get("col_id") or params.get("model")
    if not row_id or not col_id:
        tokens = _ID_TOKEN.findall(instruction or "")
        if len(tokens) >= 2:
            row_id, col_id = tokens[0], tokens[1]
    if not row_id or not col_id:
        return None, "unreadable", _FULL_PAGE
    for cell in grid.get("cells") or []:
        if str(cell.get("row_id")) == str(row_id) and str(cell.get("col_id")) == str(col_id):
            state = cell.get("state")
            box = cell.get("bbox") or _FULL_PAGE
            if state == "present":
                return "有记录", "value", box
            if state == "absent":
                return "无记录", "value", box
            return None, "unreadable", box
    return None, "unreadable", _FULL_PAGE


def locate_target(page_facts: dict, target_instruction: str, rule_params: dict) -> tuple[str | None, str, list[float]]:
    """返回 (value, status, bbox)，其中 status 为 value / unreadable / invalid_value。"""
    page_facts = page_facts or {}
    params = rule_params or {}
    if _is_grid_instruction(target_instruction or "", params):
        return _locate_grid(page_facts, target_instruction or "", params)
    name = _target_field(target_instruction or "")
    if name is None:
        return None, "unreadable", _FULL_PAGE
    return _locate_field(page_facts, name)
