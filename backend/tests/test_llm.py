import json

import pytest

from app.engine.ai.llm import LLMClient, LLMConfig, LLMError


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


def test_openai_compatible_request_shape(monkeypatch):
    captured = {}

    def fake_post(url, json=None, headers=None, timeout=None, params=None):
        captured.update({"url": url, "json": json, "headers": headers})
        return FakeResponse({"choices": [{"message": {"content": "hello"}}]})

    monkeypatch.setattr("app.engine.ai.llm.httpx.post", fake_post)

    client = LLMClient(LLMConfig(provider="deepseek", api_key="sk-test-1234567890"))
    reply = client.complete("system", "user")

    assert reply == "hello"
    assert captured["url"] == "https://api.deepseek.com/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer sk-test-1234567890"
    assert captured["json"]["model"] == "deepseek-chat"


def test_anthropic_request_shape_and_parsing(monkeypatch):
    captured = {}

    def fake_post(url, json=None, headers=None, timeout=None, params=None):
        captured.update({"url": url, "json": json, "headers": headers})
        return FakeResponse({"content": [{"type": "text", "text": "claude reply"}]})

    monkeypatch.setattr("app.engine.ai.llm.httpx.post", fake_post)

    client = LLMClient(LLMConfig(provider="anthropic", api_key="sk-ant-test-1234567890"))
    reply = client.complete("system prompt", "user prompt")

    assert reply == "claude reply"
    assert captured["url"] == "https://api.anthropic.com/v1/messages"
    assert captured["headers"]["x-api-key"] == "sk-ant-test-1234567890"
    assert captured["json"]["system"] == "system prompt"
    assert captured["json"]["max_tokens"] > 0


def test_unknown_provider_is_rejected():
    with pytest.raises(LLMError):
        LLMClient(LLMConfig(provider="not-a-provider", api_key="key-1234567890"))
