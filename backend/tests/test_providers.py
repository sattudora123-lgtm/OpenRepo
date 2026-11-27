import asyncio

import pytest

from app.engine.ai.providers import (
    PROVIDER_SPECS,
    detect_by_prefix,
    detect_provider,
    get_spec,
    public_catalog,
)

REQUIRED_PROVIDERS = {
    "openai",
    "nvidia",
    "anthropic",
    "deepseek",
    "openrouter",
    "grok",
    "groq",
}


def test_required_providers_are_configured():
    assert REQUIRED_PROVIDERS.issubset(PROVIDER_SPECS.keys())
    catalog = {item["id"]: item for item in public_catalog()}
    for provider_id in REQUIRED_PROVIDERS:
        assert catalog[provider_id]["default_model"]
        assert catalog[provider_id]["base_url"].startswith("https://")


def test_unique_key_prefixes_are_detected():
    cases = {
        "sk-ant-api03-abcdefghijklmnop": "anthropic",
        "sk-or-v1-abcdefghijklmnop": "openrouter",
        "gsk_abcdefghijklmnop": "groq",
        "xai-abcdefghijklmnop": "grok",
        "nvapi-abcdefghijklmnop": "nvidia",
        "AIzaSyABCDEFGHIJKLMNOP": "gemini",
        "sk-proj-abcdefghijklmnop": "openai",
    }
    for key, expected in cases.items():
        spec = detect_by_prefix(key)
        assert spec is not None
        assert spec.id == expected


def test_unknown_prefix_is_not_guessed():
    assert detect_by_prefix("a" * 32) is None


def test_mistral_metadata_and_optional_package():
    spec = get_spec("mistral")
    assert spec is not None
    assert spec.base_url == "https://api.mistral.ai/v1"
    assert spec.optional_package == "mistralai"


def test_base_url_must_be_http():
    with pytest.raises(ValueError):
        asyncio.run(detect_provider("sk-test-1234567890", "file:///etc/passwd"))


def test_detect_returns_custom_for_unknown_base_url():
    result = asyncio.run(detect_provider("sk-test-1234567890", "https://example.test/v1"))
    assert result["detected"] is True
    assert result["provider"] == "custom"
    assert result["base_url"] == "https://example.test/v1"
    assert result["confidence"] == "manual"
