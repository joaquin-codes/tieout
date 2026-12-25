"""Anthropic's Messages API over plain REST, with a forced tool call."""

from __future__ import annotations

import time
from typing import Any

import httpx

from tieout.providers.base import ProviderError, ToolResult, ToolSpec, Usage, post_with_retries

DEFAULT_MODEL = "claude-sonnet-5-5"
BASE_URL = "https://api.anthropic.com/v1"
API_VERSION = "2023-06-01"


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        *,
        client: httpx.Client | None = None,
        base_url: str = BASE_URL,
        timeout: float = 240.0,
        max_retries: int = 4,
        max_tokens: int = 4096,
    ) -> None:
        if not api_key:
            raise ProviderError("ANTHROPIC_API_KEY is missing. Put it in your .env file.")
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(timeout=timeout)
        self.max_retries = max_retries
        self.max_tokens = max_tokens

    def build_request(self, system: str, user: str, tool: ToolSpec) -> dict[str, Any]:
        return {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "temperature": 0,
            "system": system,
            "tools": [{"name": tool.name, "description": tool.description, "input_schema": tool.parameters_jsonschema}],
            "tool_choice": {"type": "tool", "name": tool.name},
            "messages": [{"role": "user", "content": user}],
        }

    def call_tool(self, *, system: str, user: str, tool: ToolSpec, cache_key: str | None = None) -> ToolResult:
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": API_VERSION,
            "content-type": "application/json",
        }
        started = time.perf_counter()
        response = post_with_retries(
            self.client, f"{self.base_url}/messages", json=self.build_request(system, user, tool),
            headers=headers, max_retries=self.max_retries,
        )
        latency = time.perf_counter() - started
        return self.parse_response(response.json(), latency)

    def parse_response(self, data: dict[str, Any], latency: float = 0.0) -> ToolResult:
        for block in data.get("content") or []:
            if block.get("type") == "tool_use":
                usage = data.get("usage") or {}
                return ToolResult(
                    args=dict(block.get("input") or {}),
                    provider=self.name,
                    model=str(data.get("model") or self.model),
                    usage=Usage(int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)),
                    latency_s=latency,
                )
        raise ProviderError(f"Claude answered without calling the tool (stop_reason={data.get('stop_reason')}).")
