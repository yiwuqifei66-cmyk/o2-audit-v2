"""[Owner: Role A] 对照组回归集执行器。

每组至少 2 个单元，组内只差一个维度；**全部成员**的 label 与 applicability
都正确才算该组通过——对应评分细则里的"对照全对率"。
"""

from __future__ import annotations

import unittest

from tests.contrast import cases
from tests.specs import helpers
from tests.specs import mock_facts as mf
from o2audit_v2.engine import interpreter


def _line_facts(texts: list[str]) -> list[dict]:
    return [
        {"line_id": f"L{i}", "text": text, "bbox": [0.1, 0.1 + 0.03 * i, 0.6, 0.13 + 0.03 * i],
         "status": "value"}
        for i, text in enumerate(texts)
    ]


def build_pages(unit: dict) -> tuple[dict, list[dict]]:
    task, pages = mf.build_unit(
        package_panels=unit["package"],
        document_panels=unit["document"],
        declared=unit["declared"],
        review_date=unit["review_date"],
        rule_version=unit["version"],
    )
    package_page, document_page = pages[0], pages[1]
    if unit["extra_pages"]:
        package_page = [package_page, *unit["extra_pages"]]
    else:
        package_page = [package_page]

    if unit["lines"]:
        package_page[0]["lines"] = _line_facts(unit["lines"])
    if unit["marks"]:
        package_page[0]["marks"] = list(unit["marks"])
    if unit["grid"] is not None:
        document_page["grid"] = unit["grid"]
    return task, [*package_page, document_page]


class ContrastSetTest(unittest.TestCase):
    def test_groups_are_well_formed(self):
        seen: list[str] = []
        for group in cases.GROUPS:
            with self.subTest(group=group["name"]):
                self.assertGreaterEqual(len(group["units"]), 2, "每组至少 2 个单元")
                ids = [unit["id"] for unit in group["units"]]
                self.assertEqual(len(ids), len(set(ids)), "组内单元 ID 必须唯一")
                seen.extend(ids)
        self.assertEqual(len(seen), len(set(seen)), "所有单元 ID 全局唯一")

    def test_every_rule_has_a_contrast_group(self):
        rules = {group["rule"] for group in cases.GROUPS}
        # A 负责 44 条；R001—R006 与 R019—R030 属 B 的视觉族，由 B 交付后再并入。
        expected = {"B001"}
        expected |= {f"R{number:03d}" for number in range(7, 19)}
        expected |= {f"R{number:03d}" for number in range(31, 61)}
        self.assertEqual(expected - rules, set(), "以下规则还没有对照组")

    def test_all_contrast_units(self):
        failed: list[str] = []
        for group in cases.GROUPS:
            for unit in group["units"]:
                task, pages = build_pages(unit)
                frozen = helpers.compile_rule(
                    group["rule"], unit["version"], cases.rule_text(group["rule"], unit["version"])
                )
                result = interpreter.evaluate_unit(task, pages, frozen)
                expected_label, expected_app = unit["expect"]
                actual = (result["label"], result["applicability"])
                with self.subTest(group=group["name"], unit=unit["id"]):
                    self.assertEqual(
                        actual,
                        (expected_label, expected_app),
                        f"{group['name']} / {unit['id']} 期望 {unit['expect']}，"
                        f"实际 {actual}，reason={result.get('reason')}",
                    )
                    if result["applicability"] == "applicable":
                        self.assertTrue(result["evidence"], "completed 结论必须引用真实材料")
                if actual != (expected_label, expected_app):
                    failed.append(f"{group['name']}/{unit['id']}")
        if failed:
            self.fail("未通过的对照组单元：" + "；".join(failed))


if __name__ == "__main__":
    unittest.main()
