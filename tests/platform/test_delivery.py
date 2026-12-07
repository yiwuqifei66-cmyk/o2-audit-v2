"""Submission contract and leakage regressions; no official answers or OCR required."""

import csv
import json
import shutil
import zipfile
from pathlib import Path

import pytest

from o2audit_v2.__main__ import build_parser
from o2audit_v2.build import delivery
from o2audit_v2.build.builder import build_rules_from_sources
from o2audit_v2.official.artifact_hash import path_digest
from o2audit_v2.protocol.io import atomic_write_json


@pytest.fixture
def frozen_delivery(tmp_path):
    out = tmp_path / "delivery"
    sources = []
    for path in sorted((delivery.ROOT / "o2audit_v2/rules/specs").glob("*.json")):
        spec = json.loads(path.read_text(encoding="utf-8"))
        sources.append({"rule_id": spec["rule_id"], "version": spec["rule_version"],
                        "rule_text": "\n".join(q["text"] for q in spec["source_quotes"])})
    build = build_rules_from_sources(sources, {}, out / "artifacts")
    assert not build["errors"]
    delivery.write_ledger(out / "advanced-build-ledger.csv", out / "artifacts", build, [], [], [])
    atomic_write_json(out / "resources.json", delivery.resources_manifest(out / "artifacts"))
    for name in delivery.REQUIRED:
        path = out / name
        if not path.exists() and name != "delivery-manifest.json":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")
    for plugin in delivery.REPORTS:
        atomic_write_json(out / f"reports/{plugin}.json", {
            "plugin_id": plugin, "metrics": {}, "diagnostics": [], "errors": [],
        })
    delivery.write_delivery_manifest(out)
    return out


def test_official_eleven_columns_and_real_hashes(frozen_delivery):
    expected = "rule_id,rule_version,build_status,artifact_version,artifact_sha256,trace_path,shared_capabilities,build_seconds,manual_edit_count,accuracy,machine_review_rate".split(",")
    with (frozen_delivery / "advanced-build-ledger.csv").open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        assert reader.fieldnames == expected
        rows = list(reader)
    assert len(rows) == 60
    assert {row["rule_id"] for row in rows} == {f"R{i:03}" for i in range(1, 61)}
    entries = json.loads((frozen_delivery / "artifacts/artifact_manifest.json").read_text())["entries"]
    for row in rows:
        entry = next(e for e in entries if e["rule_id"] == row["rule_id"])
        assert row["artifact_sha256"] == entry["sha256"] == path_digest(frozen_delivery / "artifacts" / entry["path"])
        assert float(row["build_seconds"]) >= 0
        assert row["accuracy"] == ""  # No fabricated accuracy when no samples exist.
    delivery.validate_delivery(frozen_delivery)


def test_resources_structure_and_no_environment_values(frozen_delivery, monkeypatch):
    monkeypatch.setenv("O2_LLM_API_KEY", "sensitive-key-sentinel")
    monkeypatch.setenv("O2_LLM_BASE_URL", "https://private-gateway.invalid")
    monkeypatch.setenv("O2_LLM_MODEL", "private-model-sentinel")
    resources = delivery.resources_manifest(frozen_delivery / "artifacts")
    assert resources["python"] == "3.12"
    assert resources["dependencies"]
    assert resources["lockfile_sha256"] == path_digest(delivery.ROOT / "uv.lock")
    assert resources["models"]["directory_env"] == "O2_MODELS_DIR"
    assert len(resources["models"]["files"]) == 2
    assert resources["llm"]["optional"] is True
    for model in resources["models"]["files"]:
        assert set(model) == {"filename", "available", "bundled", "bytes", "sha256"}
        assert model["bundled"] is False
        if model["available"]:
            assert len(model["sha256"]) == 64 and model["bytes"] > 0
    text = json.dumps(resources)
    assert "sensitive-key-sentinel" not in text
    assert "private-gateway" not in text
    assert "private-model-sentinel" not in text


@pytest.mark.parametrize("name", [".env", ".env.local", "references/gold.jsonl", ".venv/token", "nested/REFERENCES/gold.jsonl", "reference_predictions.jsonl"])
def test_reused_delivery_rejects_sensitive_files(frozen_delivery, name):
    path = frozen_delivery / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("DO-NOT-EXPORT", encoding="utf-8")
    with pytest.raises(ValueError, match="Forbidden"):
        delivery.validate_delivery(frozen_delivery)


def test_detects_tampered_outputs_and_artifacts(frozen_delivery):
    (frozen_delivery / "predictions.jsonl").write_text("tampered", encoding="utf-8")
    with pytest.raises(ValueError, match="hash mismatch"):
        delivery.validate_delivery(frozen_delivery)


def test_rejects_wrong_ledger_header_even_with_updated_inventory(frozen_delivery):
    path = frozen_delivery / "advanced-build-ledger.csv"
    path.write_text(path.read_text(encoding="utf-8").replace("machine_review_rate", "extra"), encoding="utf-8")
    delivery.write_delivery_manifest(frozen_delivery)
    with pytest.raises(ValueError, match="11 columns"):
        delivery.validate_delivery(frozen_delivery)


def test_zip_allowlist_and_self_check(frozen_delivery, tmp_path):
    source = tmp_path / "source"
    for name in ("docs/RUNBOOK.md", "o2audit_v2/__init__.py", "pyproject.toml", "uv.lock", "README.md", ".gitignore", ".gitattributes"):
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("safe", encoding="utf-8")
    for name in (".env", "runtime/cache.db", "docs/references/answers.jsonl", "o2audit_v2/__pycache__/a.pyc", ".venv/key", "docs/.env.local"):
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("DO-NOT-EXPORT", encoding="utf-8")
    output = tmp_path / "submission.zip"
    result = delivery.pack_submission(source, frozen_delivery, output)
    assert result["safety"] == result["completeness"] == result["crc"] == "PASS"
    with zipfile.ZipFile(output) as archive:
        assert "docs/RUNBOOK.md" in archive.namelist()
        assert "submission/resources.json" in archive.namelist()
        for name in archive.namelist():
            assert not delivery.forbidden_path(Path(name))
            assert b"DO-NOT-EXPORT" not in archive.read(name)


def test_existing_delivery_is_never_overwritten(frozen_delivery):
    with pytest.raises(ValueError, match="already exists"):
        delivery.run_delivery(Path("missing-package"), frozen_delivery)


def test_cli_entries():
    parser = build_parser()
    assert parser.parse_args(["plugins"]).command == "plugins"
    assert parser.parse_args(["deliver", "--out", "runtime/delivery"]).out == Path("runtime/delivery")


def test_documented_llm_environment_and_legacy_fallback(monkeypatch):
    from o2audit_v2.llm.gateway import LLMGateway

    monkeypatch.setenv("O2_LLM_MODEL", "test-model")
    monkeypatch.setenv("O2_LLM_API_KEY", "o2-test-key")
    monkeypatch.setenv("O2_LLM_BASE_URL", "https://o2.invalid/v1/")
    monkeypatch.setenv("OPENAI_API_KEY", "legacy-test-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://legacy.invalid/v1")
    gateway = LLMGateway.from_config()
    assert gateway.is_available()
    assert gateway.base_url == "https://o2.invalid/v1"
    assert gateway._api_key == "o2-test-key"
    assert gateway.model == "test-model"
    monkeypatch.delenv("O2_LLM_API_KEY")
    monkeypatch.delenv("O2_LLM_BASE_URL")
    assert LLMGateway().base_url == "https://legacy.invalid/v1"
    assert LLMGateway()._api_key == "legacy-test-key"


def test_full_delivery_assembly_does_not_copy_official_answers(frozen_delivery, tmp_path, monkeypatch):
    package = tmp_path / "official"
    template = package / "02_协议与评分/60条建设台账模板.csv"
    template.parent.mkdir(parents=True)
    template.write_text(",".join(delivery.LEDGER_COLUMNS) + "\n", encoding="utf-8")
    for name in ("03_公开开发集/inputs/audit_inputs.jsonl",
                 "03_公开开发集/references/audit_gold.jsonl",
                 "03_公开开发集/标注样例/inputs/tasks.jsonl",
                 "03_公开开发集/标注样例/references/annotation_gold.jsonl"):
        path = package / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
    (package / ".env").write_text("SENSITIVE-SENTINEL", encoding="utf-8")
    (package / "03_公开开发集/references/private.txt").write_text("ANSWER-SENTINEL", encoding="utf-8")

    def build(_rules, _config, out):
        shutil.copytree(frozen_delivery / "artifacts", out)
        entries = json.loads((out / "artifact_manifest.json").read_text())["entries"]
        return {"entries": entries, "errors": [], "artifact_sha256": delivery.tree_digest(out),
                "build_seconds": {f"{e['rule_id']}@{e['rule_version']}": 0.01 for e in entries}}

    def infer(_input, _artifacts, out):
        out.write_text("", encoding="utf-8")
        Path(f"{out}.trace.jsonl").write_text("", encoding="utf-8")
        return []

    def annotate(_input, _targets, _artifacts, out):
        infer(_input, _artifacts, out)
        Path(f"{out}.errors.json").write_text("[]", encoding="utf-8")
        return []

    monkeypatch.setattr(delivery, "run_build", build)
    monkeypatch.setattr(delivery, "run_infer", infer)
    monkeypatch.setattr(delivery, "run_annotate", annotate)
    monkeypatch.setattr(delivery, "score_annotations", lambda *args: (7.0, []))
    monkeypatch.setattr(delivery, "run_plugin", lambda plugin, *args, **kwargs: {
        "plugin_id": plugin, "metrics": {}, "diagnostics": [], "errors": []})
    out = tmp_path / "assembled"
    delivery.run_delivery(package, out)
    delivery.validate_delivery(out)
    for path, relative in delivery.safe_files(out):
        assert not delivery.forbidden_path(relative)
        assert b"SENSITIVE-SENTINEL" not in path.read_bytes()
        assert b"ANSWER-SENTINEL" not in path.read_bytes()
