"""Provider registry, BYOK metadata, and API-key based provider detection.

Everything here is metadata only: keys are never written to disk or logged.
Detection is intentionally conservative. Unique key prefixes are resolved
instantly; ambiguous keys (for example Mistral's 32-character keys or a plain
``sk-`` OpenAI/DeepSeek key) are probed against each provider's read-only
models endpoint.
"""

from __future__ import annotations

import asyncio
import importlib.util
from dataclasses import dataclass
from typing import Any

import httpx


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    label: str
    base_url: str
    default_model: str
    models: tuple[str, ...]
    kind: str = "openai"  # openai | anthropic | gemini
    key_prefixes: tuple[str, ...] = ()
    docs_url: str = ""
    optional_package: str | None = None
    detection_path: str | None = "/models"
    note: str = ""


OPENAI = ProviderSpec(
    id="openai",
    label="OpenAI",
    base_url="https://api.openai.com/v1",
    default_model="gpt-4o-mini",
    models=("gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "o4-mini"),
    key_prefixes=("sk-proj-", "sk-svcacct-", "sk-admin-"),
    docs_url="https://platform.openai.com/api-keys",
    note="Official OpenAI API.",
)

NVIDIA = ProviderSpec(
    id="nvidia",
    label="NVIDIA NIM",
    base_url="https://integrate.api.nvidia.com/v1",
    default_model="meta/llama-3.3-70b-instruct",
    models=(
        "meta/llama-3.3-70b-instruct",
        "deepseek-ai/deepseek-r1",
        "qwen/qwen2.5-coder-32b-instruct",
    ),
    key_prefixes=("nvapi-",),
    docs_url="https://build.nvidia.com/",
    note="NVIDIA-hosted NIM models through the OpenAI-compatible API.",
)

ANTHROPIC = ProviderSpec(
    id="anthropic",
    label="Claude (Anthropic)",
    base_url="https://api.anthropic.com/v1",
    default_model="claude-sonnet-4-5",
    models=("claude-sonnet-4-5", "claude-opus-4-1", "claude-3-5-sonnet-latest"),
    kind="anthropic",
    key_prefixes=("sk-ant-",),
    docs_url="https://console.anthropic.com/settings/keys",
    detection_path=None,
    note="Anthropic Messages API.",
)

DEEPSEEK = ProviderSpec(
    id="deepseek",
    label="DeepSeek",
    base_url="https://api.deepseek.com/v1",
    default_model="deepseek-chat",
    models=("deepseek-chat", "deepseek-reasoner"),
    docs_url="https://platform.deepseek.com/api_keys",
    note="DeepSeek's OpenAI-compatible endpoint.",
)

OPENROUTER = ProviderSpec(
    id="openrouter",
    label="OpenRouter",
    base_url="https://openrouter.ai/api/v1",
    default_model="openai/gpt-4o-mini",
    models=(
        "openai/gpt-4o-mini",
        "anthropic/claude-sonnet-4.5",
        "google/gemini-2.5-flash",
        "deepseek/deepseek-chat",
    ),
    key_prefixes=("sk-or-",),
    docs_url="https://openrouter.ai/keys",
    detection_path="/key",
    note="One key for many hosted models.",
)

GROK = ProviderSpec(
    id="grok",
    label="xAI Grok",
    base_url="https://api.x.ai/v1",
    default_model="grok-3-mini",
    models=("grok-3-mini", "grok-3", "grok-4"),
    key_prefixes=("xai-",),
    docs_url="https://console.x.ai/",
    note="xAI's OpenAI-compatible endpoint.",
)

GROQ = ProviderSpec(
    id="groq",
    label="Groq",
    base_url="https://api.groq.com/openai/v1",
    default_model="llama-3.3-70b-versatile",
    models=(
        "llama-3.3-70b-versatile",
        "llama-3.1-8b-instant",
        "qwen/qwen3-32b",
    ),
    key_prefixes=("gsk_",),
    docs_url="https://console.groq.com/keys",
    note="Very low latency inference.",
)

GEMINI = ProviderSpec(
    id="gemini",
    label="Google Gemini",
    base_url="https://generativelanguage.googleapis.com/v1beta",
    default_model="gemini-2.0-flash",
    models=("gemini-2.0-flash", "gemini-2.5-flash", "gemini-2.5-pro"),
    kind="gemini",
    key_prefixes=("AIza",),
    docs_url="https://aistudio.google.com/app/apikey",
    detection_path=None,
    note="Google Generative Language API.",
)

MISTRAL = ProviderSpec(
    id="mistral",
    label="Mistral AI",
    base_url="https://api.mistral.ai/v1",
    default_model="mistral-large-latest",
    models=("mistral-large-latest", "mistral-medium-latest", "codestral-latest"),
    docs_url="https://console.mistral.ai/api-keys/",
    optional_package="mistralai",
    note="Detected automatically. Uses the built-in compatibility layer even without the optional SDK.",
)

TOGETHER = ProviderSpec(
    id="together",
    label="Together AI",
    base_url="https://api.together.xyz/v1",
    default_model="meta-llama/Llama-3.3-70B-Instruct-Turbo",
    models=("meta-llama/Llama-3.3-70B-Instruct-Turbo", "Qwen/Qwen2.5-Coder-32B-Instruct"),
    docs_url="https://api.together.ai/settings/api-keys",
    note="Auto-detected OpenAI-compatible provider.",
)

FIREWORKS = ProviderSpec(
    id="fireworks",
    label="Fireworks AI",
    base_url="https://api.fireworks.ai/inference/v1",
    default_model="accounts/fireworks/models/llama-v3p3-70b-instruct",
    models=("accounts/fireworks/models/llama-v3p3-70b-instruct",),
    docs_url="https://fireworks.ai/account/api-keys",
    note="Auto-detected OpenAI-compatible provider.",
)

DEEPINFRA = ProviderSpec(
    id="deepinfra",
    label="DeepInfra",
    base_url="https://api.deepinfra.com/v1/openai",
    default_model="meta-llama/Llama-3.3-70B-Instruct",
    models=("meta-llama/Llama-3.3-70B-Instruct",),
    docs_url="https://deepinfra.com/dash/api_keys",
    note="Auto-detected OpenAI-compatible provider.",
)

CUSTOM = ProviderSpec(
    id="custom",
    label="Custom OpenAI-compatible",
    base_url="https://api.openai.com/v1",
    default_model="gpt-4o-mini",
    models=("gpt-4o-mini",),
    docs_url="",
    detection_path=None,
    note="Point this at any OpenAI-compatible endpoint.",
)

PROVIDER_SPECS: dict[str, ProviderSpec] = {
    spec.id: spec
    for spec in (
        OPENAI,
        NVIDIA,
        ANTHROPIC,
        DEEPSEEK,
        OPENROUTER,
        GROK,
        GROQ,
        GEMINI,
        MISTRAL,
        TOGETHER,
        FIREWORKS,
        DEEPINFRA,
        CUSTOM,
    )
}

# Providers shown first in the UI. The rest remain available when auto-detected.
PRIMARY_PROVIDER_IDS = (
    "openai",
    "nvidia",
    "anthropic",
    "deepseek",
    "openrouter",
    "grok",
    "groq",
)

PROBE_ORDER = (
    "openai",
    "deepseek",
    "mistral",
    "groq",
    "grok",
    "nvidia",
    "openrouter",
    "together",
    "fireworks",
    "deepinfra",
)

PROBE_TIMEOUT_SECONDS = 6.0


def get_spec(provider: str | None) -> ProviderSpec | None:
    return PROVIDER_SPECS.get((provider or "").strip().lower())


def optional_package_installed(spec: ProviderSpec) -> bool:
    if not spec.optional_package:
        return True
    module_name = spec.optional_package.replace("-", "_")
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, ValueError):
        return False


def detect_by_prefix(api_key: str) -> ProviderSpec | None:
    """Resolve a provider from a unique key prefix, if one exists."""
    key = (api_key or "").strip()
    if not key:
        return None

    matches = [
        spec
        for spec in PROVIDER_SPECS.values()
        if spec.key_prefixes and any(key.startswith(prefix) for prefix in spec.key_prefixes)
    ]
    if not matches:
        return None

    # Longest prefix wins, so sk-proj- beats a hypothetical sk-.
    matches.sort(key=lambda spec: max(len(prefix) for prefix in spec.key_prefixes), reverse=True)
    return matches[0]


def detection_payload(
    spec: ProviderSpec,
    confidence: str,
    base_url_override: str | None = None,
) -> dict[str, Any]:
    installed = optional_package_installed(spec)
    requires_install = bool(spec.optional_package and not installed)
    package = spec.optional_package

    message = f"Detected {spec.label} ({confidence} match)."
    if requires_install:
        message += (
            f" Optional adapter package '{package}' is not installed. "
            "The built-in HTTP adapter can still be used."
        )

    return {
        "detected": True,
        "provider": spec.id,
        "label": spec.label,
        "confidence": confidence,
        "base_url": (base_url_override or spec.base_url).rstrip("/"),
        "model": spec.default_model,
        "models": list(spec.models),
        "kind": spec.kind,
        "docs_url": spec.docs_url,
        "requires_install": requires_install,
        "package": package,
        "installed": installed,
        "can_run_without_install": True,
        "message": message,
    }


async def _probe_spec(
    client: httpx.AsyncClient,
    spec: ProviderSpec,
    api_key: str,
) -> ProviderSpec | None:
    if not spec.detection_path:
        return None

    headers = {"Authorization": f"Bearer {api_key}"}
    try:
        response = await client.get(
            f"{spec.base_url.rstrip('/')}{spec.detection_path}",
            headers=headers,
        )
    except (httpx.HTTPError, ValueError):
        return None

    if response.status_code == 200:
        return spec
    return None


async def _probe_ambiguous_key(api_key: str) -> ProviderSpec | None:
    async with httpx.AsyncClient(
        timeout=PROBE_TIMEOUT_SECONDS,
        follow_redirects=True,
    ) as client:
        tasks = [
            _probe_spec(client, PROVIDER_SPECS[provider_id], api_key)
            for provider_id in PROBE_ORDER
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

    for result in results:
        if isinstance(result, ProviderSpec):
            return result
    return None


def _validate_base_url(base_url: str) -> str:
    candidate = (base_url or "").strip().rstrip("/")
    if not candidate:
        return ""
    if not (candidate.startswith("http://") or candidate.startswith("https://")):
        raise ValueError("Base URL must start with http:// or https://.")
    return candidate


async def detect_provider(
    api_key: str,
    base_url: str | None = None,
) -> dict[str, Any]:
    """Detect a provider from a key, optionally honouring a base URL override."""
    key = (api_key or "").strip()
    if not key:
        raise ValueError("Enter an API key first.")
    if len(key) < 8:
        raise ValueError("That API key looks too short to be valid.")

    override = _validate_base_url(base_url or "")

    if override:
        for spec in PROVIDER_SPECS.values():
            if spec.base_url.rstrip("/").lower() == override.lower():
                return detection_payload(spec, "manual", override)
        custom = ProviderSpec(
            id="custom",
            label="Custom OpenAI-compatible",
            base_url=override,
            default_model=CUSTOM.default_model,
            models=CUSTOM.models,
            detection_path=None,
            note="Custom endpoint supplied by the user.",
        )
        return detection_payload(custom, "manual", override)

    prefix_match = detect_by_prefix(key)
    if prefix_match:
        return detection_payload(prefix_match, "prefix")

    probed = await _probe_ambiguous_key(key)
    if probed:
        return detection_payload(probed, "probe")

    return {
        "detected": False,
        "provider": None,
        "label": None,
        "confidence": "unknown",
        "base_url": None,
        "model": None,
        "models": [],
        "kind": None,
        "docs_url": "",
        "requires_install": False,
        "package": None,
        "installed": True,
        "can_run_without_install": True,
        "message": (
            "The key format was not recognised and no provider accepted it. "
            "Choose a provider manually, or set a custom base URL."
        ),
        "suggested_providers": list(PRIMARY_PROVIDER_IDS),
    }


def public_catalog() -> list[dict[str, Any]]:
    return [
        {
            "id": spec.id,
            "label": spec.label,
            "base_url": spec.base_url,
            "default_model": spec.default_model,
            "models": list(spec.models),
            "kind": spec.kind,
            "docs_url": spec.docs_url,
            "optional_package": spec.optional_package,
            "installed": optional_package_installed(spec),
            "primary": spec.id in PRIMARY_PROVIDER_IDS,
            "note": spec.note,
        }
        for spec in PROVIDER_SPECS.values()
    ]
