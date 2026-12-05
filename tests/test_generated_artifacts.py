"""生成物一致性（A-REUSE-02 第 4 项）的回归测试。

`scripts/check_generated.py` 会重跑三个生成器并比较生成物内容摘要。
测试在这里跑一次，意味着"手改生成物"会让整个测试套件失败。
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
GENERATED_FILES = [
    ROOT / "o2audit_v2" / "rules" / "ledger.csv",
    ROOT / "o2audit_v2" / "rules" / "dependency_graph.json",
    ROOT / "docs" / "policy.md",
    ROOT / "docs" / "sop-B001-3.0.md",
    ROOT / "docs" / "sop-B001-3.1.md",
]


def load_checker():
    path = ROOT / "scripts" / "check_generated.py"
    spec = importlib.util.spec_from_file_location("check_generated", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class GeneratedArtifactsTest(unittest.TestCase):
    def test_generated_files_exist(self):
        for path in GENERATED_FILES:
            self.assertTrue(path.is_file(), f"缺少生成物：{path}")

    def test_sop_json_count_matches_specs(self):
        specs = list((ROOT / "o2audit_v2" / "rules" / "specs").glob("*.json"))
        docs = list((ROOT / "docs" / "sop").glob("*-SOP-and-policy.json"))
        self.assertEqual(len(docs), len(specs))

    def test_generators_are_idempotent(self):
        checker = load_checker()
        with contextlib.redirect_stdout(io.StringIO()):
            code = checker.main(["--json"])
        self.assertEqual(code, 0, "生成物与脚本重跑结果不一致：手改过，或改了生成逻辑没重跑")

    def test_no_regeneration_does_not_write(self):
        """`--no-regenerate` 只做诊断：不写文件，报告里给出未提交的生成物。"""
        checker = load_checker()
        before = checker.snapshot()
        with contextlib.redirect_stdout(io.StringIO()) as out:
            checker.main(["--json", "--no-regenerate"])
        self.assertEqual(checker.snapshot(), before, "--no-regenerate 不应写任何生成物")
        report = json.loads(out.getvalue())
        self.assertIn("drifted", report)
        self.assertIn("ok", report)


if __name__ == "__main__":
    unittest.main()
