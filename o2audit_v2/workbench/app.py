"""[Owner: Role C] FastAPI 本地审核工作台 HTTP 边界（覆盖 P-TASK-01..16 与 P-UX-01..04 五大视图）。"""

from __future__ import annotations

import io
import shutil
import tempfile
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ..build.builder import ArtifactStore, parse_rules_jsonl
from ..build.pipeline import FactsExtractor
from ..official.contracts import ContractError, input_errors, read_rows, safe_relative
from ..protocol.io import json_string, resolve_safe_material
from ..store.db import new_id
from .service import DEMO_AUDIT_ID, PRIMARY_PLUGINS, WorkbenchService

STATIC_DIR = Path(__file__).parent / "static"
IMPORT_LIMIT_BYTES = 64 * 1024 * 1024


class BuildRequest(BaseModel):
    rule: str | None = None
    candidate: bool = False


class AuditRequest(BaseModel):
    dataset: str
    selection: str | None = None
    release: str | None = None


class EvaluateRequest(BaseModel):
    audit: str


class CompareRequest(BaseModel):
    baseline: str
    candidate: str
    dataset: str


class ActivateRequest(BaseModel):
    candidate: str
    comparison: str


class RollbackRequest(BaseModel):
    release: str


class PluginToggleRequest(BaseModel):
    enabled: bool


def _compact_job(job: dict) -> dict:
    return {
        k: job[k]
        for k in ("id", "kind", "status", "created", "updated", "error", "attempts", "recovered", "retry_of")
    }


def _import_dataset_zip(service: WorkbenchService, filename: str, data: bytes) -> str:
    if len(data) > IMPORT_LIMIT_BYTES:
        raise ValueError("压缩包超过 64 MiB 本地导入上限。")
    dataset_id = new_id()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = {info.filename: info for info in archive.infolist() if not info.is_dir()}
        if len(files) > 6000 or sum(info.file_size for info in files.values()) > 256 * 1024 * 1024:
            raise ValueError("压缩包包含过多或过大的文件。")
        if any(not safe_relative(name) for name in files):
            raise ValueError("压缩包内存在不安全的相对路径。")
        task_names = [k for k in files if PurePosixPath(k).name in {"audit_inputs.jsonl", "tasks.jsonl"}]
        if len(task_names) != 1:
            raise ValueError("压缩包须包含唯一的 audit_inputs.jsonl 或 tasks.jsonl。")
        task_name = task_names[0]
        parent = PurePosixPath(task_name).parent

        service.root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=service.root, prefix=".dataset-") as tmp_dir:
            folder = Path(tmp_dir) / "data"
            folder.mkdir()
            task_path = folder / "tasks.jsonl"
            task_path.write_bytes(archive.read(task_name))

            tasks = read_rows(task_path, missing_ok=False)
            seen_ids: set[str] = set()
            copied: set[str] = set()
            for task in tasks:
                errs = input_errors(task)
                if errs or task["audit_unit_id"] in seen_ids:
                    raise ValueError(f"任务单元无效或重复：{task.get('audit_unit_id', '')} {' '.join(errs)}")
                seen_ids.add(task["audit_unit_id"])
                for mat in task["materials"]:
                    rel = mat["relative_path"]
                    if rel in copied:
                        continue
                    zip_key = (parent / rel).as_posix()
                    info = files.get(zip_key)
                    if info is None:
                        raise ValueError(f"压缩包缺少任务引用的材料：{rel}")
                    dest = folder.joinpath(*PurePosixPath(rel).parts)
                    if dest == task_path:
                        raise ValueError("材料路径与任务文件冲突。")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(archive.read(info))
                    copied.add(rel)

            final_dir = service.root / "datasets" / dataset_id
            final_dir.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(folder), str(final_dir))
            service.register_dataset(dataset_id, Path(filename).name, final_dir / "tasks.jsonl")
    return dataset_id


def create_app(
    runtime_dir: Path,
    *,
    facts_extractor: FactsExtractor | None = None,
    package_root: Path | None = None,
) -> FastAPI:
    service = WorkbenchService(runtime_dir, facts_extractor=facts_extractor, package_root=package_root)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        service.start()
        try:
            yield
        finally:
            service.stop()

    app = FastAPI(title="SHEIN O2 商品审核工作台 (v2)", version="0.1.0", lifespan=lifespan)
    app.state.workbench = service
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.exception_handler(ValueError)
    @app.exception_handler(FileNotFoundError)
    @app.exception_handler(ContractError)
    @app.exception_handler(zipfile.BadZipFile)
    async def handle_bad_request(_request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/status")
    def status():
        active_id = service.store.get_setting("active_release")
        active = service.store.one("SELECT id, sha256 FROM releases WHERE id = ?", active_id) if active_id else None
        rules = service.store.all("SELECT rule_id, version FROM rule_source")
        return {
            "active": active,
            "advanced_count": len({r["rule_id"] for r in rules if r["rule_id"].startswith("R")}),
            "rule_versions": len(rules),
            "official_ready": service.package.is_dir(),
            "demo_audit_id": DEMO_AUDIT_ID,
        }

    @app.post("/api/rules/public")
    def import_public():
        return service.import_public_rules()

    @app.post("/api/rules/import")
    def import_rules(file: UploadFile = File(...)):
        data = file.file.read(IMPORT_LIMIT_BYTES + 1)
        if len(data) > IMPORT_LIMIT_BYTES:
            raise ValueError("规则文件超过 64 MiB 限制。")
        return service.store.import_rules(file.filename or "rules.jsonl", parse_rules_jsonl(data.decode("utf-8-sig")))

    @app.get("/api/rules")
    def list_rules():
        return {
            "rules": [r["source"] for r in service.store.all("SELECT source FROM rule_source ORDER BY rule_id, version")],
            "imports": service.store.all("SELECT * FROM imports ORDER BY created DESC LIMIT 8"),
        }

    @app.post("/api/builds")
    def start_build(req: BuildRequest):
        return _compact_job(service.request_build(req.rule, candidate=req.candidate))

    @app.get("/api/jobs")
    def list_jobs(kind: str | None = None):
        if kind not in (None, "build", "audit", "evaluate", "compare"):
            raise ValueError("不支持的任务类型。")
        rows = service.store.all(
            "SELECT * FROM jobs WHERE (? IS NULL OR kind = ?) ORDER BY created DESC LIMIT 50",
            kind,
            kind,
        )
        return [{**_compact_job(r), "result": r["result"]} for r in rows]

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        rec = service.store.job(job_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="任务不存在。")
        steps = service.store.steps(job_id)
        compact_steps = [
            {
                "key": s["key"],
                "status": s["status"],
                "error": s["error"],
                "data": s["data"] if rec["kind"] == "build" else None,
            }
            for s in steps
        ]
        return {**_compact_job(rec), "result": rec["result"], "steps": compact_steps}

    @app.post("/api/jobs/{job_id}/retry")
    def retry_job(job_id: str):
        return _compact_job(service.request_retry(job_id))

    @app.get("/api/datasets")
    def list_datasets():
        return service.store.all("SELECT id, name, total, created FROM datasets ORDER BY created")

    @app.post("/api/datasets")
    def upload_dataset(file: UploadFile = File(...)):
        return {"id": _import_dataset_zip(service, file.filename or "dataset.zip", file.file.read(IMPORT_LIMIT_BYTES + 1))}

    @app.get("/api/datasets/{dataset_id}/tasks")
    def list_dataset_tasks(dataset_id: str):
        _, rows = service._dataset(dataset_id)
        return [{k: r[k] for k in ("audit_unit_id", "rule_id", "rule_version")} for r in rows]

    @app.post("/api/audits")
    def start_audit(req: AuditRequest):
        return _compact_job(service.request_audit(req.dataset, req.selection, req.release))

    @app.get("/api/audits/{audit_id}/rows")
    def audit_rows(audit_id: str):
        rec = service.store.job(audit_id)
        if rec is None or rec["kind"] != "audit":
            raise HTTPException(status_code=404, detail="审核批次不存在。")
        return [s["data"]["output"] for s in service.store.steps(audit_id) if s.get("data")]

    def _audit_unit_context(audit_id: str, unit_id: str):
        rec = service.store.job(audit_id)
        if rec is None or rec["kind"] != "audit":
            raise HTTPException(status_code=404, detail="审核批次不存在。")
        dataset, rows = service._dataset(rec["payload"]["dataset"])
        task = next((r for r in rows if r["audit_unit_id"] == unit_id), None)
        step = service.store.one("SELECT data FROM steps WHERE job_id = ? AND key = ?", audit_id, unit_id)
        if task is None or step is None or not step.get("data"):
            raise HTTPException(status_code=404, detail="该审核单元结果尚未生成。")
        return rec, dataset, task, step["data"]

    @app.get("/api/audits/{audit_id}/rows/{unit_id}")
    def audit_detail(audit_id: str, unit_id: str):
        rec, _, task, step_data = _audit_unit_context(audit_id, unit_id)
        release = service._release(rec["payload"]["release"])
        try:
            entry, frozen = ArtifactStore(Path(release["path"])).get(task["rule_id"], task["rule_version"])
        except (ValueError, KeyError, OSError):
            entry, frozen = {}, {}
        return {
            "task": task,
            "output": step_data["output"],
            "trace": step_data["trace"],
            "artifact": entry,
            "rule": frozen.get("rule_text"),
        }

    @app.get("/api/audits/{audit_id}/rows/{unit_id}/materials/{material_id}/{page_index}")
    def material_page(audit_id: str, unit_id: str, material_id: str, page_index: int):
        _, dataset, task, _ = _audit_unit_context(audit_id, unit_id)
        mat = next(
            (m for m in task["materials"] if m["material_id"] == material_id and m["page_index"] == page_index),
            None,
        )
        if mat is None:
            raise HTTPException(status_code=404, detail="本审核单元不存在该页材料。")
        path = resolve_safe_material(Path(dataset["task_path"]).parent, mat["relative_path"])
        if mat["media_type"] != "application/pdf":
            return FileResponse(path, media_type=mat["media_type"])

        import pypdfium2 as pdfium

        with pdfium.PdfDocument(path) as doc:
            page = doc[page_index - 1]
            try:
                bitmap = page.render(scale=2)
                try:
                    buf = io.BytesIO()
                    bitmap.to_pil().save(buf, format="PNG")
                    return Response(buf.getvalue(), media_type="image/png")
                finally:
                    bitmap.close()
            finally:
                page.close()

    @app.get("/api/audits/{audit_id}/export")
    def export_jsonl(audit_id: str):
        rec = service.store.job(audit_id)
        if rec is None or rec["kind"] != "audit" or not rec.get("result"):
            raise HTTPException(status_code=404, detail="审核结果尚未完成导出。")
        return FileResponse(rec["result"]["export"], media_type="application/x-ndjson", filename="predictions.jsonl")

    @app.get("/api/audits/{audit_id}/summary")
    def export_summary(audit_id: str):
        rec = service.store.job(audit_id)
        if rec is None or rec["kind"] != "audit" or not rec.get("result"):
            raise HTTPException(status_code=404, detail="审核统计尚未就绪。")
        outputs = [s["data"]["output"] for s in service.store.steps(audit_id) if s.get("data")]
        units = [
            {k: row[k] for k in ("audit_unit_id", "rule_id", "rule_version", "artifact_version", "label", "applicability")}
            for row in outputs
        ]
        summary = {
            "audit_id": audit_id,
            "counts": rec["result"]["counts"],
            "total": rec["result"]["total"],
            "release_id": rec["result"]["release_id"],
            "units": units,
        }
        return Response(
            json_string(summary, pretty=True),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="audit-summary.json"'},
        )

    @app.get("/api/releases")
    def list_releases():
        rows = service.store.all("SELECT id, created, candidate, parent, sha256 FROM releases ORDER BY created DESC")
        active_id = service.store.get_setting("active_release")
        visited = {r["release_id"] for r in service.store.all("SELECT release_id FROM version_events")}
        return [
            {**r, "active": r["id"] == active_id, "can_rollback": r["id"] in visited}
            for r in rows
        ]

    @app.post("/api/comparisons")
    def start_comparison(req: CompareRequest):
        return _compact_job(service.request_comparison(req.baseline, req.candidate, req.dataset))

    @app.post("/api/releases/activate")
    def activate_release(req: ActivateRequest):
        service.activate(req.candidate, req.comparison)
        return {"active": req.candidate}

    @app.post("/api/releases/rollback")
    def rollback_release(req: RollbackRequest):
        service.rollback(req.release)
        return {"active": req.release}

    @app.get("/api/plugins")
    def get_plugins():
        return service.store.get_setting("plugins", {p: True for p in PRIMARY_PLUGINS})

    @app.put("/api/plugins/{name}")
    def toggle_plugin(name: str, req: PluginToggleRequest):
        if name not in PRIMARY_PLUGINS:
            raise ValueError(f"未注册的工作台插件：{name}")
        states = dict(get_plugins())
        states[name] = req.enabled
        service.store.set_setting("plugins", states)
        return states

    @app.post("/api/evaluations")
    def start_evaluation(req: EvaluateRequest):
        return _compact_job(service.request_evaluate(req.audit))

    return app
