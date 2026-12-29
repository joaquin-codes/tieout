import json

import httpx
import pytest

from tieout.extract import TOOL
from tieout.providers import (
    AnthropicProvider,
    GeminiProvider,
    ProviderError,
    RecordingProvider,
    ReplayProvider,
)
from tieout.providers.base import ToolResult, Usage, post_with_retries


def mock_client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_gemini_forces_the_tool_and_parses_the_call():
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("x-goog-api-key")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "candidates": [{"content": {"parts": [{"functionCall": {"name": "record_financials", "args": {"a": 1}}}]}}],
            "usageMetadata": {"promptTokenCount": 900, "candidatesTokenCount": 100, "thoughtsTokenCount": 50},
            "modelVersion": "gemini-3-flash",
        })

    provider = GeminiProvider("k-123", "gemini-flash-latest", client=mock_client(handler))
    result = provider.call_tool(system="sys", user="usr", tool=TOOL)
    assert seen["url"].endswith("/models/gemini-flash-latest:generateContent")
    assert seen["key"] == "k-123"
    body = seen["body"]
    assert body["toolConfig"]["functionCallingConfig"] == {"mode": "ANY", "allowedFunctionNames": ["record_financials"]}
    decl = body["tools"][0]["functionDeclarations"][0]
    assert decl["parameters"]["properties"]["figures"]["properties"]["revenue"]["properties"]["page"]["nullable"]
    assert "generationConfig" not in body  # newer models keep their default temperature
    assert result.args == {"a": 1}
    assert result.usage == Usage(900, 150)
    assert result.model == "gemini-3-flash"


def test_gemini_2_runs_at_temperature_zero():
    provider = GeminiProvider("k", "gemini-2.5-flash", client=mock_client(lambda r: httpx.Response(200)))
    assert provider.build_request("s", "u", TOOL)["generationConfig"] == {"temperature": 0}


def test_gemini_without_function_call_is_an_error():
    def handler(request):
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "hi"}]}, "finishReason": "STOP"}]})

    provider = GeminiProvider("k", client=mock_client(handler))
    with pytest.raises(ProviderError, match="without calling the tool"):
        provider.call_tool(system="s", user="u", tool=TOOL)


def test_anthropic_forces_the_tool_and_parses_the_call():
    seen = {}

    def handler(request):
        seen["headers"] = request.headers
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "model": "claude-sonnet-5-5",
            "content": [{"type": "text", "text": "ok"}, {"type": "tool_use", "name": "record_financials", "input": {"b": 2}}],
            "usage": {"input_tokens": 1200, "output_tokens": 300},
        })

    provider = AnthropicProvider("sk-test", client=mock_client(handler))
    result = provider.call_tool(system="sys", user="usr", tool=TOOL)
    assert seen["headers"]["x-api-key"] == "sk-test"
    assert seen["headers"]["anthropic-version"] == "2023-06-01"
    assert seen["body"]["tool_choice"] == {"type": "tool", "name": "record_financials"}
    schema = seen["body"]["tools"][0]["input_schema"]
    assert schema["properties"]["prior_year"]["type"] == ["string", "null"]
    assert result.args == {"b": 2} and result.usage == Usage(1200, 300)


def test_missing_key_is_a_clear_error():
    with pytest.raises(ProviderError, match="GEMINI_API_KEY"):
        GeminiProvider("")
    with pytest.raises(ProviderError, match="ANTHROPIC_API_KEY"):
        AnthropicProvider("")


def test_retries_rate_limits_then_succeeds():
    calls = {"n": 0}
    sleeps = []

    def handler(request):
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(429, json={"error": {"details": [{"retryDelay": "3s"}]}})
        return httpx.Response(200, json={"ok": True})

    response = post_with_retries(mock_client(handler), "https://x/y", json={}, headers={}, sleep=sleeps.append)
    assert response.json() == {"ok": True}
    assert sleeps == [4.0, 4.0]


def test_client_errors_are_not_retried():
    sleeps = []
    with pytest.raises(ProviderError, match="HTTP 400"):
        post_with_retries(mock_client(lambda r: httpx.Response(400, text="bad schema")), "https://x/y",
                          json={}, headers={}, sleep=sleeps.append)
    assert sleeps == []


def test_record_then_replay(tmp_path):
    class Live:
        name, model = "gemini", "gemini-flash-latest"

        def call_tool(self, **kw):
            return ToolResult(args={"x": 1}, provider="gemini", model="gemini-3-flash", usage=Usage(5, 6), latency_s=1.2)

    RecordingProvider(Live(), tmp_path).call_tool(system="s", user="u", tool=TOOL, cache_key="doc|v1|attempt1")
    replayed = ReplayProvider(tmp_path, "gemini", "gemini-flash-latest").call_tool(
        system="different", user="prompt", tool=TOOL, cache_key="doc|v1|attempt1")
    assert replayed.args == {"x": 1} and replayed.model == "gemini-3-flash" and replayed.latency_s == 1.2
    with pytest.raises(ProviderError, match="No recording"):
        ReplayProvider(tmp_path, "gemini", "gemini-flash-latest").call_tool(
            system="s", user="u", tool=TOOL, cache_key="doc|v1|attempt2")


def test_gemini_falls_back_when_the_latest_alias_is_missing():
    asked = []

    def handler(request):
        asked.append(request.url.path.rsplit("/", 1)[-1])
        if "flash-latest" in request.url.path:
            return httpx.Response(404, json={"error": {"message": "model not found"}})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"functionCall": {"args": {"ok": 1}}}]}}]})

    provider = GeminiProvider("k", client=mock_client(handler))
    result = provider.call_tool(system="s", user="u", tool=TOOL)
    assert asked == ["gemini-flash-latest:generateContent", "gemini-2.5-flash:generateContent"]
    assert result.model == "gemini-2.5-flash" and provider.model == "gemini-flash-latest"


def test_recording_reuses_existing_answers(tmp_path):
    calls = []

    class Live:
        name, model = "gemini", "gemini-flash-latest"

        def call_tool(self, **kw):
            calls.append(kw["cache_key"])
            return ToolResult(args={"n": len(calls)}, provider="gemini", model="m")

    rec = RecordingProvider(Live(), tmp_path)
    first = rec.call_tool(system="s", user="u", tool=TOOL, cache_key="doc|v1|attempt1")
    again = rec.call_tool(system="s", user="u", tool=TOOL, cache_key="doc|v1|attempt1")
    assert calls == ["doc|v1|attempt1"] and first.args == again.args == {"n": 1}
