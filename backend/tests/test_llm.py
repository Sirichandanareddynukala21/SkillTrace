"""Provider chain: success, fallback rules, retries, structured output and log privacy."""
import json
import logging

import httpx
import pytest
from pydantic import BaseModel

from app.core.config import get_settings
from app.core.logging import JsonFormatter, log, redact
from app.services.llm import LLMError, LLMInvalidOutput, LLMUnavailable
from tests.conftest import GEMINI_KEY, REAL_GET_LLM, chat_reply, make_llm


class Answer(BaseModel):
    value: int


def _hosts(sent: list[httpx.Request]) -> list[str]:
    return [r.url.host.split(".")[0] for r in sent]


def _chain(gemini, ollama=None, max_retries: int = 1):  # type: ignore[no-untyped-def]
    """A client whose two providers answer with the given responses (or raise the given exceptions)."""
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        outcome = gemini if request.url.host == "gemini.test" else ollama
        outcome = outcome(request) if callable(outcome) else outcome
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    return make_llm(handler, max_retries), sent


def test_gemini_success() -> None:
    client, sent = _chain(chat_reply("hello", "gemini-test-001"))
    result = client.generate_text("Say hello", system="Be brief")
    assert (result.text, result.provider, result.model, result.fallback_used) == ("hello", "gemini", "gemini-test-001", False)
    assert result.usage == {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18} and result.attempts == []
    assert _hosts(sent) == ["gemini"] and sent[0].headers["authorization"] == f"Bearer {GEMINI_KEY}"
    body = json.loads(sent[0].content)
    assert body["model"] == "gemini-test" and body["temperature"] == 0.0
    assert [m["role"] for m in body["messages"]] == ["system", "user"]


def test_timeout_falls_back_to_ollama() -> None:
    client, sent = _chain(httpx.ReadTimeout("slow"), chat_reply("from ollama", "llama-test"))
    result = client.generate_text("hi")
    assert (result.provider, result.model, result.fallback_used) == ("ollama", "llama-test", True)
    assert _hosts(sent) == ["gemini", "gemini", "ollama"]  # one retry, then fallback
    assert [a["kind"] for a in result.attempts] == ["timeout", "timeout"]


@pytest.mark.parametrize(("status", "kind"), [(429, "rate_limited"), (503, "server_error"), (500, "server_error")])
def test_rate_limit_and_outage_fall_back(status: int, kind: str) -> None:
    client, sent = _chain(httpx.Response(status, text="busy"), chat_reply("ok"), max_retries=0)
    result = client.generate_text("hi")
    assert result.provider == "ollama" and result.attempts == [
        {"provider": "gemini", "model": "gemini-test", "kind": kind, "http_status": status}]
    assert _hosts(sent) == ["gemini", "ollama"]


def test_rate_limit_recovers_on_retry_without_fallback() -> None:
    replies = iter([httpx.Response(429), chat_reply("second time lucky")])
    client, sent = _chain(lambda request: next(replies), chat_reply("unused"))
    result = client.generate_text("hi")
    assert result.provider == "gemini" and not result.fallback_used and _hosts(sent) == ["gemini", "gemini"]


@pytest.mark.parametrize(("status", "kind"), [(401, "auth"), (403, "auth"), (400, "bad_request"), (404, "model_not_found")])
def test_no_fallback_for_errors_a_second_provider_cannot_fix(status: int, kind: str) -> None:
    client, sent = _chain(httpx.Response(status, text="no"), chat_reply("should not be used"))
    with pytest.raises(LLMError) as caught:
        client.generate_text("hi")
    assert caught.value.kind == kind and not caught.value.retryable and caught.value.provider == "gemini"
    assert _hosts(sent) == ["gemini"]  # no retry, no Ollama


def test_both_providers_unavailable() -> None:
    client, sent = _chain(httpx.ConnectError("down"), httpx.ConnectError("down"))
    with pytest.raises(LLMUnavailable) as caught:
        client.generate_text("hi")
    assert _hosts(sent) == ["gemini", "gemini", "ollama", "ollama"]  # bounded: 2 tries each, then stop
    assert {(a["provider"], a["kind"]) for a in caught.value.attempts} == {("gemini", "unreachable"), ("ollama", "unreachable")}
    assert caught.value.status == 503 and "gemini (unreachable), ollama (unreachable)" in caught.value.detail


def test_fallback_model_missing_is_reported_not_hidden() -> None:
    client, _ = _chain(httpx.Response(503), httpx.Response(404, text="model not found"), max_retries=0)
    with pytest.raises(LLMUnavailable) as caught:
        client.generate_text("hi")
    assert [a["kind"] for a in caught.value.attempts] == ["server_error", "model_not_found"]


def test_local_only_mode_and_configured_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    real_get_llm = REAL_GET_LLM
    settings = get_settings()
    assert [p.name for p in real_get_llm().providers] == ["gemini", "ollama"]
    monkeypatch.setattr(settings, "llm_local_only", True)
    assert [(p.name, p.model) for p in real_get_llm().providers] == [("ollama", settings.llm_fallback_model)]
    monkeypatch.setattr(settings, "llm_local_only", False)
    monkeypatch.setattr(settings, "llm_fallback_provider", "")
    assert [p.name for p in real_get_llm().providers] == ["gemini"]


def test_json_output_is_validated_and_repaired_once() -> None:
    replies = iter([chat_reply("```json\n{\"value\": \"not a number\"}\n```"), chat_reply({"value": 42})])
    client, sent = _chain(lambda request: next(replies), chat_reply("unused"))
    parsed, result = client.generate_json("Give a value", Answer)
    assert parsed.value == 42 and result.provider == "gemini" and len(sent) == 2
    assert json.loads(sent[0].content)["response_format"] == {"type": "json_object"}
    assert "not valid" in json.loads(sent[1].content)["messages"][-1]["content"]


def test_invalid_json_twice_is_an_error_without_fallback() -> None:
    client, sent = _chain(chat_reply("I cannot answer in JSON"), chat_reply({"value": 1}))
    with pytest.raises(LLMInvalidOutput):
        client.generate_json("Give a value", Answer)
    assert _hosts(sent) == ["gemini", "gemini"]  # a schema problem is not a reason to switch provider


def test_empty_reply_is_an_error() -> None:
    client, _ = _chain(httpx.Response(200, json={"choices": []}), chat_reply("unused"))
    with pytest.raises(LLMError) as caught:
        client.generate_text("hi")
    assert caught.value.kind == "empty_response"


def test_logs_never_contain_keys_or_prompts() -> None:
    lines: list[str] = []
    handler = logging.Handler()
    handler.emit = lambda record: lines.append(JsonFormatter().format(record))  # type: ignore[method-assign]
    log.addHandler(handler)
    try:
        client, _ = _chain(httpx.Response(503, text=f"upstream said key {GEMINI_KEY}"), chat_reply("ok"), max_retries=0)
        client.generate_text("SECRET-CANDIDATE-SOURCE-CODE", request_id="req-1")
    finally:
        log.removeHandler(handler)
    events = [json.loads(line) for line in lines]
    assert [e["event"] for e in events] == ["llm_call_failed", "llm_fallback", "llm_call"]
    assert events[1] == events[1] | {"from_provider": "gemini", "to_provider": "ollama", "reason": "server_error"}
    assert events[2]["provider"] == "ollama" and events[2]["fallback_used"] and events[2]["request_id"] == "req-1"
    joined = "\n".join(lines)
    assert GEMINI_KEY not in joined and "SECRET-CANDIDATE-SOURCE-CODE" not in joined and "upstream said" not in joined


def test_redaction_and_diagnostics_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    text = redact(f"key={GEMINI_KEY} Authorization: Bearer abc.def-123 postgresql://user:hunter2@db:5432/x")
    assert GEMINI_KEY not in text and "abc.def-123" not in text and "hunter2" not in text
    assert "Bearer [redacted]" in text and "user:[redacted]@db" in text
    # Developer diagnostics are opt-in, and even then the key is still redacted.
    monkeypatch.setattr(get_settings(), "log_diagnostics", True)
    lines: list[str] = []
    handler = logging.Handler()
    handler.emit = lambda record: lines.append(JsonFormatter().format(record))  # type: ignore[method-assign]
    log.addHandler(handler)
    try:
        client, _ = _chain(httpx.Response(503, text=f"body with {GEMINI_KEY}"), chat_reply("ok"), max_retries=0)
        client.generate_text("visible prompt")
    finally:
        log.removeHandler(handler)
    joined = "\n".join(lines)
    assert "visible prompt" in joined and "body with [redacted]" in joined and GEMINI_KEY not in joined


@pytest.mark.parametrize("payload", [{"data": None}, {"data": []}, {}, ["unexpected"]])
def test_check_reports_missing_model_for_any_empty_listing(payload: object) -> None:
    # A fresh Ollama with nothing pulled answers {"data": null}; that must be "down", not a crash.
    client, _ = _chain(httpx.Response(200, json=payload), httpx.Response(200, json=payload))
    for provider in client.providers:
        ok, detail = provider.check()
        assert not ok and ("not available" in detail or "not reachable" in detail)
    unreachable, _ = _chain(httpx.ConnectError("down"), httpx.ConnectError("down"))
    assert unreachable.providers[1].check() == (False, "ollama is not reachable. Start it with: ollama serve")
