"""Бекенди моделей: усі викликаються через один OpenAI-сумісний клієнт, різниця лише в конфігу."""

import os
from pathlib import Path
from typing import Protocol

import yaml
from openai import AsyncOpenAI
from pydantic import BaseModel

_NO_KEY = "not-needed"  # локальні сервери (Ollama, mlx_lm.server) ключ не перевіряють


class BackendConfig(BaseModel):
    name: str
    base_url: str
    model: str
    api_key_env: str | None = None
    json_schema: bool = False
    temperature: float = 0.3
    max_tokens: int = 2048
    timeout_s: float = 300
    # "none" вимикає «думання» в моделях, що міркують за замовчуванням (Qwen3.5 в Ollama)
    reasoning_effort: str | None = None


class ChatBackend(Protocol):
    async def complete(self, messages: list[dict], schema: dict | None) -> str: ...


def load_backends(path: Path) -> dict[str, BackendConfig]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    backends = [BackendConfig.model_validate(item) for item in data.get("backends", [])]
    if not backends:
        raise ValueError(f"{path}: список backends порожній")
    return {b.name: b for b in backends}


def default_backend_name(backends: dict[str, BackendConfig]) -> str:
    return next(iter(backends))


class OpenAICompatBackend:
    def __init__(self, cfg: BackendConfig, http_client=None) -> None:
        self.cfg = cfg
        api_key = os.environ.get(cfg.api_key_env, "") if cfg.api_key_env else ""
        self.client = AsyncOpenAI(
            base_url=cfg.base_url,
            api_key=api_key or _NO_KEY,
            timeout=cfg.timeout_s,
            http_client=http_client,
        )

    async def complete(self, messages: list[dict], schema: dict | None) -> str:
        kwargs = {}
        if self.cfg.json_schema and schema is not None:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "product_content", "schema": schema},
            }
        if self.cfg.reasoning_effort is not None:
            kwargs["reasoning_effort"] = self.cfg.reasoning_effort
        response = await self.client.chat.completions.create(
            model=self.cfg.model,
            messages=messages,
            temperature=self.cfg.temperature,
            max_tokens=self.cfg.max_tokens,
            **kwargs,
        )
        return response.choices[0].message.content or ""
