"""Request and response models for resumes and their comparisons."""
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ResumeOut(BaseModel):
    """Resume metadata. No storage path: the original is fetched through the API."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    version: int
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    github_links: list[str]
    uploaded_at: datetime


class ComparisonSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    resume_id: uuid.UUID
    jd_title: str
    with_github: bool
    repo_urls: list[str]
    status: str  # running | done | failed
    stage: str | None
    error: str | None
    jd_score: float | None
    github_score: float | None
    created_at: datetime
    completed_at: datetime | None


class ComparisonOut(ComparisonSummary):
    jd_text: str
    result: dict[str, Any] | None
    provenance: dict[str, Any] | None


class ResumeRow(ResumeOut):
    """A candidate's current resume, as the evaluators' table shows it."""

    candidate_name: str
    candidate_email: str
    comparisons: int
    latest: ComparisonSummary | None


class ResumeDetail(ResumeRow):
    text: str
    history: list[ComparisonSummary]  # newest first


class ComparisonIn(BaseModel):
    jd_title: str = Field(default="", max_length=160)
    jd_text: str = Field(max_length=100_000)
    with_github: bool = False
    repo_urls: list[str] = Field(default=[], max_length=10)

    @field_validator("jd_title", "jd_text")
    @classmethod
    def _trim(cls, value: str) -> str:
        return value.strip()

    @field_validator("jd_text")
    @classmethod
    def _enough(cls, value: str) -> str:
        if len(value) < 30:
            raise ValueError("Paste the job description (at least a few lines), or upload its file.")
        return value


class DocumentText(BaseModel):
    filename: str
    text: str
