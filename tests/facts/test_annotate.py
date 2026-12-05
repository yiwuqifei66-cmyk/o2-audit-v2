"""[Owner: Role B] annotate/runner.py::locate_target 单元测试（字段行 + 矩阵格 + 三态）。"""

from __future__ import annotations

import unittest

from o2audit_v2.annotate.runner import locate_target


def _page_with_field(name="型号", raw="型号：EDU-753", value="EDU-753", status="value") -> dict:
    return {
        "material_id": "m1",
        "page_index": 1,
        "inferred_kind": "package",
        "width": 1440,
        "height": 1080,
        "lines": [],
        "panels": [{
            "panel_id": "p1", "kind": "label", "bbox": [0.11, 0.17, 0.39, 0.305],
            "voided": False, "region_complete": True,
            "carrier": {"type": "printed", "connection_visible": None},
            "fields": [
                {"name": name, "raw": raw, "value": value, "status": status, "bbox": [0.116, 0.182, 0.281, 0.229]},
            ],
        }],
        "faces": [], "occlusions": [], "connections": [], "marks": [], "grid": None,
    }


def _grid_page() -> dict:
    return {
        "material_id": "m1",
        "page_index": 1,
        "inferred_kind": "document",
        "width": 1440,
        "height": 1080,
        "lines": [],
        "panels": [{"panel_id": "d1", "kind": "document", "bbox": [0.05, 0.1, 0.95, 0.9], "voided": False, "region_complete": True, "fields": []}],
        "faces": [], "occlusions": [], "connections": [], "marks": [],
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


class LocateFieldTest(unittest.TestCase):
    def test_value_returns_full_line_with_field_name(self):
        value, status, bbox = locate_target(
            _page_with_field(), "提取指定材料中的型号完整文本行，包含字段名", {}
        )
        self.assertEqual(value, "型号：EDU-753")
        self.assertEqual(status, "value")
        self.assertEqual(len(bbox), 4)

    def test_unreadable_returns_null(self):
        value, status, _ = locate_target(
            _page_with_field(status="unreadable", value=None), "型号完整文本行", {}
        )
        self.assertIsNone(value)
        self.assertEqual(status, "unreadable")

    def test_invalid_returns_invalid_value(self):
        value, status, _ = locate_target(
            _page_with_field(name="材料编号", raw="材料编号：QLAB-75382", value="QLAB-75382", status="invalid"),
            "材料编号完整文本行", {},
        )
        self.assertEqual(status, "invalid_value")

    def test_missing_field_falls_back_to_unreadable(self):
        value, status, _ = locate_target(
            _page_with_field(name="材料编号"), "型号完整文本行", {}
        )
        self.assertIsNone(value)
        self.assertEqual(status, "unreadable")

    def test_longest_field_name_wins(self):
        page = _page_with_field(name="主型号", raw="主型号：EDU-753", value="EDU-753")
        value, status, _ = locate_target(page, "提取主型号完整文本行", {})
        self.assertEqual(value, "主型号：EDU-753")
        self.assertEqual(status, "value")


class LocateGridTest(unittest.TestCase):
    def test_present_cell(self):
        value, status, _ = locate_target(
            _grid_page(), "提取组件表中该格状态", {"row_id": "T1", "col_id": "P279"}
        )
        self.assertEqual(value, "有记录")
        self.assertEqual(status, "value")

    def test_absent_cell(self):
        value, status, _ = locate_target(
            _grid_page(), "提取组件表中该格状态", {"row_id": "T1", "col_id": "P470"}
        )
        self.assertEqual(value, "无记录")
        self.assertEqual(status, "value")

    def test_unreadable_cell(self):
        value, status, _ = locate_target(
            _grid_page(), "提取组件表中该格状态", {"row_id": "T2", "col_id": "P279"}
        )
        self.assertIsNone(value)
        self.assertEqual(status, "unreadable")


if __name__ == "__main__":
    unittest.main()
