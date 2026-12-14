"""Provider-independent LLM access: the primary provider first, the fallback when it is unavailable.

Gemini and Ollama both speak the OpenAI chat-completions protocol, so one provider class serves both.
The rest of the app only uses `get_llm().generate_text(...)` and `.generate_json(...)`.
"""
import logging
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import diag, log_event

T = TypeVar("T", bound=BaseModel)

# Failures a second provider can reasonably fix. Everything else is reported, not retried.
RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}
_KIND_BY_STATUS = {400: "bad_request", 401: "auth", 403: "auth", 404: "model_not_found", 429: "rate_limited"}
_FIX = {
    "auth": "it rejected the API key. Check GEMINI_API_KEY in .env, then restart the backend.",
    "model_not_found": "it does not have the model '{model}'. For Ollama run: ollama pull {model}. "
    "For Gemini check LLM_PRIMARY_MODEL in .env.",
    "bad_request": "it rejected the request as invalid. Try a shorter question.",
    "empty_response": "it returned no text. Rephrase the question and try again.",
}


class LLMError(AppError):
    """One provider call failed. `retryable` says whether retrying or falling back makes sense."""

    status = 502
    code = "llm_rejected"

    def __init__(self, provider: str, model: str, kind: str, retryable: bool, http_status: int | None = None,
                 body: str = "") -> None:
        fix = _FIX.get(kind, "it is temporarily unavailable. Try again in a minute.").format(model=model)
        super().__init__(f"The AI provider {provider} could not answer: {fix}", diagnostics=diag(body=body[:500]))
        self.provider, self.model, self.kind = provider, model, kind
        self.retryable, self.http_status = retryable, http_status

    def summary(self) -> dict[str, Any]:
        return {"provider": self.provider, "model": self.model, "kind": self.kind, "http_status": self.http_status}


class LLMUnavailable(AppError):
    """Every configured provider failed."""

    status = 503
    code = "llm_unavailable"

    def __init__(self, attempts: list[dict[str, Any]]) -> None:
        seen = ", ".join(dict.fromkeys(f"{a['provider']} ({a['kind']})" for a in attempts))
        super().__init__(
            f"No AI model is available right now: {seen}. Check your internet connection, make sure Ollama is "
            "running and its model is pulled, then try again.",
            diagnostics={"attempts": attempts},
        )
        self.attempts = attempts


class LLMInvalidOutput(AppError):
    """The model answered, but not in the structure we asked for, even after one repair attempt."""

    status = 502
    code = "llm_invalid_output"


@dataclass
class LLMResult:
    """A model reply plus where it came from."""

    text: str
    provider: str
    model: str
    latency_ms: int
    usage: dict[str, int] | None = None
    fallback_used: bool = False
    attempts: list[dict[str, Any]] = field(default_factory=list)  # failed attempts before this reply


class OpenAICompatProvider:
    """A chat-completions endpoint (Gemini's OpenAI-compatible API, or Ollama's /v1)."""

    def __init__(self, name: str, base_url: str, model: str, api_key: str, timeout_s: float,
                 client: httpx.Client | None = None) -> None:
        self.name, self.model = name, model
        self._base_url, self._api_key = base_url.rstrip("/"), api_key
        self._client = client or httpx.Client(timeout=timeout_s)

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            res = self._client.request(
                method, f"{self._base_url}{path}", headers={"Authorization": f"Bearer {self._api_key}"}, **kwargs
            )
        except httpx.TimeoutException:
            raise LLMError(self.name, self.model, "timeout", retryable=True) from None
        except httpx.TransportError:
            raise LLMError(self.name, self.model, "unreachable", retryable=True) from None
        if res.status_code >= 400:
            status = res.status_code
            kind = _KIND_BY_STATUS.get(status, "server_error" if status >= 500 else "bad_request")
            raise LLMError(self.name, self.model, kind, status in RETRYABLE_STATUS, status, res.text)
        return res

    def generate(self, prompt: str, *, system: str | None, json_mode: bool,
                 temperature: float) -> tuple[str, str, dict[str, int] | None]:
        """Return (text, model that answered, token usage if reported)."""
        messages = [{"role": "system", "content": system}] if system else []
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [*messages, {"role": "user", "content": prompt}],
            "temperature": temperature,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        data = self._request("POST", "/chat/completions", json=body).json()
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            text = None
        if not text:
            raise LLMError(self.name, self.model, "empty_response", retryable=False)
        usage = data.get("usage") or None
        if usage:
            usage = {k: v for k, v in usage.items() if isinstance(v, int)}
        return text, data.get("model") or self.model, usage

    def check(self) -> tuple[bool, str]:
        """Is the service reachable and is the configured model there? Does not run inference."""
        try:
            models = self._client.request(
                "GET", f"{self._base_url}/models", headers={"Authorization": f"Bearer {self._api_key}"}, timeout=4
            )
            models.raise_for_status()
            # A fresh Ollama with nothing pulled answers {"data": null}.
            ids = {m["id"].removeprefix("models/") for m in models.json().get("data") or []}
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            hint = "Start it with: ollama serve" if self.name == "ollama" else "Check GEMINI_API_KEY and your internet connection"
            return False, f"{self.name} is not reachable. {hint}"
        if self.model in ids or f"{self.model}:latest" in ids:
            return True, f"Model {self.model} available"
        hint = f"Pull it with: ollama pull {self.model}" if self.name == "ollama" else "Check the model name in .env"
        return False, f"Model {self.model} is not available. {hint}"


class LLMClient:
    """Tries each provider in order, with bounded retries. This is the only LLM interface the app uses."""

    def __init__(self, providers: list[OpenAICompatProvider], max_retries: int = 1, backoff_s: float = 0.5) -> None:
        self.providers, self._max_retries, self._backoff_s = providers, max_retries, backoff_s

    def generate_text(self, prompt: str, *, system: str | None = None, json_mode: bool = False,
                      temperature: float = 0.0, request_id: str | None = None) -> LLMResult:
        attempts: list[dict[str, Any]] = []
        for index, provider in enumerate(self.providers):
            for attempt in range(self._max_retries + 1):
                started = time.monotonic()
                try:
                    text, model, usage = provider.generate(
                        prompt, system=system, json_mode=json_mode, temperature=temperature
                    )
                except LLMError as error:
                    attempts.append(error.summary())
                    log_event("llm_call_failed", logging.WARNING, request_id=request_id, attempt=attempt + 1,
                              retryable=error.retryable, **error.summary(), **error.diagnostics)
                    if not error.retryable:
                        if index == 0:
                            raise  # a second provider cannot fix a bad key, a bad request or a bad model name
                        raise LLMUnavailable(attempts) from None
                    if attempt < self._max_retries:
                        time.sleep(self._backoff_s * (attempt + 1))
                    continue
                result = LLMResult(text, provider.name, model, int((time.monotonic() - started) * 1000),
                                   usage, fallback_used=index > 0, attempts=attempts)
                log_event("llm_call", request_id=request_id, provider=provider.name, model=model,
                          latency_ms=result.latency_ms, usage=usage, fallback_used=result.fallback_used,
                          **diag(prompt=prompt))
                return result
            if index + 1 < len(self.providers):
                log_event("llm_fallback", logging.WARNING, request_id=request_id, from_provider=provider.name,
                          to_provider=self.providers[index + 1].name, reason=attempts[-1]["kind"])
        raise LLMUnavailable(attempts)

    def generate_json(self, prompt: str, schema: type[T], *, system: str | None = None,
                      request_id: str | None = None) -> tuple[T, LLMResult]:
        """Return a validated `schema` instance. One repair attempt on invalid output, then an error."""
        result = self.generate_text(prompt, system=system, json_mode=True, request_id=request_id)
        try:
            return schema.model_validate_json(_strip_fences(result.text)), result
        except ValidationError as error:
            problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()[:5])
            log_event("llm_invalid_output", logging.WARNING, request_id=request_id, provider=result.provider,
                      problems=problems)
        repair = (f"{prompt}\n\nYour previous reply was not valid for the required JSON structure ({problems}). "
                  "Reply again with only the corrected JSON object.")
        result = self.generate_text(repair, system=system, json_mode=True, request_id=request_id)
        try:
            return schema.model_validate_json(_strip_fences(result.text)), result
        except ValidationError:
            raise LLMInvalidOutput(
                "The AI model returned an answer in the wrong format twice. Try again, or rephrase the question."
            ) from None


def _strip_fences(text: str) -> str:
    """Drop a Markdown code fence around a JSON reply."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0]
    return text.strip()


def make_provider(name: str, model: str) -> OpenAICompatProvider:
    """Build a provider from settings. Names: gemini, ollama."""
    s = get_settings()
    if name == "gemini":
        return OpenAICompatProvider("gemini", s.gemini_base_url, model, s.gemini_api_key, s.gemini_timeout_s)
    if name == "ollama":
        return OpenAICompatProvider("ollama", s.ollama_base_url, model, "ollama", s.ollama_timeout_s)
    raise ValueError(f"Unknown LLM provider '{name}'. Use 'gemini' or 'ollama'.")


@lru_cache
def get_llm() -> LLMClient:
    """The configured provider chain."""
    s = get_settings()
    if s.llm_local_only:
        chain = [make_provider("ollama", s.llm_fallback_model)]
    else:
        chain = [make_provider(s.llm_primary_provider, s.llm_primary_model)]
        if s.llm_fallback_provider and s.llm_fallback_provider != s.llm_primary_provider:
            chain.append(make_provider(s.llm_fallback_provider, s.llm_fallback_model))
    return LLMClient(chain, s.llm_max_retries)
