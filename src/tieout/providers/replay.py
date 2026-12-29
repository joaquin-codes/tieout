"""Record real model calls once, replay them forever.

Recordings make the eval suite reproducible and free: CI replays the exact responses a real
model gave, so every code change is scored against the same answers without an API key.

Recordings are keyed by (provider, requested model, document hash, attempt, prompt version),
not by prompt text, so a whitespace change in PDF extraction doesn't silently invalidate
them. Changing the prompt means bumping ``PROMPT_VERSION`` on purpose.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from tieout.providers.base import Provider, ProviderError, ToolResult, ToolSpec


def recording_key(provider: str, model: str, cache_key: str) -> str:
    raw = f"{provider}|{model}|{cache_key}"
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


class RecordingProvider:
    """Wraps a live provider: answers from existing recordings, calls the model only for what's missing.

    That makes an interrupted eval resumable: run it again and it picks up where it stopped.
    """

    def __init__(self, inner: Provider, directory: str | Path) -> None:
        self.inner = inner
        self.name = inner.name
        self.model = inner.model
        self.directory = Path(directory)

    def call_tool(self, *, system: str, user: str, tool: ToolSpec, cache_key: str | None = None) -> ToolResult:
        if cache_key:
            existing = self.directory / f"{recording_key(self.name, self.model, cache_key)}.json"
            if existing.exists():
                return ToolResult.from_dict(json.loads(existing.read_text("utf-8")))
        result = self.inner.call_tool(system=system, user=user, tool=tool, cache_key=cache_key)
        if cache_key:
            key = recording_key(self.name, self.model, cache_key)
            self.directory.mkdir(parents=True, exist_ok=True)
            payload = {
                "key": key,
                "cache_key": cache_key,
                "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                **result.to_dict(),
            }
            (self.directory / f"{key}.json").write_text(json.dumps(payload, indent=1, ensure_ascii=False), "utf-8")
        return result


class ReplayProvider:
    """Answers from recordings only. Never touches the network."""

    def __init__(self, directory: str | Path, provider: str, model: str) -> None:
        self.directory = Path(directory)
        self.name = provider
        self.model = model

    def call_tool(self, *, system: str, user: str, tool: ToolSpec, cache_key: str | None = None) -> ToolResult:
        if not cache_key:
            raise ProviderError("Replay needs a cache key.")
        path = self.directory / f"{recording_key(self.name, self.model, cache_key)}.json"
        if not path.exists():
            raise ProviderError(
                f"No recording for {cache_key} ({self.name}/{self.model}) in {self.directory}. "
                "Run once with --record and an API key to create it."
            )
        return ToolResult.from_dict(json.loads(path.read_text("utf-8")))
