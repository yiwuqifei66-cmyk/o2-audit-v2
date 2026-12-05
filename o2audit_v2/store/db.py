"""[Owner: Role C] SQLite WAL 持久化存储、断点续跑队列、幂等重试与活动版本指针事务管理。"""

from __future__ import annotations

import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..official.artifact_hash import digest_obj
from ..official.contracts import strict_loads
from ..protocol.io import json_string

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS rule_source (
    rule_id TEXT NOT NULL,
    version TEXT NOT NULL,
    source TEXT NOT NULL,
    PRIMARY KEY (rule_id, version)
);
CREATE TABLE IF NOT EXISTS imports (
    id TEXT PRIMARY KEY,
    created TEXT NOT NULL,
    filename TEXT NOT NULL,
    result TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    key TEXT UNIQUE NOT NULL,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    created TEXT NOT NULL,
    updated TEXT NOT NULL,
    payload TEXT NOT NULL,
    error TEXT,
    result TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    recovered INTEGER NOT NULL DEFAULT 0,
    retry_of TEXT REFERENCES jobs(id)
);
CREATE TABLE IF NOT EXISTS steps (
    job_id TEXT NOT NULL REFERENCES jobs(id),
    key TEXT NOT NULL,
    position INTEGER NOT NULL,
    status TEXT NOT NULL,
    data TEXT,
    error TEXT,
    PRIMARY KEY (job_id, key)
);
CREATE TABLE IF NOT EXISTS releases (
    id TEXT PRIMARY KEY,
    created TEXT NOT NULL,
    candidate INTEGER NOT NULL CHECK (candidate IN (0, 1)),
    parent TEXT REFERENCES releases(id),
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS datasets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    task_path TEXT NOT NULL,
    reference_path TEXT,
    total INTEGER NOT NULL,
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS version_events (
    id TEXT PRIMARY KEY,
    created TEXT NOT NULL,
    action TEXT NOT NULL,
    previous TEXT,
    release_id TEXT NOT NULL REFERENCES releases(id),
    report_id TEXT
);
CREATE TABLE IF NOT EXISTS artifact_cache (
    fingerprint TEXT PRIMARY KEY,
    sha256 TEXT NOT NULL,
    path TEXT NOT NULL
);
"""

JSON_COLUMNS = {"payload", "result", "data", "source"}


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def new_id() -> str:
    return uuid.uuid4().hex


def _decode_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        col: strict_loads(row[col]) if col in JSON_COLUMNS and row[col] is not None else row[col]
        for col in row.keys()
    }


class WorkbenchStore:
    """单用户本地工作台 SQLite 持久化层，每次操作独立连接并启用 WAL 与外键约束。"""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA_SQL)

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def one(self, query: str, *params: Any) -> dict[str, Any] | None:
        with self.connect() as conn:
            return _decode_row(conn.execute(query, params).fetchone())

    def all(self, query: str, *params: Any) -> list[dict[str, Any]]:
        with self.connect() as conn:
            return [_decode_row(row) for row in conn.execute(query, params)]

    def execute(self, query: str, *params: Any) -> None:
        with self.connect() as conn:
            conn.execute(query, params)

    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.one("SELECT value FROM settings WHERE key = ?", key)
        return strict_loads(row["value"]) if row is not None else default

    def set_setting(self, key: str, value: Any) -> None:
        self.execute(
            "INSERT INTO settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            key,
            json_string(value),
        )

    def import_rules(self, filename: str, parsed) -> dict[str, Any]:
        """事务入库规则源：完全相同的重复项幂等计数，同版本不同原文记入错误且保留原合法规则。"""
        errors = list(parsed.errors)
        imported = 0
        duplicates = int(parsed.duplicate_count)
        event_id = new_id()

        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            for source in parsed.sources:
                rule_id = source["rule_id"]
                version = source.get("version") or source.get("rule_version")
                row = conn.execute(
                    "SELECT source FROM rule_source WHERE rule_id = ? AND version = ?",
                    (rule_id, version),
                ).fetchone()
                if row is not None:
                    if strict_loads(row["source"]) == source:
                        duplicates += 1
                    else:
                        errors.append(
                            {
                                "rule_id": rule_id,
                                "rule_version": version,
                                "code": "version_conflict",
                                "message": "已存在同版本但原文不同的规则，请使用新版本号。",
                            }
                        )
                else:
                    conn.execute(
                        "INSERT INTO rule_source(rule_id, version, source) VALUES (?, ?, ?)",
                        (rule_id, version, json_string(source)),
                    )
                    imported += 1

            result = {
                "id": event_id,
                "imported": imported,
                "duplicates": duplicates,
                "errors": errors,
            }
            conn.execute(
                "INSERT INTO imports(id, created, filename, result) VALUES (?, ?, ?, ?)",
                (event_id, utc_timestamp(), filename, json_string(result)),
            )
        return result

    def recover_interrupted_jobs(self) -> int:
        """服务重启时将中断遗留的 running 任务重置为 queued 并递增 recovered 计数。"""
        with self.connect() as conn:
            return conn.execute(
                "UPDATE jobs SET status = 'queued', recovered = recovered + 1, updated = ? "
                "WHERE status = 'running'",
                (utc_timestamp(),),
            ).rowcount

    def enqueue(
        self,
        kind: str,
        payload: dict[str, Any],
        step_keys: list[str],
        *,
        retry_of: str | None = None,
        previous_steps: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (),
        nonce: str | None = None,
    ) -> dict[str, Any]:
        """幂等入队：相同 (kind, payload, retry_of, nonce) 复用既有任务 ID；重试任务继承已 done 步骤。"""
        dedupe_key = digest_obj([kind, payload, retry_of, nonce])
        job_id = new_id()
        now = utc_timestamp()

        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute("SELECT * FROM jobs WHERE key = ?", (dedupe_key,)).fetchone()
            if existing is not None:
                return _decode_row(existing)  # type: ignore[return-value]

            conn.execute(
                "INSERT INTO jobs(id, key, kind, status, created, updated, payload, retry_of) "
                "VALUES (?, ?, ?, 'queued', ?, ?, ?, ?)",
                (job_id, dedupe_key, kind, now, now, json_string(payload), retry_of),
            )
            saved_done = {
                step["key"]: step["data"]
                for step in previous_steps
                if step.get("status") == "done"
            }
            step_rows = [
                (
                    job_id,
                    skey,
                    pos,
                    "done" if skey in saved_done else "queued",
                    json_string(saved_done[skey]) if skey in saved_done else None,
                )
                for pos, skey in enumerate(step_keys)
            ]
            conn.executemany(
                "INSERT INTO steps(job_id, key, position, status, data) VALUES (?, ?, ?, ?, ?)",
                step_rows,
            )
        return self.job(job_id)  # type: ignore[return-value]

    def job(self, job_id: str) -> dict[str, Any] | None:
        return self.one("SELECT * FROM jobs WHERE id = ?", job_id)

    def steps(self, job_id: str) -> list[dict[str, Any]]:
        return self.all("SELECT * FROM steps WHERE job_id = ? ORDER BY position", job_id)

    def claim_next(self) -> dict[str, Any] | None:
        """原子认领最早一条 queued 任务，置为 running 并递增 attempts。"""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT id FROM jobs WHERE status = 'queued' ORDER BY created, id LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            job_id = row["id"]
            conn.execute(
                "UPDATE jobs SET status = 'running', attempts = attempts + 1, updated = ? WHERE id = ?",
                (utc_timestamp(), job_id),
            )
        return self.job(job_id)

    def record_step(
        self,
        job_id: str,
        step_key: str,
        *,
        data: Any = None,
        error: str | None = None,
    ) -> None:
        self.execute(
            "UPDATE steps SET status = ?, data = ?, error = ? WHERE job_id = ? AND key = ?",
            "error" if error else "done",
            json_string(data) if data is not None else None,
            error,
            job_id,
            step_key,
        )

    def finish_job(
        self,
        job_id: str,
        *,
        result: Any = None,
        error: str | None = None,
    ) -> None:
        self.execute(
            "UPDATE jobs SET status = ?, result = ?, error = ?, updated = ? WHERE id = ?",
            "failed" if error else "done",
            json_string(result) if result is not None else None,
            error,
            utc_timestamp(),
            job_id,
        )

    def add_release(
        self,
        release_id: str,
        path: Path,
        sha256: str,
        *,
        candidate: bool,
        parent: str | None,
    ) -> dict[str, Any]:
        self.execute(
            "INSERT OR IGNORE INTO releases(id, created, candidate, parent, path, sha256) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            release_id,
            utc_timestamp(),
            int(bool(candidate)),
            parent,
            str(Path(path).resolve()),
            sha256,
        )
        return self.one("SELECT * FROM releases WHERE id = ?", release_id)  # type: ignore[return-value]

    def change_active(
        self,
        release_id: str,
        action: str,
        *,
        report_id: str | None = None,
        only_if_empty: bool = False,
        expected_previous: str | None = None,
    ) -> None:
        """原子切换 active_release 指针并写入 version_events 历史日志，支撑安全激活与一键回滚。"""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT value FROM settings WHERE key = 'active_release'").fetchone()
            previous = strict_loads(row["value"]) if row is not None else None
            if only_if_empty and previous is not None:
                return
            if expected_previous is not None and expected_previous != previous:
                raise ValueError("活动产物指针已变化，请刷新并重新运行版本比较。")
            conn.execute(
                "INSERT INTO settings(key, value) VALUES ('active_release', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (json_string(release_id),),
            )
            conn.execute(
                "INSERT INTO version_events(id, created, action, previous, release_id, report_id) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (new_id(), utc_timestamp(), action, previous, release_id, report_id),
            )

    def has_been_active(self, release_id: str) -> bool:
        return self.one("SELECT id FROM version_events WHERE release_id = ? LIMIT 1", release_id) is not None
