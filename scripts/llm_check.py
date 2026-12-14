"""Manual integration check: real calls to the configured LLM providers. Costs a few Gemini tokens.

Run:  make llm-check            (backend on the host)
      make docker-llm-check     (backend in Docker)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.config import get_settings  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.services.llm import LLMClient, OpenAICompatProvider, get_llm, make_provider  # noqa: E402

PROMPT = "Reply with the single word: ready"


def attempt(label: str, client: LLMClient, expect_fallback: bool = False) -> bool:
    try:
        result = client.generate_text(PROMPT)
    except AppError as error:
        print(f"FAIL  {label}: {error.detail}")
        return False
    ok = result.fallback_used == expect_fallback
    print(f"{'ok  ' if ok else 'FAIL'}  {label}: provider={result.provider} model={result.model} "
          f"fallback_used={result.fallback_used} {result.latency_ms} ms reply={result.text.strip()[:40]!r}")
    return ok


def main() -> int:
    s = get_settings()
    chain = get_llm()
    for provider in chain.providers:
        ok, detail = provider.check()
        print(f"{'ok  ' if ok else 'FAIL'}  reachable {provider.name}: {detail}")
    ollama = make_provider("ollama", s.llm_fallback_model)
    # Gemini pointed at a dead port: the request fails as "unreachable", so the chain must fall back.
    dead_gemini = OpenAICompatProvider("gemini", "http://127.0.0.1:9/v1", s.llm_primary_model, "unused", 3)
    results = [
        attempt("configured chain (primary answers)", chain),
        attempt("local-only (Ollama alone)", LLMClient([ollama], 0)),
        attempt("fallback (primary unreachable, Ollama answers)", LLMClient([dead_gemini, ollama], 0),
                expect_fallback=True),
    ]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
