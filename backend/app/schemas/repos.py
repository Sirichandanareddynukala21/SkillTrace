"""Request and response models for repositories, search and explanation."""
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.llm import Claim


class RepoIn(BaseModel):
    url: str | None = None
    local_path: str | None = None  # development and tests only; see ALLOW_LOCAL_REPOS


class RepoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    owner_id: uuid.UUID
    source_type: str
    url: str | None
    commit_sha: str | None
    branch: str | None
    status: str  # pending | processing | completed | partially_completed | failed
    stage: str | None
    progress: int
    error_message: str | None
    file_count: int
    loc: int
    primary_language: str | None
    pipeline_version: str | None
    embedding_model: str | None
    embedding_version: str | None
    embedding_dim: int | None
    index_status: str  # current | stale (needs a reindex) | none (not indexed yet)
    stats: dict[str, Any] | None
    created_at: datetime
    ingested_at: datetime | None


class EvidenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    chunk_id: str
    repo_id: uuid.UUID
    commit_sha: str
    file_path: str
    start_line: int
    end_line: int
    symbol_name: str | None
    chunk_type: str
    language: str | None
    content: str
    rank: int
    found_by: list[str]
    ranks: dict[str, int]


class ExplainIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    k: int = Field(default=5, ge=1, le=10)


class LLMInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    provider: str
    model: str
    fallback_used: bool
    latency_ms: int
    usage: dict[str, int] | None


class ExplainOut(BaseModel):
    request_id: str
    repo_id: uuid.UUID
    commit_sha: str | None
    answer: str
    insufficient_evidence: bool
    claims: list[Claim]
    evidence: list[EvidenceOut]
    dropped_citations: int
    llm: LLMInfo | None
