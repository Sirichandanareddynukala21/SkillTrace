"""SQLAlchemy models for every table in the schema."""
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, Uuid, func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

# JSONB on PostgreSQL, plain JSON elsewhere (SQLite in tests).
Json = JSON().with_variant(JSONB(), "postgresql")


class UtcDateTime(TypeDecorator[datetime]):
    """A timezone-aware timestamp. SQLite drops the zone on the way back; this restores it as UTC."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


Timestamp = UtcDateTime()


class Base(DeclarativeBase):
    """Base class for all models."""


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, primary_key=True, default=uuid.uuid4)


def _fk(target: str, **kwargs: Any) -> Mapped[Any]:
    return mapped_column(Uuid, ForeignKey(target, ondelete="CASCADE"), index=True, **kwargs)


def _created() -> Mapped[datetime]:
    return mapped_column(Timestamp, server_default=func.now())


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = _id()
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(16))
    github_username: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = _created()


class Repository(Base):
    __tablename__ = "repositories"

    id: Mapped[uuid.UUID] = _id()
    owner_id: Mapped[uuid.UUID] = _fk("users.id")
    source_type: Mapped[str] = mapped_column(String(8))
    url: Mapped[str | None] = mapped_column(Text)
    commit_sha: Mapped[str | None] = mapped_column(String(40))
    has_git_history: Mapped[bool] = mapped_column(Boolean, default=True)
    primary_language: Mapped[str | None] = mapped_column(String(32))
    file_count: Mapped[int] = mapped_column(Integer, default=0)
    loc: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    stage: Mapped[str | None] = mapped_column(String(32))
    progress: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()
    ingested_at: Mapped[datetime | None] = mapped_column(Timestamp)
    branch: Mapped[str | None] = mapped_column(String(255))
    # What built the index. A different chunker or embedding model means a different index.
    pipeline_version: Mapped[str | None] = mapped_column(String(32))
    embedding_model: Mapped[str | None] = mapped_column(String(128))
    embedding_version: Mapped[str | None] = mapped_column(String(32))
    embedding_dim: Mapped[int | None] = mapped_column(Integer)
    # Counts, skipped-file reasons and files that failed to process.
    stats: Mapped[Any | None] = mapped_column(Json)

    @property
    def index_status(self) -> str:
        """current | stale | none. Stale = built by another embedding model or version; needs a reindex."""
        from app.core.config import get_settings

        if self.status not in ("completed", "partially_completed"):
            return "none"
        s = get_settings()
        same = (self.embedding_model, self.embedding_version) == (s.embedding_model, s.embedding_version)
        return "current" if same else "stale"


class RepoFile(Base):
    __tablename__ = "repo_files"

    id: Mapped[uuid.UUID] = _id()
    repo_id: Mapped[uuid.UUID] = _fk("repositories.id")
    path: Mapped[str] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(32))
    loc: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))


class CodeChunk(Base):
    __tablename__ = "code_chunks"

    # Same id as the vector store entry.
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    repo_id: Mapped[uuid.UUID] = _fk("repositories.id")
    file_path: Mapped[str] = mapped_column(Text)
    start_line: Mapped[int] = mapped_column(Integer)
    end_line: Mapped[int] = mapped_column(Integer)
    symbol_name: Mapped[str | None] = mapped_column(Text)
    chunk_type: Mapped[str] = mapped_column(String(16))
    language: Mapped[str | None] = mapped_column(String(32))
    content_hash: Mapped[str] = mapped_column(String(64))
    commit_sha: Mapped[str] = mapped_column(String(40))
    parser_version: Mapped[str] = mapped_column(String(32))
    content: Mapped[str] = mapped_column(Text)


class RepoInsights(Base):
    __tablename__ = "repo_insights"

    repo_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    tech_stack: Mapped[Any | None] = mapped_column(Json)
    commit_stats: Mapped[Any | None] = mapped_column(Json)
    authorship: Mapped[Any | None] = mapped_column(Json)
    fork_info: Mapped[Any | None] = mapped_column(Json)
    originality: Mapped[Any | None] = mapped_column(Json)
    style: Mapped[Any | None] = mapped_column(Json)
    score_c: Mapped[float | None] = mapped_column(Float)
    score_o: Mapped[float | None] = mapped_column(Float)
    score_s: Mapped[float | None] = mapped_column(Float)


class Assessment(Base):
    """A reusable interview about one repository, written by an evaluator and assigned to candidates."""

    __tablename__ = "assessments"

    id: Mapped[uuid.UUID] = _id()
    repo_id: Mapped[uuid.UUID] = _fk("repositories.id")
    evaluator_id: Mapped[uuid.UUID] = _fk("users.id")
    title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft | published | archived
    duration_minutes: Mapped[int] = mapped_column(Integer, default=30)
    question_count: Mapped[int] = mapped_column(Integer, default=8)
    generation_status: Mapped[str] = mapped_column(String(16), default="idle")  # idle | running | done | failed
    generation_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(Timestamp, server_default=func.now(), onupdate=func.now())
    published_at: Mapped[datetime | None] = mapped_column(Timestamp)


class Question(Base):
    __tablename__ = "questions"

    id: Mapped[uuid.UUID] = _id()
    assessment_id: Mapped[uuid.UUID] = _fk("assessments.id")
    position: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    type: Mapped[str] = mapped_column(String(16))
    difficulty: Mapped[str] = mapped_column(String(8))
    rubric: Mapped[Any] = mapped_column(Json)  # list of points a correct answer must contain
    key_identifiers: Mapped[Any] = mapped_column(Json)
    reference_answer: Mapped[str] = mapped_column(Text)
    # Provenance: ids of code_chunks rows (repository, commit, file, lines). The first is the seed chunk.
    evidence_chunk_ids: Mapped[Any] = mapped_column(Json)
    generation: Mapped[Any | None] = mapped_column(Json)  # provider, model, prompt hash
    generated_at: Mapped[datetime] = _created()


class Assignment(Base):
    """One candidate's single attempt at an assessment. Holds the interview session and its timing."""

    __tablename__ = "assignments"
    __table_args__ = (UniqueConstraint("assessment_id", "candidate_id"),)

    id: Mapped[uuid.UUID] = _id()
    assessment_id: Mapped[uuid.UUID] = _fk("assessments.id")
    candidate_id: Mapped[uuid.UUID] = _fk("users.id")
    status: Mapped[str] = mapped_column(String(16), default="assigned")  # assigned | in_progress | completed | expired
    assigned_at: Mapped[datetime] = _created()
    started_at: Mapped[datetime | None] = mapped_column(Timestamp)
    expires_at: Mapped[datetime | None] = mapped_column(Timestamp)  # set by the server at start; the only deadline
    completed_at: Mapped[datetime | None] = mapped_column(Timestamp)
    evaluation_status: Mapped[str] = mapped_column(String(16), default="none")  # none | running | done | failed
    score: Mapped[float | None] = mapped_column(Float)  # mean rubric score over all questions, 0-100
    invite_status: Mapped[str] = mapped_column(String(16), default="none", server_default="none")  # none | sent | failed


class Answer(Base):
    __tablename__ = "answers"
    __table_args__ = (UniqueConstraint("assignment_id", "question_id", name="uq_answers_assignment_question"),)

    id: Mapped[uuid.UUID] = _id()
    assignment_id: Mapped[uuid.UUID] = _fk("assignments.id")
    question_id: Mapped[uuid.UUID] = _fk("questions.id")
    text: Mapped[str] = mapped_column(Text)
    submitted_at: Mapped[datetime] = mapped_column(Timestamp, server_default=func.now())


class Evaluation(Base):
    """The judged result for one answer, with the evidence it was judged against."""

    __tablename__ = "evaluations"

    id: Mapped[uuid.UUID] = _id()
    answer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("answers.id", ondelete="CASCADE"), unique=True
    )
    status: Mapped[str] = mapped_column(String(8))  # done | failed
    error: Mapped[str | None] = mapped_column(Text)
    score: Mapped[float | None] = mapped_column(Float)  # share of rubric points met, 0-100
    summary: Mapped[str | None] = mapped_column(Text)
    rubric_results: Mapped[Any | None] = mapped_column(Json)
    observed: Mapped[Any | None] = mapped_column(Json)  # what the repository shows, each with citations
    candidate_claims: Mapped[Any | None] = mapped_column(Json)  # what the candidate said, checked
    inferences: Mapped[Any | None] = mapped_column(Json)  # the judge's reasoning beyond the evidence
    strengths: Mapped[Any | None] = mapped_column(Json)
    gaps: Mapped[Any | None] = mapped_column(Json)
    evidence_chunk_ids: Mapped[Any | None] = mapped_column(Json)
    provenance: Mapped[Any | None] = mapped_column(Json)  # repository, commit, provider, model, prompt hash
    created_at: Mapped[datetime] = _created()


class Resume(Base):
    """A resume a candidate uploaded. A new upload adds a row; the highest version is the current one."""

    __tablename__ = "resumes"

    id: Mapped[uuid.UUID] = _id()
    candidate_id: Mapped[uuid.UUID] = _fk("users.id")
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(String(120))  # the original file, in upload storage
    text: Mapped[str] = mapped_column(Text)  # what the document says, extracted once at upload
    github_links: Mapped[Any] = mapped_column(Json)  # repository links found in the resume
    version: Mapped[int] = mapped_column(Integer)
    uploaded_at: Mapped[datetime] = _created()


class ResumeComparison(Base):
    """One run of "compare this resume with a job description" (and, optionally, with GitHub projects)."""

    __tablename__ = "resume_comparisons"

    id: Mapped[uuid.UUID] = _id()
    resume_id: Mapped[uuid.UUID] = _fk("resumes.id")
    evaluator_id: Mapped[uuid.UUID] = _fk("users.id")
    jd_title: Mapped[str] = mapped_column(String(160), default="")
    jd_text: Mapped[str] = mapped_column(Text)  # exactly what the resume was compared against
    with_github: Mapped[bool] = mapped_column(Boolean, default=False)
    repo_urls: Mapped[Any] = mapped_column(Json)
    status: Mapped[str] = mapped_column(String(16), default="running")  # running | done | failed
    stage: Mapped[str | None] = mapped_column(String(120))  # what the job is doing right now
    error: Mapped[str | None] = mapped_column(Text)
    jd_score: Mapped[float | None] = mapped_column(Float)  # share of JD requirements the resume meets, 0-100
    github_score: Mapped[float | None] = mapped_column(Float)  # share of resume claims the code backs, 0-100
    result: Mapped[Any | None] = mapped_column(Json)  # tech stack, requirements, claims, implementation, cited code
    provenance: Mapped[Any | None] = mapped_column(Json)  # models, prompt hashes, repository commits
    created_at: Mapped[datetime] = _created()
    completed_at: Mapped[datetime | None] = mapped_column(Timestamp)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[uuid.UUID] = _id()
    assessment_id: Mapped[uuid.UUID | None] = _fk("assessments.id", nullable=True)
    event: Mapped[str] = mapped_column(String(32))
    payload: Mapped[Any | None] = mapped_column(Json)
    model_name: Mapped[str | None] = mapped_column(String(64))
    prompt_hash: Mapped[str | None] = mapped_column(String(64))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = _created()


class LLMCache(Base):
    __tablename__ = "llm_cache"

    prompt_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    model: Mapped[str] = mapped_column(String(64))
    response: Mapped[Any] = mapped_column(Json)
    created_at: Mapped[datetime] = _created()
