"""Bring-your-own-key LLM client.

Supported provider families:
- OpenAI-compatible ``/chat/completions`` (OpenAI, NVIDIA NIM, DeepSeek,
  OpenRouter, xAI Grok, Groq, Mistral, Together, Fireworks, DeepInfra, custom).
- Anthropic Messages API (Claude).
- Google Generative Language API (Gemini).

Keys are supplied per request by the caller and are never persisted or logged
by the backend. If no key is supplied the AI service falls back to local static
analysis.
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from app.engine.ai.providers import CUSTOM, ProviderSpec, get_spec, optional_package_installed


class LLMError(RuntimeError):
    """Raised when a provider call fails or returns an unusable response."""


@dataclass
class LLMConfig:
    provider: str
    api_key: str
    model: str | None = None
    base_url: str | None = None

    def normalized_provider(self) -> str:
        return (self.provider or "openai").strip().lower()

    def resolved_spec(self) -> ProviderSpec:
        spec = get_spec(self.normalized_provider())
        if spec is None:
            raise LLMError(f"Unknown AI provider '{self.provider}'.")
        return spec

    def resolved_model(self) -> str:
        spec = self.resolved_spec()
        model = (self.model or "").strip()
        return model or spec.default_model

    def resolved_base_url(self) -> str:
        spec = self.resolved_spec()
        base = (self.base_url or "").strip() or spec.base_url
        return base.rstrip("/")


class LLMClient:
    def __init__(self, config: LLMConfig, timeout: float = 90.0):
        if not config.api_key or not config.api_key.strip():
            raise LLMError("No API key was provided.")
        self.config = config
        self.spec = config.resolved_spec()
        self.timeout = timeout

    @property
    def provider(self) -> str:
        return self.spec.id

    @property
    def model(self) -> str:
        return self.config.resolved_model()

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        if self.spec.kind == "anthropic":
            return self._complete_anthropic(system_prompt, user_prompt)
        if self.spec.kind == "gemini":
            return self._complete_gemini(system_prompt, user_prompt)
        if self.provider == "mistral":
            native = self._complete_mistral_native(system_prompt, user_prompt)
            if native is not None:
                return native
        return self._complete_openai_compatible(system_prompt, user_prompt)

    # --- Providers -------------------------------------------------------

    def _complete_openai_compatible(self, system_prompt: str, user_prompt: str) -> str:
        url = f"{self.config.resolved_base_url()}/chat/completions"
        payload = {
            "model": self.model,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self.config.api_key.strip()}",
            "Content-Type": "application/json",
        }
        if self.provider == "openrouter":
            headers["HTTP-Referer"] = "http://localhost:3000"
            headers["X-Title"] = "OpenRepo"

        response = self._post(url, payload, headers)

        try:
            data = response.json()
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"{self.spec.label} returned an unexpected response shape.") from exc

        return self._clean(content)

    def _complete_anthropic(self, system_prompt: str, user_prompt: str) -> str:
        url = f"{self.config.resolved_base_url()}/messages"
        payload = {
            "model": self.model,
            "max_tokens": 8192,
            "temperature": 0.2,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        headers = {
            "x-api-key": self.config.api_key.strip(),
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }

        response = self._post(url, payload, headers)

        try:
            data = response.json()
            blocks = data["content"]
            content = "".join(
                block.get("text", "")
                for block in blocks
                if isinstance(block, dict) and block.get("type") == "text"
            )
        except (ValueError, KeyError, TypeError) as exc:
            raise LLMError("Claude returned an unexpected response shape.") from exc

        return self._clean(content)

    def _complete_gemini(self, system_prompt: str, user_prompt: str) -> str:
        model = self.model.removeprefix("models/")
        url = f"{self.config.resolved_base_url()}/models/{model}:generateContent"
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.2},
        }
        params = {"key": self.config.api_key.strip()}

        try:
            response = httpx.post(url, params=params, json=payload, timeout=self.timeout)
        except httpx.TimeoutException as exc:
            raise LLMError(f"Gemini request timed out after {self.timeout:.0f}s.") from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"Could not reach Gemini: {exc}") from exc

        if response.status_code >= 400:
            raise LLMError(self._error_message(response))

        try:
            data = response.json()
            parts = data["candidates"][0]["content"]["parts"]
            content = "".join(part.get("text", "") for part in parts)
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError("Gemini returned an unexpected response shape.") from exc

        return self._clean(content)

    def _complete_mistral_native(self, system_prompt: str, user_prompt: str) -> str | None:
        """Use the optional Mistral SDK when installed; fall back to HTTP."""
        if not self.spec.optional_package or not optional_package_installed(self.spec):
            return None
        try:
            from mistralai import Mistral  # type: ignore

            client = Mistral(api_key=self.config.api_key.strip())
            response = client.chat.complete(
                model=self.model,
                temperature=0.2,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            )
            content = response.choices[0].message.content
            if isinstance(content, list):
                content = "".join(
                    part.get("text", "") if isinstance(part, dict) else str(part)
                    for part in content
                )
            return self._clean(str(content))
        except Exception:
            # The HTTP compatibility layer remains the source of truth.
            return None

    # --- Helpers ---------------------------------------------------------

    def _post(self, url: str, payload: dict, headers: dict) -> httpx.Response:
        try:
            response = httpx.post(url, json=payload, headers=headers, timeout=self.timeout)
        except httpx.TimeoutException as exc:
            raise LLMError(
                f"{self.spec.label} request timed out after {self.timeout:.0f}s."
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"Could not reach {self.spec.label}: {exc}") from exc

        if response.status_code >= 400:
            raise LLMError(self._error_message(response))
        return response

    @staticmethod
    def _clean(content: str | None) -> str:
        text = (content or "").strip()
        if not text:
            raise LLMError("The model returned an empty response.")
        return text

    def _error_message(self, response: httpx.Response) -> str:
        detail = ""
        try:
            body = response.json()
            error = body.get("error", body)
            if isinstance(error, dict):
                detail = error.get("message") or error.get("status") or ""
            elif isinstance(error, str):
                detail = error
        except ValueError:
            detail = (response.text or "").strip()[:300]

        message = f"{self.spec.label} API error {response.status_code}"
        if detail:
            message += f": {detail}"
        if response.status_code in (401, 403):
            message += " (check that the API key is valid)"
        elif response.status_code == 429:
            message += " (rate limited or out of quota)"
        elif response.status_code == 404:
            message += " (check the model name and base URL)"
        return message
