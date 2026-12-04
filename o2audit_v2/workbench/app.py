"""[Owner: Role C] FastAPI 路由与五大功能视图服务端骨架（审核证据/规则管理/构建状态/版本比较/插件配置）。"""

from __future__ import annotations

from pathlib import Path
from fastapi import FastAPI


def create_app(runtime_dir: Path) -> FastAPI:
    raise NotImplementedError("TODO(Role C): 实现工作台 HTTP API 与静态前端挂载")
