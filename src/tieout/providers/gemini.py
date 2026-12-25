"""Google Gemini over plain REST, with forced function calling."""

from __future__ import annotations

import time
from typing import Any

import httpx

from tieout.providers.base import ProviderError, ToolResult, ToolSpec, Usage, post_with_retries

DEFAULT_MODEL = "gemini-flash-latest"
BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


class GeminiProvider:
    name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        *,
        client: httpx.Client | None = None,
        base_url: str = BASE_URL,
        timeout: float = 240.0,
        max_retries: int = 4,
    ) -> None:
        if not api_key:
            raise ProviderError("GEMINI_API_KEY is missing. Put it in your .env file.")
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(timeout=timeout)
        self.max_retries = max_retries

    @property
    def _headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self.api_key, "content-type": "application/json"}

    def build_request(self, system: str, user: str, tool: ToolSpec) -> dict[str, Any]:
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "tools": [
                {
                    "functionDeclarations": [
                        {"name": tool.name, "description": tool.description, "parameters": tool.parameters_openapi}
                    ]
                }
            ],
            "toolConfig": {"functionCallingConfig": {"mode": "ANY", "allowedFunctionNames": [tool.name]}},
        }
        # Gemini 2.x is happiest at temperature 0; newer models are tuned for their default.
        if self.model.startswith(("gemini-1", "gemini-2")):
            body["generationConfig"] = {"temperature": 0}
        return body

    def call_tool(self, *, system: str, user: str, tool: ToolSpec, cache_key: str | None = None) -> ToolResult:
        url = f"{self.base_url}/models/{self.model}:generateContent"
        started = time.perf_counter()
        response = post_with_retries(
            self.client, url, json=self.build_request(system, user, tool), headers=self._headers,
            max_retries=self.max_retries,
        )
        latency = time.perf_counter() - started
        return self.parse_response(response.json(), latency)

    def parse_response(self, data: dict[str, Any], latency: float = 0.0) -> ToolResult:
        candidates = data.get("candidates") or []
        if not candidates:
            raise ProviderError(f"Gemini returned no answer (prompt feedback: {data.get('promptFeedback')}).")
        candidate = candidates[0]
        for part in (candidate.get("content") or {}).get("parts") or []:
            call = part.get("functionCall")
            if call:
                meta = data.get("usageMetadata") or {}
                usage = Usage(
                    input_tokens=int(meta.get("promptTokenCount") or 0),
                    output_tokens=int(meta.get("candidatesTokenCount") or 0) + int(meta.get("thoughtsTokenCount") or 0),
                )
                return ToolResult(
                    args=dict(call.get("args") or {}),
                    provider=self.name,
                    model=str(data.get("modelVersion") or self.model),
                    usage=usage,
                    latency_s=latency,
                )
        raise ProviderError(f"Gemini answered without calling the tool (finishReason={candidate.get('finishReason')}).")

    def list_models(self) -> list[str]:
        response = self.client.get(f"{self.base_url}/models", params={"pageSize": 1000}, headers=self._headers)
        if response.status_code >= 400:
            raise ProviderError(f"HTTP {response.status_code} listing Gemini models: {response.text[:400]}")
        models = response.json().get("models") or []
        return sorted(
            m["name"].removeprefix("models/")
            for m in models
            if "generateContent" in (m.get("supportedGenerationMethods") or [])
        )
