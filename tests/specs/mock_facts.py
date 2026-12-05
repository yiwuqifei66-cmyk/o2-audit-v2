"""[Owner: Role A] 手写 PageFacts 测试夹具（G1 兜底，不依赖 B 的视觉链路）。

形状与 ``contracts/facts.schema.json`` v1 对齐：页面 → panels → fields。
真实链路接上以后，只需要把这里换成 B 的 ``extract_page_facts`` 输出，测试与解释器都不用改。
"""

from __future__ import annotations

from typing import Iterable

DEFAULT_DECLARED = {
    "market": "Q",
    "category": "桌面灯",
    "power_mode": "可充电",
    "declared_model": "EDU-753",
    "package_longest_edge_mm": 150,
}

VALID_FROM = "2029-01-01"
VALID_TO = "2029-07-12"
REVIEW_DATE = "2029-07-12"


def field(name: str, value: str | None, status: str = "value", bbox=None) -> dict:
    """一个字段事实；status 不为 value 时 value 必须为 None。"""
    raw = f"{name}：{value}" if value is not None else f"{name}：{{MASK}}"
    return {
        "name": name,
        "raw": raw,
        "value": value,
        "status": status,
        "bbox": bbox or [0.12, 0.18, 0.42, 0.23],
    }


def panel(
    panel_id: str,
    fields: Iterable[dict],
    *,
    kind: str = "label",
    voided: bool = False,
    carrier_type: str = "printed",
    connection_visible: bool | None = None,
    region_complete: bool = True,
    bbox=None,
) -> dict:
    return {
        "panel_id": panel_id,
        "kind": kind,
        "bbox": bbox or [0.11, 0.15, 0.85, 0.45],
        "voided": voided,
        "region_complete": region_complete,
        "carrier": {"type": carrier_type, "connection_visible": connection_visible},
        "fields": list(fields),
    }


def package_panel(
    panel_id: str = "pkg-label-1",
    *,
    model: str | None = "EDU-753",
    number: str | None = "QLAB-753826",
    model_status: str = "value",
    number_status: str = "value",
    voided: bool = False,
    carrier_type: str = "printed",
    connection_visible: bool | None = None,
) -> dict:
    return panel(
        panel_id,
        [
            field("型号", model, model_status),
            field("材料编号", number, number_status),
        ],
        voided=voided,
        carrier_type=carrier_type,
        connection_visible=connection_visible,
    )


def document_panel(
    panel_id: str = "doc-1",
    *,
    number: str | None = "QLAB-753826",
    covers: str | None = "EDU-753",
    start: str | None = VALID_FROM,
    end: str | None = VALID_TO,
    number_status: str = "value",
    dates_status: str = "value",
    cover_status: str = "value",
) -> dict:
    return panel(
        panel_id,
        [
            field("材料编号", number, number_status),
            field("覆盖型号", covers, cover_status),
            field("有效起始日", start, dates_status, bbox=[0.12, 0.31, 0.45, 0.35]),
            field("有效截止日", end, dates_status, bbox=[0.12, 0.38, 0.45, 0.42]),
        ],
        kind="document",
    )


def page(
    material_id: str,
    panels: Iterable[dict],
    *,
    kind: str = "package",
    page_index: int = 1,
    face_id: str = "front",
) -> dict:
    return {
        "material_id": material_id,
        "page_index": page_index,
        "declared_role": "package_photos" if kind == "package" else "document",
        "inferred_kind": kind,
        "face_id": face_id,
        "width": 1440,
        "height": 1080,
        "lines": [],
        "panels": list(panels),
        "faces": [{"face_id": face_id, "bbox": [0.05, 0.05, 0.95, 0.95], "complete": True}],
        "occlusions": [],
        "connections": [],
        "marks": [],
        "grid": None,
    }


def task(
    *,
    declared: dict | None = None,
    review_date: str = REVIEW_DATE,
    rule_id: str = "B001",
    rule_version: str = "3.0",
) -> dict:
    """一个最小可用的任务输入（metadata 里的申报信息可覆盖/置空）。"""
    metadata = dict(DEFAULT_DECLARED)
    metadata.update(declared or {})
    return {
        "audit_unit_id": "u-test-0001",
        "sample_id": "s-test-0001",
        "rule_id": rule_id,
        "rule_version": rule_version,
        "review_date": review_date,
        "metadata": metadata,
        "materials": [],
    }


def build_unit(
    *,
    package_panels: Iterable[dict] | None = None,
    document_panels: Iterable[dict] | None = None,
    declared: dict | None = None,
    review_date: str = REVIEW_DATE,
    rule_version: str = "3.0",
) -> tuple[dict, list[dict]]:
    """返回 (task, page_facts_list)。"""
    task_row = task(declared=declared, review_date=review_date, rule_version=rule_version)
    pages = [
        page("m-package-1", package_panels if package_panels is not None else [package_panel()]),
        page(
            "m-document-1",
            document_panels if document_panels is not None else [document_panel()],
            kind="document",
        ),
    ]
    return task_row, pages
