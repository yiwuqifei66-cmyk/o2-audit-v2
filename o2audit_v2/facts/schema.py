"""[Owner: Role B] PageFacts 契约轻量校验器。

不依赖 ``jsonschema``，用标准库对照 ``contracts/facts.schema.json`` v1 逐项检查，
供 ``facts/builder.py`` 落盘前自检与 ``tests/facts`` 复用。返回错误列表，空列表即合法。

关键硬约束（与官方 schema 一致）：

- ``additionalProperties: false``：每个对象层都不许出现未声明字段；
- ``bbox`` 归一化 ``[x1,y1,x2,y2]``，``0<=x1<x2<=1``、``0<=y1<y2<=1``；
- 枚举值严格匹配（``inferred_kind``/``status``/``carrier.type``/``shape``/``state`` …）。
"""

from __future__ import annotations

KIND_ENUM = {"package", "document", "product", "tag", "instructions", "unknown"}
SOURCE_ENUM = {"photo", "design", "render", "unknown"}
LINE_STATUS_ENUM = {"value", "unreadable"}
PANEL_KIND_ENUM = {"label", "document", "instructions", "mark_group", "other"}
CARRIER_TYPE_ENUM = {"printed", "sticker", "tag", "unknown"}
FIELD_STATUS_ENUM = {"value", "unreadable", "missing", "invalid"}
OCCLUSION_KIND_ENUM = {"stripe_sticker", "tape", "hand", "other"}
TO_KIND_ENUM = {"package", "product", "component", "unknown"}
MARK_SHAPE_ENUM = {"circle", "triangle", "square", "star", "dot", "other"}
CELL_STATE_ENUM = {"present", "absent", "unreadable"}


def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _bbox_ok(box) -> bool:
    return (
        isinstance(box, list)
        and len(box) == 4
        and all(_num(v) and 0 <= v <= 1 for v in box)
        and box[0] < box[2]
        and box[1] < box[3]
    )


def _check_keys(obj: dict, allowed: set, where: str, errors: list[str]) -> None:
    if not isinstance(obj, dict):
        errors.append(f"{where} 应为对象")
        return
    extra = set(obj) - allowed
    if extra:
        errors.append(f"{where} 出现未声明字段：{'、'.join(sorted(extra))}")


def _string(obj, where: str, errors: list[str], allow_empty: bool = False) -> bool:
    if not isinstance(obj, str) or (not allow_empty and not obj):
        errors.append(f"{where} 应为非空字符串")
        return False
    return True


def validate_page_facts(facts) -> list[str]:
    errors: list[str] = []
    if not isinstance(facts, dict):
        return ["PageFacts 顶层应为对象"]

    _check_keys(
        facts,
        {
            "material_id", "page_index", "declared_role", "inferred_kind", "face_id",
            "source_type", "is_standard_front_view", "width", "height", "lines",
            "panels", "faces", "occlusions", "connections", "marks", "grid",
        },
        "PageFacts",
        errors,
    )
    _string(facts.get("material_id"), "material_id", errors)
    if not isinstance(facts.get("page_index"), int) or facts.get("page_index") < 1:
        errors.append("page_index 应为 >=1 的整数")
    if not isinstance(facts.get("width"), int) or facts.get("width", 0) < 1:
        errors.append("width 应为 >=1 的整数")
    if not isinstance(facts.get("height"), int) or facts.get("height", 0) < 1:
        errors.append("height 应为 >=1 的整数")
    if facts.get("inferred_kind") not in KIND_ENUM:
        errors.append("inferred_kind 枚举非法")
    if facts.get("face_id") is not None and not isinstance(facts.get("face_id"), str):
        errors.append("face_id 应为字符串或 null")
    if facts.get("source_type") is not None and facts.get("source_type") not in SOURCE_ENUM:
        errors.append("source_type 枚举非法")
    if facts.get("is_standard_front_view") is not None and not isinstance(facts.get("is_standard_front_view"), bool):
        errors.append("is_standard_front_view 应为布尔或 null")

    _validate_lines(facts.get("lines"), errors)
    _validate_panels(facts.get("panels"), errors)
    _validate_faces(facts.get("faces"), errors)
    _validate_occlusions(facts.get("occlusions"), errors)
    _validate_connections(facts.get("connections"), errors)
    _validate_marks(facts.get("marks"), errors)
    _validate_grid(facts.get("grid"), errors)
    return errors


def _validate_lines(lines, errors: list[str]) -> None:
    if not isinstance(lines, list):
        errors.append("lines 应为数组")
        return
    for index, line in enumerate(lines):
        where = f"lines[{index}]"
        _check_keys(line, {"line_id", "text", "bbox", "score", "panel_id", "status"}, where, errors)
        if not isinstance(line, dict):
            continue
        _string(line.get("line_id"), f"{where}.line_id", errors)
        if not isinstance(line.get("text"), str):
            errors.append(f"{where}.text 应为字符串")
        if not _bbox_ok(line.get("bbox")):
            errors.append(f"{where}.bbox 非法")
        if line.get("status") not in LINE_STATUS_ENUM:
            errors.append(f"{where}.status 枚举非法")


def _validate_panels(panels, errors: list[str]) -> None:
    if not isinstance(panels, list):
        errors.append("panels 应为数组")
        return
    ids: set[str] = set()
    for index, panel in enumerate(panels):
        where = f"panels[{index}]"
        _check_keys(panel, {"panel_id", "kind", "bbox", "voided", "region_complete", "carrier", "fields"}, where, errors)
        if not isinstance(panel, dict):
            continue
        pid = panel.get("panel_id")
        _string(pid, f"{where}.panel_id", errors)
        if isinstance(pid, str) and pid in ids:
            errors.append(f"{where}.panel_id 与其它面板重复")
        ids.add(pid)
        if panel.get("kind") not in PANEL_KIND_ENUM:
            errors.append(f"{where}.kind 枚举非法")
        if not _bbox_ok(panel.get("bbox")):
            errors.append(f"{where}.bbox 非法")
        if not isinstance(panel.get("voided"), bool):
            errors.append(f"{where}.voided 应为布尔")
        if not isinstance(panel.get("region_complete"), bool):
            errors.append(f"{where}.region_complete 应为布尔")
        if panel.get("carrier") is not None:
            _validate_carrier(panel["carrier"], f"{where}.carrier", errors)
        _validate_fields(panel.get("fields"), f"{where}.fields", errors)


def _validate_carrier(carrier, where: str, errors: list[str]) -> None:
    _check_keys(carrier, {"type", "connection_visible"}, where, errors)
    if not isinstance(carrier, dict):
        return
    if carrier.get("type") not in CARRIER_TYPE_ENUM:
        errors.append(f"{where}.type 枚举非法")
    if carrier.get("connection_visible") is not None and not isinstance(carrier.get("connection_visible"), bool):
        errors.append(f"{where}.connection_visible 应为布尔或 null")


def _validate_fields(fields, where: str, errors: list[str]) -> None:
    if not isinstance(fields, list):
        errors.append(f"{where} 应为数组")
        return
    for index, field in enumerate(fields):
        fwhere = f"{where}[{index}]"
        _check_keys(field, {"name", "raw", "value", "status", "bbox"}, fwhere, errors)
        if not isinstance(field, dict):
            continue
        _string(field.get("name"), f"{fwhere}.name", errors)
        if field.get("status") not in FIELD_STATUS_ENUM:
            errors.append(f"{fwhere}.status 枚举非法")
        if field.get("status") != "value" and field.get("value") is not None:
            errors.append(f"{fwhere} status!=value 时 value 必须为 null")


def _validate_faces(faces, errors: list[str]) -> None:
    if not isinstance(faces, list):
        errors.append("faces 应为数组")
        return
    for index, face in enumerate(faces):
        where = f"faces[{index}]"
        _check_keys(face, {"face_id", "bbox", "complete"}, where, errors)
        if not isinstance(face, dict):
            continue
        _string(face.get("face_id"), f"{where}.face_id", errors)
        if not _bbox_ok(face.get("bbox")):
            errors.append(f"{where}.bbox 非法")
        if not isinstance(face.get("complete"), bool):
            errors.append(f"{where}.complete 应为布尔")


def _validate_occlusions(occlusions, errors: list[str]) -> None:
    if not isinstance(occlusions, list):
        errors.append("occlusions 应为数组")
        return
    for index, occlusion in enumerate(occlusions):
        where = f"occlusions[{index}]"
        _check_keys(occlusion, {"occlusion_id", "bbox", "kind", "covers_field"}, where, errors)
        if not isinstance(occlusion, dict):
            continue
        _string(occlusion.get("occlusion_id"), f"{where}.occlusion_id", errors)
        if not _bbox_ok(occlusion.get("bbox")):
            errors.append(f"{where}.bbox 非法")
        if occlusion.get("kind") not in OCCLUSION_KIND_ENUM:
            errors.append(f"{where}.kind 枚举非法")


def _validate_connections(connections, errors: list[str]) -> None:
    if not isinstance(connections, list):
        errors.append("connections 应为数组")
        return
    for index, connection in enumerate(connections):
        where = f"connections[{index}]"
        _check_keys(connection, {"from_panel", "to_kind", "bbox"}, where, errors)
        if not isinstance(connection, dict):
            continue
        _string(connection.get("from_panel"), f"{where}.from_panel", errors)
        if connection.get("to_kind") not in TO_KIND_ENUM:
            errors.append(f"{where}.to_kind 枚举非法")
        if not _bbox_ok(connection.get("bbox")):
            errors.append(f"{where}.bbox 非法")


def _validate_marks(marks, errors: list[str]) -> None:
    if not isinstance(marks, list):
        errors.append("marks 应为数组")
        return
    for index, mark in enumerate(marks):
        where = f"marks[{index}]"
        _check_keys(mark, {"shape", "bbox", "count", "outline_only", "inner_text", "color"}, where, errors)
        if not isinstance(mark, dict):
            continue
        if mark.get("shape") not in MARK_SHAPE_ENUM:
            errors.append(f"{where}.shape 枚举非法")
        if not _bbox_ok(mark.get("bbox")):
            errors.append(f"{where}.bbox 非法")
        if not isinstance(mark.get("count"), int) or mark.get("count", 0) < 0:
            errors.append(f"{where}.count 应为 >=0 的整数")
        if mark.get("outline_only") is not None and not isinstance(mark.get("outline_only"), bool):
            errors.append(f"{where}.outline_only 应为布尔或 null")
        if mark.get("inner_text") is not None and not isinstance(mark.get("inner_text"), bool):
            errors.append(f"{where}.inner_text 应为布尔或 null")
        if mark.get("color") is not None and not isinstance(mark.get("color"), str):
            errors.append(f"{where}.color 应为字符串或 null")


def _validate_grid(grid, errors: list[str]) -> None:
    if grid is None:
        return
    _check_keys(grid, {"row_ids", "col_ids", "cells"}, "grid", errors)
    if not isinstance(grid, dict):
        return
    if not isinstance(grid.get("row_ids"), list) or not isinstance(grid.get("col_ids"), list):
        errors.append("grid 的 row_ids/col_ids 应为数组")
        return
    for index, cell in enumerate(grid.get("cells") or []):
        where = f"grid.cells[{index}]"
        _check_keys(cell, {"row_id", "col_id", "state", "bbox"}, where, errors)
        if not isinstance(cell, dict):
            continue
        _string(cell.get("row_id"), f"{where}.row_id", errors)
        _string(cell.get("col_id"), f"{where}.col_id", errors)
        if cell.get("state") not in CELL_STATE_ENUM:
            errors.append(f"{where}.state 枚举非法")
        if not _bbox_ok(cell.get("bbox")):
            errors.append(f"{where}.bbox 非法")


def is_valid_page_facts(facts) -> bool:
    return not validate_page_facts(facts)
