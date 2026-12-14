"""Repository explanation: retrieve evidence, ask the LLM, keep only citations that point at that evidence."""
import hashlib
import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.db.models import AuditLog, Repository
from app.schemas.llm import Explanation
from app.services import llm as llm_service
from app.services import retrieval
from app.services.retrieval import Evidence

PROMPTS = Path(__file__).resolve().parents[1] / "prompts"
NO_EVIDENCE = ("No code in this repository matched the question, so there is nothing to base an answer on. "
               "Rephrase the question using names from the project.")


def render(template: str, **values: str) -> str:
    """Fill a prompt file. Uses replace, not str.format, because prompts and code contain braces."""
    text = (PROMPTS / template).read_text()
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    return text


@dataclass
class RagAnswer:
    request_id: str
    explanation: Explanation
    evidence: list[Evidence]
    llm: llm_service.LLMResult | None  # None when no evidence was found, so no model was called
    dropped_citations: int = 0


def explain(db: Session, repo: Repository, question: str, k: int = 5) -> RagAnswer:
    """Answer a question about one repository, grounded in retrieved code."""
    request_id = uuid.uuid4().hex[:12]
    log_event("rag_started", request_id=request_id, repo_id=repo.id, commit_sha=repo.commit_sha)
    evidence = retrieval.retrieve(db, repo, question, k)
    if not evidence:
        log_event("rag_no_evidence", request_id=request_id, repo_id=repo.id)
        return RagAnswer(request_id, Explanation(answer=NO_EVIDENCE, insufficient_evidence=True), [], None)

    prompt = render("explain.txt", evidence=retrieval.format_evidence(evidence), question=question)
    explanation, result = llm_service.get_llm().generate_json(prompt, Explanation, request_id=request_id)

    # The model can only cite what it was shown. Anything else is dropped, and a claim left with no
    # citation is no longer "observed".
    dropped = 0
    for claim in explanation.claims:
        valid = [c for c in claim.citations
                 if retrieval.cites_evidence(c.file_path, c.start_line, c.end_line, evidence)]
        dropped += len(claim.citations) - len(valid)
        claim.citations = valid
        if not valid:
            claim.kind = "inferred"

    db.add(AuditLog(
        event="rag_explain", model_name=result.model, latency_ms=result.latency_ms,
        prompt_hash=hashlib.sha256(prompt.encode()).hexdigest(),
        payload={"request_id": request_id, "repo_id": str(repo.id), "commit_sha": repo.commit_sha,
                 "chunk_ids": [e.chunk_id for e in evidence], "provider": result.provider,
                 "fallback_used": result.fallback_used, "failed_attempts": result.attempts,
                 "usage": result.usage, "dropped_citations": dropped,
                 "insufficient_evidence": explanation.insufficient_evidence},
    ))
    db.commit()
    log_event("rag_done", request_id=request_id, provider=result.provider, model=result.model,
              evidence=len(evidence), claims=len(explanation.claims), dropped_citations=dropped,
              insufficient_evidence=explanation.insufficient_evidence)
    return RagAnswer(request_id, explanation, evidence, result, dropped)
