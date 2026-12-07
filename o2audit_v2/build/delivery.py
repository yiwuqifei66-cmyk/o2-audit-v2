"""Generate auditable submission files; reference answers are evaluation-only inputs."""

from __future__ import annotations

import csv
import json
import os
import tempfile
import tomllib
import zipfile
from pathlib import Path

from ..official.artifact_hash import path_digest, tree_digest
from ..official.contracts import read_rows
from ..official.quality import metric, score_annotations
from ..plugins.runner import run_plugin
from ..protocol.io import atomic_write_json, read_json
from .builder import ArtifactStore, run_build
from .pipeline import run_annotate, run_infer

ROOT = Path(__file__).resolve().parents[2]
LEDGER_COLUMNS = (
    "rule_id", "rule_version", "build_status", "artifact_version", "artifact_sha256",
    "trace_path", "shared_capabilities", "build_seconds", "manual_edit_count",
    "accuracy", "machine_review_rate",
)
REPORTS = ("conclusion", "evidence", "compare", "gate")
REQUIRED = (
    "delivery-manifest.json",
    "advanced-build-ledger.csv", "resources.json", "predictions.jsonl",
    "predictions.jsonl.trace.jsonl", "annotations.jsonl", "annotation-report.json",
    "artifacts/artifact_manifest.json", "artifacts/B001-3.0-SOP-and-policy.json",
    "artifacts/B001-3.1-SOP-and-policy.json",
    *(f"reports/{name}.json" for name in REPORTS),
)
EXCLUDED = {
    "runtime", ".venv", ".git", "__pycache__", ".pytest_cache", ".mypy_cache",
    ".ruff_cache", "references", "node_modules",
}


def forbidden_path(path: Path) -> bool:
    parts = [part.lower() for part in path.parts]
    return any(
        part in EXCLUDED or part.startswith(".env") or "secret" in part or "api_key" in part
        for part in parts
    ) or path.suffix.lower() in {".pyc", ".pyo", ".pem", ".key", ".sqlite3", ".db"} or path.name.lower().startswith("reference_")


def safe_files(root: Path):
    """Reject links/junctions and sensitive paths, including in reused deliveries."""
    if root.is_symlink() or root.is_junction():
        raise ValueError("Submission root must not be a link")
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or path.is_junction():
            raise ValueError(f"Links are forbidden: {path.name}")
        relative = path.relative_to(root)
        if forbidden_path(relative):
            raise ValueError(f"Forbidden submission path: {relative}")
        if path.is_file():
            yield path, relative


def write_ledger(out: Path, artifacts: Path, build: dict, tasks: list, predictions: list,
                 references: list, ledger: Path = ROOT / "o2audit_v2/rules/ledger.csv") -> None:
    with ledger.open(encoding="utf-8-sig", newline="") as stream:
        rules = [row for row in csv.DictReader(stream) if row["rule_id"].startswith("R")]
    if len(rules) != 60 or {r["rule_id"] for r in rules} != {f"R{i:03}" for i in range(1, 61)}:
        raise ValueError("Source ledger must contain exactly R001-R060")
    store = ArtifactStore(artifacts)
    with out.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=LEDGER_COLUMNS)
        writer.writeheader()
        for rule in rules:
            rid, version = rule["rule_id"], rule["version"]
            entry, frozen = store.get(rid, version)
            selected = [t for t in tasks if (t["rule_id"], t["rule_version"]) == (rid, version)]
            ids = {t["audit_unit_id"] for t in selected}
            scores = metric([r for r in references if r["audit_unit_id"] in ids],
                            [p for p in predictions if p["audit_unit_id"] in ids], selected,
                            {f"{rid}@{version}": entry["artifact_version"]})
            writer.writerow(dict(zip(LEDGER_COLUMNS, (
                rid, version, "completed", entry["artifact_version"], entry["sha256"],
                "predictions.jsonl.trace.jsonl", ";".join(sorted(frozen.get("capabilities", {}))),
                build["build_seconds"][f"{rid}@{version}"], 0,
                scores["accuracy"], scores["machine_review_rate"],
            ))))


def resources_manifest(artifacts: Path) -> dict:
    from ..extract.ocr import _discover_models_dir

    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    models_dir = _discover_models_dir()
    models = []
    for name in ("PP-OCRv6_det_small.onnx", "PP-OCRv6_rec_small.onnx"):
        path = models_dir / name if models_dir else None
        available = bool(path and path.is_file())
        models.append({"filename": name, "available": available, "bundled": False,
                       "bytes": path.stat().st_size if available else None,
                       "sha256": path_digest(path) if available else None})
    return {
        "schema_version": "1.0", "protocol_version": "1.3.1", "python": "3.12",
        "dependencies": project["project"]["dependencies"],
        "dependency_groups": project.get("dependency-groups", {}),
        "lockfile": "uv.lock", "lockfile_sha256": path_digest(ROOT / "uv.lock"),
        "artifact_sha256": tree_digest(artifacts),
        "models": {"directory_env": "O2_MODELS_DIR", "files": models,
                   "fallback": "RapidOCR default model resolution; may download on first use"},
        "llm": {"optional": True, "used_for_delivery": False,
                "environment_variables": ["O2_LLM_API_KEY", "O2_LLM_BASE_URL", "O2_LLM_MODEL"],
                "configuration": "OpenAI-compatible gateway, runtime environment only; no credentials exported"},
        "measurement": {"cost_units": None, "manual_build_edits": 0,
                        "scope": "This build only; prior source authoring is not counted",
                        "timings": "artifacts.build-metrics.json"},
        "evaluation": {"scope": "public development data only",
                       "comparison": "identity baseline/candidate smoke test, not an iteration improvement claim",
                       "gate_sets": "B001 repair; R001-R060 protected; identical baseline/candidate"},
        "security": {"references_bundled": False, "credentials_bundled": False},
    }


def run_delivery(package_root: Path, out: Path) -> dict:
    package_root, out = package_root.resolve(), out.resolve()
    # Never overwrite a frozen delivery or mix it with an existing directory.
    if out.exists():
        raise ValueError("Delivery output already exists; select a new directory or use -SkipDeliver")
    template = package_root / "02_协议与评分/60条建设台账模板.csv"
    with template.open(encoding="utf-8-sig", newline="") as stream:
        if tuple(next(csv.reader(stream))) != LEDGER_COLUMNS:
            raise ValueError("Official ledger columns differ from the supported 11-column contract")
    sample = package_root / "04_最小对接样例"
    dev = package_root / "03_公开开发集"
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".delivery-", dir=out.parent) as temp:
        staging = Path(temp) / "submission"
        staging.mkdir()
        artifacts = staging / "artifacts"
        # Deliberately use a credential-free build config, never copy user config/.env.
        config = Path(temp) / "config.json"
        atomic_write_json(config, {})
        print("Delivery: building frozen artifacts", flush=True)
        build = run_build(sample / "rules.jsonl", config, artifacts)
        if build["errors"] or len(build["entries"]) != 62:
            raise ValueError("Delivery requires all 62 rule versions to build successfully")
        inputs = dev / "inputs/audit_inputs.jsonl"
        print("Delivery: running public inference and annotation", flush=True)
        predictions = run_infer(inputs, artifacts, staging / "predictions.jsonl")
        tasks = read_rows(inputs, missing_ok=False)
        annotation_dir = dev / "标注样例"
        annotations = run_annotate(annotation_dir / "inputs/tasks.jsonl",
                                   annotation_dir / "inputs/targets.jsonl", artifacts,
                                   staging / "annotations.jsonl")
        annotation_errors = json.loads((staging / "annotations.jsonl.errors.json").read_text(encoding="utf-8"))
        if any(p["execution_status"] != "completed" for p in predictions) or annotation_errors:
            raise ValueError("Inference or annotation execution failed")
        # References are read only AFTER outputs are frozen, and never copied.
        references = read_rows(dev / "references/audit_gold.jsonl", missing_ok=False)
        versions = {f"{e['rule_id']}@{e['rule_version']}": e["artifact_version"] for e in build["entries"]}
        context = {"artifact_versions": versions, "baseline_outputs": predictions,
                   "versions": {"baseline": versions, "candidate": versions}}
        print("Delivery: running four isolated read-only plugins", flush=True)
        for plugin in REPORTS:
            plugin_tasks, plugin_refs = tasks, references
            plugin_context = dict(context)
            if plugin == "gate":
                plugin_tasks = [t for t in tasks if t["rule_id"] == "B001"]
                plugin_refs = [r for r in references if r["rule_id"] == "B001"]
                protected_tasks = [t for t in tasks if t["rule_id"] != "B001"]
                protected_refs = [r for r in references if r["rule_id"] != "B001"]
                plugin_context["protected"] = {"inputs": protected_tasks, "references": protected_refs}
                plugin_context["predictions"] = {
                    f"{version}_{group}": [p for p in predictions if (p["rule_id"] == "B001") == (group == "repair")]
                    for version in ("baseline", "candidate") for group in ("repair", "protected")
                }
            report = run_plugin(plugin, plugin_tasks, predictions, plugin_refs, context=plugin_context)
            if report["errors"]:
                raise ValueError(f"Delivery plugin failed: {plugin}")
            atomic_write_json(staging / f"reports/{plugin}.json", report)
        score, details = score_annotations(
            read_rows(annotation_dir / "references/annotation_gold.jsonl", missing_ok=False),
            annotations, read_rows(annotation_dir / "inputs/tasks.jsonl", missing_ok=False))
        atomic_write_json(staging / "annotation-report.json", {"score7": score, "details": details})
        write_ledger(staging / "advanced-build-ledger.csv", artifacts, build, tasks, predictions, references)
        atomic_write_json(staging / "resources.json", resources_manifest(artifacts))
        write_delivery_manifest(staging)
        validate_delivery(staging)
        staging.rename(out)
    return {"directory": str(out), "rules": 62, "predictions": len(predictions),
            "annotations": len(annotations), "artifact_sha256": build["artifact_sha256"]}


def write_delivery_manifest(directory: Path) -> None:
    atomic_write_json(directory / "delivery-manifest.json", {
        "schema_version": "1.0",
        "files": {relative.as_posix(): path_digest(path) for path, relative in safe_files(directory)
                  if relative.as_posix() != "delivery-manifest.json"},
    })


def validate_delivery(directory: Path) -> None:
    files = {relative.as_posix() for _, relative in safe_files(directory)}
    missing = set(REQUIRED) - files
    if missing:
        raise ValueError(f"Incomplete delivery: {sorted(missing)}")
    manifest = read_json(directory / "delivery-manifest.json")
    actual = {relative.as_posix(): path_digest(path) for path, relative in safe_files(directory)
              if relative.as_posix() != "delivery-manifest.json"}
    if manifest.get("files") != actual:
        raise ValueError("Delivery file inventory/hash mismatch")
    resources = read_json(directory / "resources.json")
    if (resources.get("schema_version") != "1.0" or resources.get("python") != "3.12"
            or not isinstance(resources.get("dependencies"), list)
            or resources.get("security") != {"references_bundled": False, "credentials_bundled": False}
            or resources.get("llm", {}).get("environment_variables") != ["O2_LLM_API_KEY", "O2_LLM_BASE_URL", "O2_LLM_MODEL"]):
        raise ValueError("Invalid resources manifest")
    if resources["artifact_sha256"] != tree_digest(directory / "artifacts"):
        raise ValueError("Frozen artifact directory hash mismatch")
    store = ArtifactStore(directory / "artifacts")
    for rule_id, version in store.entries:
        store.get(rule_id, version)
    with (directory / "advanced-build-ledger.csv").open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) != LEDGER_COLUMNS:
            raise ValueError("Delivery ledger must have exactly the official 11 columns")
        rows = list(reader)
    if len(rows) != 60 or {r["rule_id"] for r in rows} != {f"R{i:03}" for i in range(1, 61)}:
        raise ValueError("Delivery ledger must contain exactly R001-R060")
    for row in rows:
        entry, _ = store.get(row["rule_id"], row["rule_version"])
        if row["artifact_sha256"] != entry["sha256"] or row["artifact_version"] != entry["artifact_version"]:
            raise ValueError("Ledger artifact binding mismatch")
    for plugin in REPORTS:
        report = read_json(directory / f"reports/{plugin}.json")
        if report["plugin_id"] != plugin or report["errors"]:
            raise ValueError(f"Invalid plugin report: {plugin}")


def pack_submission(source: Path, delivery: Path, output: Path) -> dict:
    """Allowlist source trees; validate the delivery and inspect ZIP before publishing."""
    source, delivery, output = source.resolve(), delivery.resolve(), output.resolve()
    validate_delivery(delivery)
    entries = []
    for name in ("o2audit_v2", "contracts", "docs", "scripts", "tests"):
        root = source / name
        if root.is_symlink() or root.is_junction():
            raise ValueError(f"Source links are forbidden: {name}")
        for path in sorted(root.rglob("*")):
            relative = path.relative_to(source)
            if forbidden_path(relative):
                continue
            if path.is_symlink() or path.is_junction():
                raise ValueError(f"Source links are forbidden: {relative}")
            if path.is_file():
                entries.append((path, relative.as_posix()))
    for name in ("pyproject.toml", "uv.lock", "README.md", ".gitignore", ".gitattributes"):
        entries.append((source / name, name))
    entries.extend((path, f"submission/{relative.as_posix()}") for path, relative in safe_files(delivery))
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".pack-", dir=output.parent) as temp:
        archive = Path(temp) / "submission.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zipped:
            for path, name in entries:
                data = path.read_bytes()
                keys = [os.environ.get(name, "") for name in ("O2_LLM_API_KEY", "OPENAI_API_KEY")]
                private_key_marker = b"-----BEGIN " + b"PRIVATE KEY-----"
                if any(key and key.encode() in data for key in keys) or private_key_marker in data:
                    raise ValueError(f"Credential content detected: {name}")
                zipped.writestr(name, data)
        with zipfile.ZipFile(archive) as zipped:
            names = zipped.namelist()
            if zipped.testzip() is not None or any(forbidden_path(Path(name)) for name in names):
                raise ValueError("ZIP safety/CRC check failed")
            required = {"docs/RUNBOOK.md", "pyproject.toml", "uv.lock", *(f"submission/{n}" for n in REQUIRED)}
            if not required.issubset(names) or not any(n.startswith("o2audit_v2/") for n in names):
                raise ValueError("ZIP completeness check failed")
        archive.replace(output)
    return {"zip": str(output), "files": len(entries), "bytes": output.stat().st_size,
            "sha256": path_digest(output), "safety": "PASS", "completeness": "PASS", "crc": "PASS"}


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Pack an existing validated delivery")
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--delivery", type=Path, required=True)
    parser.add_argument("--zip", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(pack_submission(args.source, args.delivery, args.zip), ensure_ascii=False, indent=2))
