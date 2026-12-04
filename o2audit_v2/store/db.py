"""[Owner: Role C] SQLite 数据库表管理（规则源、异步任务步骤、发布版本、插件状态与重试幂等）。"""

from __future__ import annotations

from pathlib import Path


class WorkbenchStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
