"""[Owner: Role A / C] OpenAI 兼容 LLM 语义协处理器（含无 Key 离线优雅降级、超时控制与脱敏留痕）。

职责边界：
1. 仅用于复杂自然语言语义解析（教师反馈审查、非常规排版字段行号绑定、复杂标注指令解析）；
2. 绝不直接生成归一化 bbox 坐标，绝不绕过确定性算子计算数值/日期；
3. 未配置 OPENAI_API_KEY / model 时自动回退为离线模式，严禁泄露密钥到 trace 或产物。
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx


class LLMGatewayError(RuntimeError):
    """已启用远程 LLM 但请求失败、超时或响应非法时抛出的显式异常。"""


@dataclass(frozen=True)
class LLMResponse:
    enabled: bool
    model: str | None
    data: dict[str, Any] | None
    latency_ms: float = 0.0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    reason: str | None = None


def _extract_json_object(content: str) -> dict[str, Any]:
    text = (content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise LLMGatewayError("LLM 响应中未找到合法 JSON 对象")
    try:
        parsed = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise LLMGatewayError(f"LLM 响应 JSON 解析失败：{exc}") from exc
    if not isinstance(parsed, dict):
        raise LLMGatewayError("LLM 响应根节点必须为 JSON 对象")
    return parsed


class LLMGateway:
    """OpenAI 兼容 HTTP 网关（支持从 config.json 与环境变量读取配置）。"""

    def __init__(
        self,
        model: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout_sec: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.model = (model or os.environ.get("O2_LLM_MODEL") or "").strip() or None
        raw_base = (base_url or os.environ.get("O2_LLM_BASE_URL") or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").strip()
        self.base_url = raw_base.rstrip("/")
        self._api_key = (api_key if api_key is not None else
                         os.environ.get("O2_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY", "")).strip()
        self.timeout_sec = float(timeout_sec)
        self._client = client

    @classmethod
    def from_config(cls, config: dict[str, Any] | None = None) -> "LLMGateway":
        cfg = config or {}
        llm_cfg = cfg.get("llm") if isinstance(cfg.get("llm"), dict) else {}
        model = llm_cfg.get("model") or cfg.get("model")
        base_url = llm_cfg.get("base_url")
        timeout = llm_cfg.get("timeout_sec", 30.0)
        return cls(model=model, base_url=base_url, timeout_sec=timeout)

    def is_available(self) -> bool:
        """检查当前环境是否已配置可用的 LLM 端点与凭证（严禁在未配置时静默报错）。"""
        return bool(self.model and self._api_key)

    def complete_json(self, system_prompt: str, user_prompt: str, *, temperature: float = 0.0) -> LLMResponse:
        """请求结构化 JSON 输出；未启用时优雅返回 enabled=False。"""
        if not self.is_available():
            return LLMResponse(enabled=False, model=self.model, data=None, reason="llm_offline_unconfigured")

        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

        started = time.perf_counter_ns()
        try:
            if self._client is not None:
                response = self._client.post(url, headers=headers, json=payload, timeout=self.timeout_sec)
            else:
                with httpx.Client(timeout=self.timeout_sec) as client:
                    response = client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise LLMGatewayError(f"LLM 请求超时（>{self.timeout_sec:g}s）") from exc
        except httpx.HTTPError as exc:
            raise LLMGatewayError(f"LLM 网络请求异常：{type(exc).__name__}") from exc

        elapsed_ms = (time.perf_counter_ns() - started) / 1_000_000
        if response.status_code >= 400:
            raise LLMGatewayError(f"LLM 接口返回状态码 {response.status_code}")

        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMGatewayError(f"LLM 响应结构异常：{exc}") from exc

        usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
        data = _extract_json_object(content)
        return LLMResponse(
            enabled=True,
            model=self.model,
            data=data,
            latency_ms=elapsed_ms,
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
        )
