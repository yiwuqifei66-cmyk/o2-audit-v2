"""仓库骨架冒烟校验：确认包导入、契约 JSON 语法与官方 1.3.1 协议基线完整无损。"""

from __future__ import annotations

import json
from pathlib import Path

from o2audit_v2 import PROTOCOL_VERSION
from o2audit_v2.official import artifact_hash, contracts


def test_skeleton_integrity() -> None:
    root = Path(__file__).resolve().parents[1]
    assert PROTOCOL_VERSION == "1.3.1"
    for schema_name in ("facts.schema.json", "spec.schema.json"):
        schema_path = root / "contracts" / schema_name
        assert schema_path.is_file()
        data = json.loads(schema_path.read_text(encoding="utf-8"))
        assert data["type"] == "object"
    assert callable(artifact_hash.tree_digest)
    assert callable(contracts.prediction_errors)
