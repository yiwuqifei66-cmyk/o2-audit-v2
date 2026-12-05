"""[Owner: Role C] 确定性规则构建、产物哈希绑定、增量指纹复用与 ArtifactStore 加载器。"""

from __future__ import annotations

import re
import shutil
import tempfile
import time
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from .. import PROTOCOL_VERSION
from ..engine.compiler import CompileError, compile_rule, export_sop_document
from ..official.artifact_hash import digest_obj, path_digest, tree_digest
from ..official.contracts import strict_loads
from ..protocol.io import atomic_write_json, read_json, resolve_safe_material

RULE_ID_RE = re.compile(r"^(?:B001|R00[1-9]|R0[1-5][0-9]|R060)$")
VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+(?:\.[0-9]+)?$")
ENGINE_DIR = Path(__file__).resolve().parent.parent / "engine"


@dataclass
class ParsedRules:
    sources: list[dict]
    errors: list[dict]
    duplicate_count: int


def parse_rules_jsonl(text: str) -> ParsedRules:
    """严格逐行解析 rules.jsonl，保留全部合法记录、统计重复项、精确定位坏行行号。"""
    entries: dict[tuple[str, str], dict] = {}
    errors: list[dict] = []
    duplicates = 0

    for line_no, raw in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        if not raw.strip():
            continue
        item = None
        try:
            item = strict_loads(raw)
            if not isinstance(item, dict):
                raise ValueError("规则行必须为 JSON 对象")
            rule_id = item.get("rule_id")
            version = item.get("version") or item.get("rule_version")
            rule_text = item.get("rule_text")
            if not isinstance(rule_id, str) or not RULE_ID_RE.fullmatch(rule_id):
                raise ValueError(f"非法或超出目录的 rule_id：{rule_id!r}")
            if not isinstance(version, str) or not VERSION_RE.fullmatch(version):
                raise ValueError(f"非法规则版本：{version!r}")
            if not isinstance(rule_text, str) or not rule_text.strip():
                raise ValueError("rule_text 不能为空")
            key = (rule_id, version)
            if key in entries:
                if entries[key] != item:
                    raise ValueError(f"同规则同版本 {rule_id}@{version} 原文冲突")
                duplicates += 1
                continue
            entries[key] = item
        except (ValueError, TypeError) as exc:
            errors.append(
                {
                    "line": line_no,
                    "rule_id": item.get("rule_id") if isinstance(item, dict) else None,
                    "code": "invalid_rule",
                    "message": str(exc),
                }
            )
    return ParsedRules(list(entries.values()), errors, duplicates)


@cache
def _engine_capability_hashes() -> dict[str, str]:
    """计算共享引擎核心文件字节哈希，绑定到冻结产物防源码漂移。"""
    files = ("compiler.py", "interpreter.py", "ops.py")
    return {name[:-3]: path_digest(ENGINE_DIR / name) for name in files if (ENGINE_DIR / name).is_file()}


def _normalize_vision_config(config: dict) -> dict:
    vision = config.get("vision", {})
    if vision is None:
        vision = {}
    if not isinstance(vision, dict):
        raise ValueError("config.vision 必须为 JSON 对象")
    unknown_keys = set(vision) - {"retry_ocr"}
    if unknown_keys:
        raise ValueError(f"config.vision 包含不支持的配置键：{sorted(unknown_keys)}")
    retry_ocr = vision.get("retry_ocr", False)
    if type(retry_ocr) is not bool:
        raise ValueError("config.vision.retry_ocr 必须为布尔值")
    return {"retry_ocr": retry_ocr}


def freeze_rule_artifact(rule_source: dict, config: dict) -> tuple[dict, str]:
    """调用 A 的 compile_rule 生成可冻结、含确定性指纹与能力哈希的产物字典。"""
    vision_cfg = _normalize_vision_config(config)
    llm_cfg = config.get("llm") if isinstance(config.get("llm"), dict) else {}
    model_name = llm_cfg.get("model") or config.get("model")

    compile_cfg = {
        "artifact_version": "pending",
        "strict_params": config.get("strict_params", True),
        "verify_thresholds": config.get("verify_thresholds", True),
    }
    if "specs_dir" in config:
        compile_cfg["specs_dir"] = config["specs_dir"]

    frozen = compile_rule(rule_source, compile_cfg)
    payload = {
        **frozen,
        "schema_version": PROTOCOL_VERSION,
        "capabilities": _engine_capability_hashes(),
        "vision": vision_cfg,
        "llm": {"model": model_name} if model_name else {},
    }
    # 计算去除 artifact_version 后的稳定内容指纹
    fingerprint_basis = {k: v for k, v in payload.items() if k != "artifact_version"}
    fingerprint = digest_obj(fingerprint_basis)
    artifact_version = f"{payload['rule_id']}-{payload['rule_version']}-{fingerprint[:20]}"
    payload["artifact_version"] = artifact_version
    return payload, fingerprint


def build_rules_from_sources(
    sources: list[dict],
    config: dict,
    out_dir: Path,
    *,
    import_errors: list[dict] | None = None,
    cache_dir: Path | None = None,
) -> dict:
    """清空重建冻结产物目录，支持单条异常隔离、内容指纹增量复用与确定性目录树哈希。"""
    out_dir = Path(out_dir)
    out_dir.parent.mkdir(parents=True, exist_ok=True)

    entries: list[dict] = []
    failures: list[dict] = list(import_errors or [])
    timings: dict[str, float] = {}
    reused_count = 0

    with tempfile.TemporaryDirectory(prefix=".build-staging-", dir=out_dir.parent) as tmp_root:
        staging = Path(tmp_root) / "artifacts"
        rules_dir = staging / "rules"
        rules_dir.mkdir(parents=True, exist_ok=True)

        sorted_sources = sorted(
            sources,
            key=lambda item: (item["rule_id"], item.get("version") or item.get("rule_version") or ""),
        )
        for source in sorted_sources:
            rule_id = source["rule_id"]
            version = source.get("version") or source.get("rule_version") or ""
            started = time.perf_counter_ns()
            try:
                artifact, fingerprint = freeze_rule_artifact(source, config)
            except (CompileError, ValueError, KeyError, TypeError, FileNotFoundError) as exc:
                failures.append(
                    {
                        "rule_id": rule_id,
                        "rule_version": version,
                        "code": "build_error",
                        "message": str(exc),
                    }
                )
                continue

            artifact_version = artifact["artifact_version"]
            dest = rules_dir / f"{artifact_version}.json"
            cached_file = (Path(cache_dir) / f"{fingerprint}.json") if cache_dir else None
            if cached_file is not None and cached_file.is_file():
                shutil.copyfile(cached_file, dest)
                reused_count += 1
            else:
                atomic_write_json(dest, artifact)
                if cached_file is not None:
                    cached_file.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(dest, cached_file)

            entries.append(
                {
                    "rule_id": rule_id,
                    "rule_version": version,
                    "artifact_version": artifact_version,
                    "path": dest.relative_to(staging).as_posix(),
                    "sha256": path_digest(dest),
                }
            )
            timings[f"{rule_id}@{version}"] = (time.perf_counter_ns() - started) / 1_000_000_000

            # 为基础规则自动导出与冻结产物同源的官方 SOP & Policy JSON
            if rule_id == "B001":
                sop_doc = export_sop_document(artifact)
                atomic_write_json(staging / f"B001-{version}-SOP-and-policy.json", sop_doc)

        atomic_write_json(staging / "artifact_manifest.json", {"entries": entries})
        atomic_write_json(
            staging / "build_report.json",
            {
                "schema_version": PROTOCOL_VERSION,
                "built": len(entries),
                "errors": failures,
            },
        )

        # 清空目标目录后原子切换，保证零旧文件残留
        if out_dir.exists():
            shutil.rmtree(out_dir)
        staging.rename(out_dir)

    root_sha256 = tree_digest(out_dir)
    return {
        "entries": entries,
        "errors": failures,
        "reused": reused_count,
        "build_seconds": timings,
        "artifact_sha256": root_sha256,
    }


def run_build(rules_path: Path, config_path: Path, out_dir: Path, *, cache_dir: Path | None = None) -> dict:
    """执行官方 build 命令：读取 rules.jsonl + config.json，构建确定性冻结产物目录。"""
    parsed = parse_rules_jsonl(Path(rules_path).read_text(encoding="utf-8-sig"))
    config = read_json(Path(config_path))
    report = build_rules_from_sources(
        parsed.sources,
        config,
        Path(out_dir),
        import_errors=parsed.errors,
        cache_dir=cache_dir,
    )
    atomic_write_json(
        Path(out_dir).with_name(Path(out_dir).name + ".build-metrics.json"),
        {
            "schema_version": PROTOCOL_VERSION,
            "artifact_sha256": report["artifact_sha256"],
            "built": len(report["entries"]),
            "reused": report["reused"],
            "build_seconds": report["build_seconds"],
            "manual_interventions": 0,
        },
    )
    return report


class ArtifactStore:
    """严格只读产物加载器：按 (rule_id, rule_version) 精确查找并校验文件与引擎能力哈希。"""

    def __init__(self, directory: Path, *, verify_capabilities: bool = True) -> None:
        self.directory = Path(directory).resolve(strict=True)
        self.verify_capabilities = verify_capabilities
        self.entries: dict[tuple[str, str], dict] = {}
        self._loaded: dict[tuple[str, str], tuple[dict, dict]] = {}

        manifest = read_json(self.directory / "artifact_manifest.json")
        raw_entries = manifest.get("entries")
        if not isinstance(raw_entries, list):
            raise ValueError("artifact_manifest.json 缺少有效的 entries 列表")
        for entry in raw_entries:
            key = (entry["rule_id"], entry["rule_version"])
            if key in self.entries:
                raise ValueError(f"artifact_manifest.json 存在重复规则版本：{key}")
            self.entries[key] = entry

    def get(self, rule_id: str, rule_version: str) -> tuple[dict, dict]:
        key = (rule_id, rule_version)
        if key not in self.entries:
            raise KeyError(f"产物清单未包含指定规则版本：{rule_id}@{rule_version}")
        if key not in self._loaded:
            info = self.entries[key]
            path = resolve_safe_material(self.directory, info["path"])
            if path_digest(path) != info["sha256"]:
                raise ValueError(f"规则产物文件哈希校验不通过：{rule_id}@{rule_version}")
            artifact = read_json(path)
            if (artifact.get("rule_id"), artifact.get("rule_version")) != key:
                raise ValueError(f"规则产物内部标识与清单不匹配：{rule_id}@{rule_version}")
            if self.verify_capabilities:
                current_caps = _engine_capability_hashes()
                for cap_name, expected_hash in (artifact.get("capabilities") or {}).items():
                    if current_caps.get(cap_name) != expected_hash:
                        raise ValueError(
                            f"引擎能力 {cap_name} 与冻结产物不一致，请使用匹配源码或重新 build"
                        )
            self._loaded[key] = (info, artifact)
        return self._loaded[key]
