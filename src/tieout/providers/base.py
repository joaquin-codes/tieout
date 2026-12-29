"""The provider contract: send a prompt, force one tool call, get the arguments back."""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

import httpx


class ProviderError(RuntimeError):
    """The model or the API did something we can't use."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(self.input_tokens + other.input_tokens, self.output_tokens + other.output_tokens)


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters_openapi: dict[str, Any]
    parameters_jsonschema: dict[str, Any]


@dataclass
class ToolResult:
    args: dict[str, Any]
    provider: str
    model: str
    usage: Usage = field(default_factory=Usage)
    latency_s: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ToolResult:
        return cls(
            args=data["args"],
            provider=data["provider"],
            model=data["model"],
            usage=Usage(**data.get("usage", {})),
            latency_s=float(data.get("latency_s", 0.0)),
        )


class Provider(Protocol):
    name: str
    model: str

    def call_tool(self, *, system: str, user: str, tool: ToolSpec, cache_key: str | None = None) -> ToolResult: ...


RETRYABLE = {408, 429, 500, 502, 503, 504, 529}


def elapsed(response: httpx.Response) -> float:
    """Time the successful request took, excluding any earlier rate-limit waits."""
    try:
        return response.elapsed.total_seconds()
    except RuntimeError:  # responses built in tests have no timing
        return 0.0


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    header = response.headers.get("retry-after")
    if header:
        try:
            return min(float(header), 60.0)
        except ValueError:
            pass
    match = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', response.text)
    if match:
        return min(float(match.group(1)) + 1.0, 60.0)
    return min(2.0 ** (attempt + 1), 30.0)


def post_with_retries(
    client: httpx.Client,
    url: str,
    *,
    json: dict[str, Any],
    headers: dict[str, str],
    max_retries: int = 6,
    sleep=time.sleep,
) -> httpx.Response:
    """POST with backoff on rate limits and transient server errors."""
    last: httpx.Response | None = None
    for attempt in range(max_retries + 1):
        try:
            response = client.post(url, json=json, headers=headers)
        except httpx.TransportError as exc:
            if attempt == max_retries:
                raise ProviderError(f"Network error talking to {url}: {exc}") from exc
            sleep(min(2.0 ** (attempt + 1), 30.0))
            continue
        if response.status_code < 400:
            return response
        last = response
        if response.status_code not in RETRYABLE or attempt == max_retries:
            break
        sleep(_retry_delay(response, attempt))
    assert last is not None
    raise ProviderError(f"HTTP {last.status_code} from {url.split('?')[0]}: {last.text[:600]}", last.status_code)
