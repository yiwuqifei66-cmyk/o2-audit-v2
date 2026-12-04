"""[Owner: Role A / C] OpenAI 兼容 LLM 语义协处理器（含无 Key 离线优雅降级、超时控制与脱敏留痕）。

职责边界：
1. 仅用于复杂自然语言语义解析（教师反馈审查、非常规排版字段行号绑定、复杂标注指令解析）；
2. 绝不直接生成归一化 bbox 坐标，绝不绕过确定性算子计算数值/日期；
3. 未配置 OPENAI_API_KEY / model 时自动回退为离线模式，严禁泄露密钥到 trace 或产物。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class LLMResponse:
    enabled: bool
    model: str | None
    data: dict[str, Any] | None
    latency_ms: float = 0.0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class LLMGateway:
    """OpenAI 兼容 HTTP 网关骨架。"""

    def __init__(self, model: str | None = None, base_url: str | None = None, timeout_sec: float = 30.0) -> None:
        self.model = model
        self.base_url = base_url
        self.timeout_sec = timeout_sec

    def is_available(self) -> bool:
        """检查当前环境是否已配置可用的 LLM 端点与凭证。"""
        raise NotImplementedError("TODO(Role A/C): 检查环境变量与配置开关")

    def complete_json(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        """请求结构化 JSON 输出；未启用时优雅返回 enabled=False。"""
        raise NotImplementedError("TODO(Role A/C): 实现 OpenAI 兼容调用与离线降级")
