"""F01/F04/F05 视觉规则的手写事实用例（A 代写，待 B 的抽取接上后替换）。

每个用例 = (名称, task, pages, 期望 label, 期望 applicability)。
页面结构严格按 `contracts/facts.schema.json`；图片像素不用造，算子只读版面结构。
"""
from __future__ import annotations

from tests.specs import mock_facts as mf

FACE_BOX = [0.1, 0.05, 0.9, 0.85]


def TASK(rule: str, meta: dict):
    metadata = {"market": "Q", "category": "桌面灯", "power_mode": "可充电", "declared_model": "EDU-753"}
    metadata.update(meta)
    return {
        "audit_unit_id": f"{rule}-case",
        "sample_id": f"{rule}-sample",
        "rule_id": rule,
        "rule_version": "3.0",
        "review_date": "2029-07-12",
        "metadata": metadata,
        "materials": [
            {"material_id": "mA", "role": "package_photos", "relative_path": "assets/a.png",
             "media_type": "image/png", "page_index": 1},
            {"material_id": "mB", "role": "certificate", "relative_path": "assets/b.png",
             "media_type": "image/png", "page_index": 2},
        ],
    }


def PANEL(*fields, mid="label-1", kind="label", carrier="printed", conn=None, complete=True, voided=False):
    return mf.panel(
        mid,
        list(fields),
        kind=kind,
        carrier_type=carrier,
        connection_visible=conn,
        region_complete=complete,
        voided=voided,
    )


def F(name: str, value: str | None, status: str = "value", bbox=(0.2, 0.3, 0.6, 0.36)):
    return mf.field(name, value, status=status, bbox=bbox)


def PAGE(
    *,
    material="mA",
    index=1,
    kind="package",
    face="front",
    source="photo",
    standard=True,
    panels=None,
    marks=None,
    faces=None,
    occlusions=None,
    lines=None,
):
    return {
        "material_id": material,
        "page_index": index,
        "declared_role": "package_photos" if kind != "document" else "certificate",
        "inferred_kind": kind,
        "face_id": face,
        "source_type": source,
        "is_standard_front_view": standard,
        "width": 1440,
        "height": 1080,
        "lines": lines or [],
        "panels": panels or [],
        "faces": faces if faces is not None else [{"face_id": face or "front", "bbox": FACE_BOX, "complete": True}],
        "occlusions": occlusions or [],
        "connections": [],
        "marks": marks or [],
        "grid": None,
        "cut_lines": [],
    }


def FACE(face_id="front", complete=True, bbox=None):
    return {"face_id": face_id, "bbox": bbox or FACE_BOX, "complete": complete}


def MARK(shape, bbox, **kw):
    item = {"shape": shape, "bbox": bbox}
    item.update(kw)
    return item


CASES: dict[str, list[tuple]] = {}

# ---------------------------------------------------------------- F01
CASES["R001"] = [
    ("pass", TASK("R001", {"scenario": {"has_outer_package": True}}),
     [PAGE(faces=[FACE("front", True)])], "pass", "applicable"),
    ("reject_cropped", TASK("R001", {"scenario": {"has_outer_package": True}}),
     [PAGE(faces=[FACE("front", False)])], "reject", "applicable"),
    ("ambiguous_unknown", TASK("R001", {"scenario": {"has_outer_package": True}}),
     [PAGE(faces=[])], "ambiguous", "applicable"),
]

CASES["R002"] = [
    ("pass_two_faces", TASK("R002", {"required_faces": ["front", "back"]}),
     [PAGE(face="front"), PAGE(face="back", index=2)], "pass", "applicable"),
    ("reject_missing_back", TASK("R002", {"required_faces": ["front", "back"]}),
     [PAGE(face="front")], "reject", "applicable"),
    ("ambiguous_no_list", TASK("R002", {}), [PAGE(face="front")], "ambiguous", "applicable"),
]

CASES["R003"] = [
    ("pass_three_pages", TASK("R003", {"expected_page_count": 3}),
     [PAGE(kind="document", material="mB", index=i) for i in (1, 2, 3)], "pass", "applicable"),
    ("reject_missing_page", TASK("R003", {"expected_page_count": 3}),
     [PAGE(kind="document", material="mB", index=i) for i in (1, 2)], "reject", "applicable"),
    ("ambiguous_no_expected", TASK("R003", {}),
     [PAGE(kind="document", material="mB", index=1)], "ambiguous", "applicable"),
]

CASES["R004"] = [
    ("pass_connected", TASK("R004", {"scenario": {"uses_tag": True}}),
     [PAGE(panels=[PANEL(F("型号", "EDU-753"), carrier="tag", conn=True)])], "pass", "applicable"),
    ("reject_not_connected", TASK("R004", {"scenario": {"uses_tag": True}}),
     [PAGE(panels=[PANEL(F("型号", "EDU-753"), carrier="tag", conn=False)])], "reject", "applicable"),
    ("ambiguous_unknown", TASK("R004", {"scenario": {"uses_tag": True}}),
     [PAGE(panels=[PANEL(F("型号", "EDU-753"), carrier="tag", conn=None)])], "ambiguous", "applicable"),
]

CASES["R005"] = [
    ("pass_supplement", TASK("R005", {"target_field": "型号"}),
     [PAGE(panels=[PANEL(F("型号", None, "unreadable"))],
           occlusions=[{"occlusion_id": "o1", "bbox": [0.15, 0.25, 0.65, 0.4], "kind": "tape"}]),
      PAGE(index=2, panels=[PANEL(F("型号", "EDU-753", bbox=(0.2, 0.5, 0.6, 0.56)))])],
     "pass", "applicable"),
    ("reject_no_supplement", TASK("R005", {"target_field": "型号"}),
     [PAGE(panels=[PANEL(F("型号", None, "unreadable"))],
           occlusions=[{"occlusion_id": "o1", "bbox": [0.15, 0.25, 0.65, 0.4], "kind": "tape"}])],
     "reject", "applicable"),
    ("ambiguous_no_occlusion_box", TASK("R005", {"target_field": "型号"}),
     [PAGE(panels=[PANEL(F("型号", None, "unreadable"))], occlusions=[])], "ambiguous", "applicable"),
]

CASES["R006"] = [
    ("pass_photo", TASK("R006", {}),
     [PAGE(panels=[PANEL(F("批次号", "20320229-753"))], source="photo")], "pass", "applicable"),
    ("reject_design_only", TASK("R006", {}),
     [PAGE(panels=[PANEL(F("批次号", "20320229-753"))], source="design")], "reject", "applicable"),
    ("ambiguous_unknown_source", TASK("R006", {}),
     [PAGE(panels=[PANEL(F("批次号", "20320229-753"))], source="unknown")], "ambiguous", "applicable"),
]

# ---------------------------------------------------------------- F04
CASES["R019"] = [
    ("pass_front", TASK("R019", {}), [PAGE(face="front", panels=[PANEL(F("型号", "EDU-753"))])],
     "pass", "applicable"),
    ("reject_back", TASK("R019", {}), [PAGE(face="back", panels=[PANEL(F("型号", "EDU-753"))])],
     "reject", "applicable"),
    ("ambiguous_no_view", TASK("R019", {}), [], "ambiguous", "applicable"),
]

CASES["R020"] = [
    ("pass_on_product", TASK("R020", {}),
     [PAGE(face="product", panels=[PANEL(F("序列号", "SN-0001"), kind="mark_group")])],
     "pass", "applicable"),
    ("reject_on_package", TASK("R020", {}),
     [PAGE(face="front", panels=[PANEL(F("序列号", "SN-0001"))])], "reject", "applicable"),
    ("ambiguous_missing", TASK("R020", {}),
     [PAGE(face="front", panels=[PANEL(F("型号", "EDU-753"))])], "ambiguous", "applicable"),
]

CASES["R021"] = [
    ("pass_same_label", TASK("R021", {}),
     [PAGE(panels=[PANEL(F("型号", "EDU-753"), F("材料编号", "QLAB-753826"))])], "pass", "applicable"),
    ("reject_two_labels", TASK("R021", {}),
     [PAGE(panels=[PANEL(F("型号", "EDU-753"), mid="l1"),
                   PANEL(F("材料编号", "QLAB-753826"), mid="l2")])], "reject", "applicable"),
    ("ambiguous_boundary", TASK("R021", {}),
     [PAGE(panels=[PANEL(F("型号", "EDU-753"), F("材料编号", "QLAB-753826"), complete=False)])],
     "ambiguous", "applicable"),
]

CASES["R022"] = [
    ("pass_79mm_tag", TASK("R022", {"package_longest_edge_mm": 79}),
     [PAGE(panels=[PANEL(F("材料编号", "QLAB-753826"), carrier="tag", conn=True)])],
     "pass", "applicable"),
    ("reject_90mm_tag", TASK("R022", {"package_longest_edge_mm": 90}),
     [PAGE(panels=[PANEL(F("材料编号", "QLAB-753826"), carrier="tag", conn=True)])],
     "reject", "applicable"),
    ("ambiguous_no_size", TASK("R022", {"package_longest_edge_mm": None}),
     [PAGE(panels=[PANEL(F("材料编号", "QLAB-753826"), carrier="tag", conn=True)])],
     "ambiguous", "applicable"),
]

def _no_bbox_pages():
    page = PAGE(panels=[PANEL(F("型号", "EDU-753"))])
    page["panels"][0]["fields"][0].pop("bbox", None)
    return [page]


CASES["R023"] = [
    ("pass_cut_away", TASK("R023", {"opening_cut_lines": [
        {"material_id": "mA", "x1": 0.0, "y1": 0.95, "x2": 1.0, "y2": 0.95}]}),
     [PAGE(panels=[PANEL(F("型号", "EDU-753", bbox=(0.2, 0.2, 0.6, 0.26)),
                          F("材料编号", "QLAB-753826", bbox=(0.2, 0.3, 0.7, 0.36)))])],
     "pass", "applicable"),
    ("reject_cut_through", TASK("R023", {"opening_cut_lines": [
        {"material_id": "mA", "x1": 0.0, "y1": 0.23, "x2": 1.0, "y2": 0.23}]}),
     [PAGE(panels=[PANEL(F("型号", "EDU-753", bbox=(0.2, 0.2, 0.6, 0.26)))])],
     "reject", "applicable"),
    ("ambiguous_no_bbox", TASK("R023", {"opening_cut_lines": [
        {"material_id": "mA", "x1": 0.0, "y1": 0.5, "x2": 1.0, "y2": 0.5}]}),
     _no_bbox_pages(), "ambiguous", "applicable"),
]

# ---------------------------------------------------------------- F05
PRACTICE = {"scenario": {"is_practice_box": True}}

CASES["R024"] = [
    ("pass_upper", TASK("R024", PRACTICE),
     [PAGE(marks=[MARK("circle", [0.4, 0.1, 0.5, 0.2])])], "pass", "applicable"),
    ("reject_lower", TASK("R024", PRACTICE),
     [PAGE(marks=[MARK("circle", [0.4, 0.6, 0.5, 0.7])])], "reject", "applicable"),
    ("ambiguous_not_standard", TASK("R024", PRACTICE),
     [PAGE(standard=False, marks=[MARK("circle", [0.4, 0.1, 0.5, 0.2])])], "ambiguous", "applicable"),
]

CASES["R025"] = [
    ("pass_outline", TASK("R025", PRACTICE),
     [PAGE(marks=[MARK("circle", [0.4, 0.1, 0.5, 0.2], outline_only=True, inner_text="")])],
     "pass", "applicable"),
    ("reject_solid", TASK("R025", PRACTICE),
     [PAGE(marks=[MARK("circle", [0.4, 0.1, 0.5, 0.2], outline_only=False)])], "reject", "applicable"),
    ("ambiguous_unknown", TASK("R025", PRACTICE),
     [PAGE(marks=[MARK("circle", [0.4, 0.1, 0.5, 0.2], outline_only=None)])], "ambiguous", "applicable"),
]

CASES["R026"] = [
    ("pass_triangle_dot", TASK("R026", PRACTICE),
     [PAGE(marks=[MARK("triangle", [0.4, 0.1, 0.6, 0.3]), MARK("dot", [0.48, 0.18, 0.52, 0.22])])],
     "pass", "applicable"),
    ("reject_no_dot", TASK("R026", PRACTICE),
     [PAGE(marks=[MARK("triangle", [0.4, 0.1, 0.6, 0.3])])], "reject", "applicable"),
    ("ambiguous_no_bbox", TASK("R026", PRACTICE),
     [PAGE(marks=[MARK("triangle", None), MARK("dot", [0.48, 0.18, 0.52, 0.22])])],
     "ambiguous", "applicable"),
    ("applicable_without_scenario", TASK("R026", {}),
     [PAGE(marks=[MARK("triangle", [0.4, 0.1, 0.6, 0.3]), MARK("dot", [0.48, 0.18, 0.52, 0.22])])],
     "pass", "applicable"),
]

CASES["R027"] = [
    ("pass_circle_left", TASK("R027", PRACTICE),
     [PAGE(marks=[MARK("circle", [0.2, 0.1, 0.3, 0.2]), MARK("square", [0.5, 0.1, 0.6, 0.2])])],
     "pass", "applicable"),
    ("reject_circle_right", TASK("R027", PRACTICE),
     [PAGE(marks=[MARK("circle", [0.6, 0.1, 0.7, 0.2]), MARK("square", [0.3, 0.1, 0.4, 0.2])])],
     "reject", "applicable"),
    ("reject_same_column", TASK("R027", PRACTICE),
     [PAGE(marks=[MARK("circle", [0.3, 0.1, 0.4, 0.2]), MARK("square", [0.3, 0.4, 0.4, 0.5])])],
     "reject", "applicable"),
]

CASES["R028"] = [
    ("pass_blue", TASK("R028", {**PRACTICE, "declared_color_version": "蓝版"}),
     [PAGE(marks=[MARK("dot", [0.2, 0.1, 0.25, 0.15], color="blue")])], "pass", "applicable"),
    ("reject_yellow_on_blue", TASK("R028", {**PRACTICE, "declared_color_version": "蓝版"}),
     [PAGE(marks=[MARK("dot", [0.2, 0.1, 0.25, 0.15], color="yellow")])], "reject", "applicable"),
    ("ambiguous_gray", TASK("R028", {**PRACTICE, "declared_color_version": "蓝版"}),
     [PAGE(marks=[MARK("dot", [0.2, 0.1, 0.25, 0.15], color=None)])], "ambiguous", "applicable"),
]

CASES["R029"] = [
    ("pass_three", TASK("R029", PRACTICE),
     [PAGE(marks=[MARK("star", [0.2 + i * 0.1, 0.1, 0.25 + i * 0.1, 0.15]) for i in range(3)])],
     "pass", "applicable"),
    ("reject_two", TASK("R029", PRACTICE),
     [PAGE(marks=[MARK("star", [0.2, 0.1, 0.25, 0.15]), MARK("star", [0.3, 0.1, 0.35, 0.15])])],
     "reject", "applicable"),
    ("ambiguous_no_front", TASK("R029", PRACTICE), [PAGE(face="back")], "ambiguous", "applicable"),
]

CASES["R030"] = [
    ("pass_tall_mark", TASK("R030", PRACTICE),
     [PAGE(panels=[PANEL(F("型号", "EDU-753", bbox=(0.2, 0.5, 0.5, 0.6)))],
           marks=[MARK("circle", [0.6, 0.1, 0.7, 0.25])])], "pass", "applicable"),
    ("reject_short_mark", TASK("R030", PRACTICE),
     [PAGE(panels=[PANEL(F("型号", "EDU-753", bbox=(0.2, 0.5, 0.5, 0.6)))],
           marks=[MARK("circle", [0.6, 0.1, 0.7, 0.2])])], "reject", "applicable"),
    ("ambiguous_not_standard", TASK("R030", PRACTICE),
     [PAGE(standard=False, panels=[PANEL(F("型号", "EDU-753", bbox=(0.2, 0.5, 0.5, 0.6)))],
           marks=[MARK("circle", [0.6, 0.1, 0.7, 0.25])])], "ambiguous", "applicable"),
]
