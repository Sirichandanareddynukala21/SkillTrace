"""Question generation, grounded in repository evidence.

A question always starts from a real chunk of the candidate's code (the seed), plus related chunks found
by the existing hybrid retrieval. The LLM only ever sees that evidence, and what it returns is checked
against it before anything is saved.
"""
import hashlib
import logging
import uuid
from pathlib import PurePosixPath

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.logging import log_event
from app.db.models import Assessment, AuditLog, CodeChunk, Question, Repository
from app.db.session import SessionLocal
from app.schemas.llm import QuestionDraft
from app.services import llm as llm_service
from app.services import retrieval
from app.services.chunker import PARSED
from app.services.llm import LLMInvalidOutput, LLMResult
from app.services.rag import render
from app.services.retrieval import Evidence, format_evidence, tokenize

# The mix for an eight-question interview; repeats for longer ones. Mostly easy, never hard: the point is
# to tell the author from someone who skimmed, not to quiz the author.
PLAN = [("implementation", "easy"), ("responsibility", "easy"), ("flow", "easy"), ("design", "medium"),
        ("implementation", "easy"), ("cross_file", "medium"), ("flow", "easy"), ("responsibility", "easy")]
MIN_SEED_LINES = 6
CONTEXT_CHUNKS = 3  # related chunks sent with the seed
MAX_SEED_TRIES = 3  # seeds tried per question slot before giving up on that slot
_NOT_SOURCE = {"test", "tests", "__tests__", "spec", "specs", "docs", "doc", "examples", "example", "migrations",
               "alembic", "fixtures", "scripts", "benchmarks"}


_BUILD_FILES = {"setup.py", "noxfile.py", "fabfile.py", "tasks.py", "manage.py", "gulpfile.js", "gruntfile.js",
                "webpack.config.js", "vite.config.js", "vite.config.ts", "rollup.config.js", "babel.config.js"}


def _source_path(file_path: str) -> bool:
    """The project's own code: not tests, docs, examples, migrations or build scripts."""
    path = PurePosixPath(file_path)
    name = path.name.lower()
    return (
        not _NOT_SOURCE.intersection(part.lower() for part in path.parts[:-1])
        and not name.startswith(("test_", "conftest")) and ".test." not in name and ".spec." not in name
        and name not in _BUILD_FILES
    )


def _is_source(chunk: CodeChunk) -> bool:
    """Substantial functions and classes in the project's own source."""
    return (
        chunk.chunk_type in ("function", "class") and chunk.language in PARSED
        and chunk.end_line - chunk.start_line + 1 >= MIN_SEED_LINES and _source_path(chunk.file_path)
    )


def seed_chunks(db: Session, repo: Repository) -> list[CodeChunk]:
    """Chunks worth asking about, largest first, taking turns between files so questions spread out."""
    by_file: dict[str, dict[str | None, CodeChunk]] = {}
    for chunk in db.scalars(select(CodeChunk).where(CodeChunk.repo_id == repo.id).order_by(CodeChunk.id)):
        if not _is_source(chunk):
            continue
        symbols = by_file.setdefault(chunk.file_path, {})
        best = symbols.get(chunk.symbol_name)  # typing overloads repeat a name; keep the real body
        if best is None or chunk.end_line - chunk.start_line > best.end_line - best.start_line:
            symbols[chunk.symbol_name] = chunk
    files = [sorted(symbols.values(), key=lambda c: (c.start_line - c.end_line, c.id)) for symbols in by_file.values()]
    files.sort(key=lambda chunks: (chunks[0].start_line - chunks[0].end_line, chunks[0].file_path))
    seeds: list[CodeChunk] = []
    for turn in range(max((len(f) for f in files), default=0)):
        seeds += [f[turn] for f in files if turn < len(f)]
    return seeds


def context_for(db: Session, repo: Repository, seed: CodeChunk, question_type: str) -> list[Evidence]:
    """The seed plus related chunks from the existing hybrid retrieval. The seed is always first."""
    short_name = (seed.symbol_name or "").rsplit(".", 1)[-1]
    query = seed.file_path if question_type == "responsibility" else f"{short_name} {seed.symbol_name} {seed.file_path}"
    # Fetch a few extra, since tests and docs that mention the seed are dropped: questions are about the code.
    related = [e for e in retrieval.retrieve(db, repo, query, CONTEXT_CHUNKS + 5)
               if e.chunk_id != seed.id and _source_path(e.file_path) and e.language in PARSED
               and not (e.file_path == seed.file_path and e.start_line <= seed.end_line and seed.start_line <= e.end_line)]
    if question_type == "cross_file":
        related.sort(key=lambda e: e.file_path == seed.file_path)  # other files first
    return [retrieval.as_evidence(seed), *related[:CONTEXT_CHUNKS]]


def generate_question(evidence: list[Evidence], question_type: str = "implementation",
                      difficulty: str = "medium") -> tuple[QuestionDraft, LLMResult, str]:
    """One question with its rubric, grounded in the given chunks. Returns (draft, llm result, prompt hash)."""
    prompt = render("question_gen.txt", evidence=format_evidence(evidence), question_type=question_type,
                    difficulty=difficulty)
    draft, result = llm_service.get_llm().generate_json(prompt, QuestionDraft)
    known_ids = {e.chunk_id for e in evidence}
    cited = [i for i in draft.evidence_chunk_ids if i in known_ids]
    # The seed (first chunk) is always part of the provenance; then whatever else the model relied on.
    draft.evidence_chunk_ids = list(dict.fromkeys([evidence[0].chunk_id, *cited]))
    # Grounding check: the question must name something that really is in the evidence.
    vocabulary = {token for e in evidence for token in tokenize(f"{e.file_path} {e.content}")}
    named = [i for i in draft.key_identifiers if set(tokenize(i)) and set(tokenize(i)) <= vocabulary]
    question = draft.question.lower()
    names_code = any(i.lower() in question for i in named)
    names_file = any(e.file_path.rsplit("/", 1)[-1].lower() in question for e in evidence)
    if not named or not (names_code or names_file):
        raise LLMInvalidOutput("The AI model wrote a question that does not refer to the project's code. Try again.")
    draft.key_identifiers = named
    draft.rubric = [point.strip() for point in draft.rubric if point.strip()]
    draft.type, draft.difficulty = question_type, difficulty  # type: ignore[assignment]  # the plan decides, not the model
    return draft, result, hashlib.sha256(prompt.encode()).hexdigest()


def _save(db: Session, assessment: Assessment, position: int, draft: QuestionDraft, result: LLMResult,
          prompt_hash: str, existing: Question | None = None) -> Question:
    question = existing or Question(assessment_id=assessment.id, position=position)
    question.text, question.type, question.difficulty = draft.question, draft.type, draft.difficulty
    question.rubric, question.key_identifiers = draft.rubric, draft.key_identifiers
    question.reference_answer, question.evidence_chunk_ids = draft.reference_answer, draft.evidence_chunk_ids
    question.generation = {"provider": result.provider, "model": result.model, "prompt_hash": prompt_hash,
                           "fallback_used": result.fallback_used}
    db.add(question)
    db.add(AuditLog(assessment_id=assessment.id, event="question_generated", model_name=result.model,
                    prompt_hash=prompt_hash, latency_ms=result.latency_ms,
                    payload={"position": position, "type": draft.type, "provider": result.provider,
                             "evidence_chunk_ids": draft.evidence_chunk_ids}))
    db.commit()
    return question


def _unused_seeds(db: Session, repo: Repository, questions: list[Question]) -> list[CodeChunk]:
    used = {q.evidence_chunk_ids[0] for q in questions if q.evidence_chunk_ids}
    return [s for s in seed_chunks(db, repo) if s.id not in used]


def _one(db: Session, repo: Repository, seeds: list[CodeChunk], question_type: str,
         difficulty: str) -> tuple[QuestionDraft, LLMResult, str] | None:
    """Try seeds in order until one yields a grounded question. Consumes the seeds it tries."""
    for _ in range(min(MAX_SEED_TRIES, len(seeds))):
        seed = seeds.pop(0)
        try:
            return generate_question(context_for(db, repo, seed, question_type), question_type, difficulty)
        except LLMInvalidOutput:
            log_event("question_rejected", logging.WARNING, repo_id=repo.id, seed=seed.id, type=question_type)
    return None


def generate_for_assessment(assessment_id: uuid.UUID) -> None:
    """Background job: fill the assessment up to its question count. Saves each question as it is made."""
    with SessionLocal() as db:
        assessment = db.get(Assessment, assessment_id)
        if assessment is None:
            return
        repo = db.get(Repository, assessment.repo_id)
        questions = list(db.scalars(select(Question).where(Question.assessment_id == assessment.id)))
        made, error = 0, None
        try:
            if repo is None:
                raise AppError("The repository for this assessment no longer exists.")
            seeds = _unused_seeds(db, repo, questions)
            if not seeds and not questions:
                raise AppError("This repository has no functions or classes long enough to ask about.")
            position = max((q.position for q in questions), default=0)
            while len(questions) + made < assessment.question_count and seeds:
                slot = len(questions) + made
                generated = _one(db, repo, seeds, *PLAN[slot % len(PLAN)])
                if generated is None:
                    continue
                position += 1
                _save(db, assessment, position, *generated)
                made += 1
            missing = assessment.question_count - len(questions) - made
            if missing > 0:
                error = (f"Only {len(questions) + made} grounded questions could be written for this repository; "
                         f"{missing} short of the number asked for.")
        except AppError as failure:  # includes the LLM being unavailable; questions made so far are kept
            db.rollback()
            error = failure.detail
            log_event("question_generation_failed", logging.WARNING, assessment_id=assessment_id, **failure.diagnostics)
        except Exception as failure:  # noqa: BLE001 - a background job must record the failure, not vanish
            db.rollback()
            error = "Question generation stopped unexpectedly. Try again; if it repeats, check the backend log."
            log_event("question_generation_crashed", logging.ERROR, assessment_id=assessment_id, error=repr(failure))
        assessment.generation_status = "failed" if error and made == 0 else "done"
        assessment.generation_error = error
        db.commit()
        log_event("questions_generated", assessment_id=assessment_id, made=made, status=assessment.generation_status)


def regenerate(db: Session, assessment: Assessment, question: Question) -> Question:
    """Replace one question with a new one of the same type and difficulty, from a seed not already in use."""
    repo = db.get(Repository, assessment.repo_id)
    questions = list(db.scalars(select(Question).where(Question.assessment_id == assessment.id)))
    seeds = _unused_seeds(db, repo, questions) if repo else []
    generated = _one(db, repo, seeds, question.type, question.difficulty) if repo else None
    if generated is None:
        raise AppError("No other part of this repository gave a grounded question. Edit this one instead.")
    return _save(db, assessment, question.position, *generated, existing=question)


def next_position(db: Session, assessment_id: uuid.UUID) -> int:
    return (db.scalar(select(func.max(Question.position)).where(Question.assessment_id == assessment_id)) or 0) + 1
