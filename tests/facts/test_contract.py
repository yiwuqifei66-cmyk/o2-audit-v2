"""[Owner: Role B] PageFacts 契约自检：用 >=3 份手写事实 + 一组负例核 schema（不依赖 jsonschema）。"""

from __future__ import annotations

import unittest

from o2audit_v2.facts.schema import is_valid_page_facts, validate_page_facts


def _package_page() -> dict:
    return {
        "material_id": "m-package-1",
        "page_index": 1,
        "declared_role": "package_photos",
        "inferred_kind": "package",
        "face_id": "front",
        "source_type": "photo",
        "is_standard_front_view": True,
        "width": 1440,
        "height": 1080,
        "lines": [
            {"line_id": "l1", "text": "型号：EDU-753", "bbox": [0.116, 0.182, 0.281, 0.229], "score": 0.98, "panel_id": "p1", "status": "value"},
        ],
        "panels": [{
            "panel_id": "p1", "kind": "label", "bbox": [0.110, 0.170, 0.390, 0.305],
            "voided": False, "region_complete": True,
            "carrier": {"type": "tag", "connection_visible": True},
            "fields": [
                {"name": "型号", "raw": "型号：EDU-753", "value": "EDU-753", "status": "value", "bbox": [0.116, 0.182, 0.281, 0.229]},
            ],
        }],
        "faces": [{"face_id": "front", "bbox": [0.05, 0.13, 0.95, 0.90], "complete": True}],
        "occlusions": [],
        "connections": [{"from_panel": "p1", "to_kind": "package", "bbox": [0.30, 0.27, 0.38, 0.285]}],
        "marks": [],
        "grid": None,
    }


def _document_page() -> dict:
    return {
        "material_id": "m-doc-1",
        "page_index": 1,
        "declared_role": "certificate",
        "inferred_kind": "document",
        "face_id": None,
        "source_type": "photo",
        "is_standard_front_view": None,
        "width": 1440,
        "height": 1080,
        "lines": [],
        "panels": [{
            "panel_id": "d1", "kind": "document", "bbox": [0.11, 0.17, 0.85, 0.47],
            "voided": False, "region_complete": True,
            "fields": [
                {"name": "材料编号", "raw": "材料编号：QLAB-753826", "value": "QLAB-753826", "status": "value", "bbox": [0.116, 0.182, 0.376, 0.229]},
                {"name": "覆盖型号", "raw": "覆盖型号：EDU-753", "value": "EDU-753", "status": "value", "bbox": [0.116, 0.250, 0.376, 0.296]},
                {"name": "有效起始日", "raw": "有效起始日：2029-01-01", "value": "2029-01-01", "status": "value", "bbox": [0.116, 0.318, 0.400, 0.364]},
                {"name": "有效截止日", "raw": "有效截止日：2029-07-12", "value": "2029-07-12", "status": "value", "bbox": [0.116, 0.385, 0.400, 0.431]},
            ],
        }],
        "faces": [],
        "occlusions": [],
        "connections": [],
        "marks": [],
        "grid": None,
    }


def _matrix_page() -> dict:
    return {
        "material_id": "m-matrix-1",
        "page_index": 1,
        "declared_role": "certificate",
        "inferred_kind": "document",
        "face_id": None,
        "source_type": "photo",
        "is_standard_front_view": None,
        "width": 1440,
        "height": 1080,
        "lines": [],
        "panels": [{"panel_id": "d1", "kind": "document", "bbox": [0.05, 0.10, 0.95, 0.90], "voided": False, "region_complete": True, "fields": []}],
        "faces": [],
        "occlusions": [],
        "connections": [],
        "marks": [],
        "grid": {
            "row_ids": ["T1", "T2"],
            "col_ids": ["P470", "P279"],
            "cells": [
                {"row_id": "T1", "col_id": "P470", "state": "absent", "bbox": [0.17, 0.25, 0.43, 0.44]},
                {"row_id": "T1", "col_id": "P279", "state": "present", "bbox": [0.43, 0.25, 0.69, 0.44]},
                {"row_id": "T2", "col_id": "P470", "state": "present", "bbox": [0.17, 0.44, 0.43, 0.63]},
                {"row_id": "T2", "col_id": "P279", "state": "unreadable", "bbox": [0.43, 0.44, 0.69, 0.63]},
            ],
        },
    }


class ContractValidationTest(unittest.TestCase):
    def test_package_page_is_valid(self):
        self.assertTrue(is_valid_page_facts(_package_page()))

    def test_document_page_is_valid(self):
        self.assertTrue(is_valid_page_facts(_document_page()))

    def test_matrix_page_is_valid(self):
        self.assertTrue(is_valid_page_facts(_matrix_page()))

    def test_extra_top_level_key_is_rejected(self):
        facts = _package_page()
        facts["surprise"] = True
        self.assertTrue(any("未声明字段" in e for e in validate_page_facts(facts)))

    def test_bad_bbox_ordering_is_rejected(self):
        facts = _package_page()
        facts["panels"][0]["bbox"] = [0.85, 0.45, 0.11, 0.15]  # x1>x2、y1>y2
        self.assertTrue(any("bbox 非法" in e for e in validate_page_facts(facts)))

    def test_wrong_enum_is_rejected(self):
        facts = _package_page()
        facts["inferred_kind"] = "photo"
        self.assertTrue(any("inferred_kind" in e for e in validate_page_facts(facts)))

    def test_duplicate_panel_id_is_rejected(self):
        facts = _package_page()
        facts["panels"].append(dict(facts["panels"][0]))
        self.assertTrue(any("重复" in e for e in validate_page_facts(facts)))

    def test_unreadable_requires_null_value(self):
        facts = _package_page()
        facts["panels"][0]["fields"][0]["status"] = "unreadable"
        facts["panels"][0]["fields"][0]["value"] = "EDU-753"  # status!=value 时 value 必须 null
        self.assertTrue(any("value 必须为 null" in e for e in validate_page_facts(facts)))

    def test_page_index_must_be_integer(self):
        facts = _package_page()
        facts["page_index"] = "1"
        self.assertTrue(any("page_index" in e for e in validate_page_facts(facts)))


if __name__ == "__main__":
    unittest.main()
