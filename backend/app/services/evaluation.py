"""Answer evaluation against repository evidence.

The judge sees the question, the rubric, the candidate's answer and the evidence. What it returns is
checked before it is stored: citations must point inside the evidence, quotes must come from the answer,
and anything "observed" without a valid citation is moved to inference. The score is computed here from
the rubric verdicts, not taken from the model.
"""
import hashlib
import logging
import uuid
from collections import Counter, defaultdict
from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.logging import log_event
from app.db.models import Answer, Assessment, Assignment, AuditLog, Evaluation, Question, Repository
from app.db.session import SessionLocal
from app.schemas.llm import Citation, Judgement, RubricResult
from app.services import llm as llm_service
from app.services import retrieval
from app.services.llm import LLMResult
from app.services.rag import render
from app.services.retrieval import Evidence, cites_evidence, format_evidence

VERDICT_CREDIT = {"met": 1.0, "partial": 0.5, "missed": 0.0, "contradicted": 0.0}
EXTRA_EVIDENCE = 3  # chunks retrieved with the answer text, on top of the question's own evidence
MAX_EVIDENCE = 6
CLAIM_CREDIT = {"supported": 1.0, "unverified": 0.5, "contradicted": 0.0}


def rubric_score(results: list[RubricResult]) -> float:
    """Share of rubric points earned, 0-100: met counts 1, partial 0.5, missed and contradicted 0."""
    if not results:
        return 0.0
    return round(100 * sum(VERDICT_CREDIT[r.verdict] for r in results) / len(results), 1)


def authenticity(claims: Iterable[dict[str, Any]]) -> dict[str, float] | None:
    """How far the code backs what the candidate said, 0-100, with the counts behind it.

    A claim the code supports counts 1, one it cannot check 0.5, one it contradicts 0. None if no claims.
    """
    # ponytail: claim-check heuristic only. Commit history and originality join it in a later phase.
    counts = Counter(c.get("status") for c in claims if c.get("status") in CLAIM_CREDIT)
    total = sum(counts.values())
    if not total:
        return None
    score = 100 * sum(CLAIM_CREDIT[status] * n for status, n in counts.items()) / total
    return {"score": round(score, 1), **{status: counts[status] for status in CLAIM_CREDIT}}


def authenticity_by_assignment(db: Session, assignment_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, dict[str, float] | None]:
    """Authenticity per interview, computed from its evaluated answers."""
    claims: dict[uuid.UUID, list[dict[str, Any]]] = defaultdict(list)
    rows = db.execute(select(Answer.assignment_id, Evaluation.candidate_claims)
                      .join(Evaluation, Evaluation.answer_id == Answer.id)
                      .where(Answer.assignment_id.in_(list(assignment_ids)), Evaluation.status == "done"))
    for assignment_id, found in rows:
        claims[assignment_id] += found or []
    return {assignment_id: authenticity(found) for assignment_id, found in claims.items()}


def _valid(citations: list[Citation], evidence: list[Evidence]) -> list[Citation]:
    return [c for c in citations if cites_evidence(c.file_path, c.start_line, c.end_line, evidence)]


def _said(quote: str, answer: str) -> str:
    """Keep a quote only if the candidate actually wrote it."""
    squash = lambda text: " ".join(text.lower().split())  # noqa: E731
    return quote.strip() if quote.strip() and squash(quote) in squash(answer) else ""


def evaluate_answer(question: str, answer: str, rubric: list[str],
                    evidence: list[Evidence]) -> tuple[Judgement, float, LLMResult, str]:
    """Judge an answer using only `evidence`. Returns (checked judgement, score, llm result, prompt hash)."""
    numbered = "\n".join(f"{n}. {point}" for n, point in enumerate(rubric, 1))
    prompt = render("judge.txt", evidence=format_evidence(evidence), question=question, rubric=numbered,
                    answer=answer)
    judgement, result = llm_service.get_llm().generate_json(prompt, Judgement)

    # One result per rubric point, in order. A point the model skipped counts as missed.
    by_point = {r.point: r for r in reversed(judgement.rubric) if 1 <= r.point <= len(rubric)}
    results = []
    for n in range(1, len(rubric) + 1):
        r = by_point.get(n) or RubricResult(point=n, verdict="missed", note="The model did not assess this point.")
        r.citations = _valid(r.citations, evidence)
        r.candidate_said = _said(r.candidate_said, answer)
        if r.verdict in ("met", "partial") and not r.candidate_said:
            # Credit needs words the candidate actually wrote.
            r.verdict, r.note = "missed", (r.note + " No matching statement found in the answer.").strip()
        results.append(r)
    judgement.rubric = results

    # A repository fact needs a citation inside the evidence; without one it is only the judge's inference.
    observed = []
    for fact in judgement.observed:
        fact.citations = _valid(fact.citations, evidence)
        if fact.citations:
            observed.append(fact)
        else:
            judgement.inferences.append(fact.text)
    judgement.observed = observed
    for claim in judgement.candidate_claims:
        claim.citations = _valid(claim.citations, evidence)
        if claim.status != "unverified" and not claim.citations:
            claim.status = "unverified"
    return judgement, rubric_score(results), result, hashlib.sha256(prompt.encode()).hexdigest()


def evidence_for(db: Session, repo: Repository, question: Question, answer_text: str) -> list[Evidence]:
    """The question's own evidence, plus code the existing retrieval finds for what the candidate wrote."""
    stored = retrieval.chunks_by_id(db, repo.id, question.evidence_chunk_ids or [])
    evidence = [stored[i] for i in question.evidence_chunk_ids or [] if i in stored]
    for found in retrieval.retrieve(db, repo, answer_text[:500], EXTRA_EVIDENCE):
        overlaps = any(e.file_path == found.file_path and e.start_line <= found.end_line
                       and found.start_line <= e.end_line for e in evidence)
        if not overlaps and len(evidence) < MAX_EVIDENCE:
            evidence.append(found)
    return evidence


def evaluate_stored_answer(db: Session, answer: Answer) -> Evaluation:
    """Evaluate one saved answer and store the result (replacing any earlier one)."""
    question = db.get(Question, answer.question_id)
    assessment = db.get(Assessment, question.assessment_id) if question else None
    repo = db.get(Repository, assessment.repo_id) if assessment else None
    evaluation = db.scalar(select(Evaluation).where(Evaluation.answer_id == answer.id)) or Evaluation(answer_id=answer.id)
    try:
        if question is None or assessment is None or repo is None:
            raise AppError("The question or repository for this answer no longer exists.")
        evidence = evidence_for(db, repo, question, answer.text)
        judgement, score, result, prompt_hash = evaluate_answer(question.text, answer.text, question.rubric, evidence)
    except AppError as failure:
        db.rollback()
        evaluation.status, evaluation.error, evaluation.score = "failed", failure.detail, None
        log_event("evaluation_failed", logging.WARNING, answer_id=answer.id, **failure.diagnostics)
    else:
        data: dict[str, Any] = judgement.model_dump()
        evaluation.status, evaluation.error, evaluation.score = "done", None, score
        evaluation.summary, evaluation.rubric_results = data["summary"], data["rubric"]
        evaluation.observed, evaluation.candidate_claims = data["observed"], data["candidate_claims"]
        evaluation.inferences, evaluation.strengths, evaluation.gaps = data["inferences"], data["strengths"], data["gaps"]
        evaluation.evidence_chunk_ids = [e.chunk_id for e in evidence]
        evaluation.provenance = {
            "repo_id": str(repo.id), "commit_sha": repo.commit_sha, "provider": result.provider,
            "model": result.model, "fallback_used": result.fallback_used, "prompt_hash": prompt_hash,
            "chunks": [{"chunk_id": e.chunk_id, "file_path": e.file_path, "start_line": e.start_line,
                        "end_line": e.end_line} for e in evidence],
        }
        db.add(AuditLog(assessment_id=assessment.id, event="answer_evaluated", model_name=result.model,
                        prompt_hash=prompt_hash, latency_ms=result.latency_ms,
                        payload={"answer_id": str(answer.id), "score": score, "provider": result.provider,
                                 "evidence_chunk_ids": evaluation.evidence_chunk_ids}))
    db.add(evaluation)
    db.commit()
    return evaluation


def refresh_assignment_score(db: Session, assignment: Assignment) -> None:
    """Mean rubric score over every question of the assessment; an unanswered question scores 0."""
    question_ids = list(db.scalars(select(Question.id).where(Question.assessment_id == assignment.assessment_id)))
    rows = db.execute(
        select(Answer.question_id, Evaluation.status, Evaluation.score)
        .join(Evaluation, Evaluation.answer_id == Answer.id).where(Answer.assignment_id == assignment.id)
    ).all()
    failed = any(status == "failed" for _, status, _ in rows)
    scores = {question_id: score or 0.0 for question_id, status, score in rows if status == "done"}
    assignment.evaluation_status = "failed" if failed else "done"
    assignment.score = None if failed or not question_ids else round(
        sum(scores.get(q, 0.0) for q in question_ids) / len(question_ids), 1)
    db.commit()


def run_evaluation(assignment_id: uuid.UUID) -> None:
    """Background job: evaluate every answer of a finished interview."""
    with SessionLocal() as db:
        assignment = db.get(Assignment, assignment_id)
        if assignment is None:
            return
        log_event("evaluation_started", assignment_id=assignment_id)
        for answer in db.scalars(select(Answer).where(Answer.assignment_id == assignment.id)):
            evaluate_stored_answer(db, answer)
        refresh_assignment_score(db, assignment)
        log_event("evaluation_done", assignment_id=assignment_id, status=assignment.evaluation_status,
                  score=assignment.score)
