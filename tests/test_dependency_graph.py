"""依赖图与影响分析（A-INCR-02）的回归测试。"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import pathlib
import unittest

from o2audit_v2.engine import ops

ROOT = pathlib.Path(__file__).resolve().parents[1]
GRAPH = ROOT / "o2audit_v2" / "rules" / "dependency_graph.json"
SPECS = ROOT / "o2audit_v2" / "rules" / "specs"


def load_impact():
    path = ROOT / "scripts" / "impact.py"
    spec = importlib.util.spec_from_file_location("impact", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def spec_deps() -> dict[str, list[str]]:
    out = {}
    for path in sorted(SPECS.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        rid, ver = path.stem.split("@")
        out[f"{rid}@{ver}"] = sorted(data.get("operator_dependencies", []))
    return out


class DependencyGraphTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = json.loads(GRAPH.read_text(encoding="utf-8"))
        cls.impact = load_impact()

    def test_graph_covers_exactly_the_44_specs(self):
        self.assertEqual(sorted(self.graph["rules"]), sorted(spec_deps()))

    def test_rule_edges_match_specs(self):
        self.assertEqual(self.graph["rules"], spec_deps())

    def test_every_edge_points_at_a_registered_operator(self):
        for op in self.graph["ops"]:
            self.assertIn(op, ops.CHECKS, f"{op} 不在 engine.ops.CHECKS 中")

    def test_ops_index_is_the_inverse_of_rules_index(self):
        rebuilt: dict[str, list[str]] = {}
        for key, deps in self.graph["rules"].items():
            for op in deps:
                rebuilt.setdefault(op, []).append(key)
        self.assertEqual(
            {op: sorted(keys) for op, keys in self.graph["ops"].items()},
            {op: sorted(keys) for op, keys in rebuilt.items()},
        )

    def test_reuse_index_is_symmetric_and_accurate(self):
        rules = self.graph["rules"]
        reuse = self.graph["reuse"]
        for key, others in reuse.items():
            for other, shared in others.items():
                self.assertEqual(shared, sorted(set(rules[key]) & set(rules[other])))
                self.assertIn(key, reuse[other])
                self.assertEqual(reuse[other][key], shared)

    def test_carrier_change_rebuilds_b001_and_r022(self):
        affected, unknown = self.impact.affected_by_ops(self.graph, ["carrier"])
        self.assertEqual(unknown, [])
        self.assertEqual(sorted(affected), ["B001@3.0", "B001@3.1", "R022@3.0"])

    def test_shared_text_operator_rebuilds_all_its_users(self):
        affected, _ = self.impact.affected_by_ops(self.graph, ["text_required"])
        self.assertEqual(sorted(affected), ["R031@3.0", "R055@3.0", "R056@3.0"])

    def test_unknown_operator_is_reported(self):
        affected, unknown = self.impact.affected_by_ops(self.graph, ["no_such_op"])
        self.assertEqual(affected, set())
        self.assertEqual(unknown, ["no_such_op"])

    def test_check_command_passes_on_current_graph(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.impact.main(["--check"]), 0)

    def test_ops_cli_returns_rebuild_and_reuse(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.impact.main(["--ops", "carrier", "--json"]), 0)


if __name__ == "__main__":
    unittest.main()
