"""Request and response models for assessments, questions, assignments, interviews and evaluations."""
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.repos import EvidenceOut

Title = Field(min_length=3, max_length=160)
Duration = Field(ge=5, le=180)
Count = Field(ge=1, le=12)


class AssessmentIn(BaseModel):
    title: str = Title
    description: str = Field(default="", max_length=2000)
    repo_id: uuid.UUID
    duration_minutes: int = Field(default=30, ge=5, le=180)
    question_count: int = Field(default=8, ge=1, le=12)

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError("Give the assessment a title of at least 3 characters.")
        return value


class AssessmentPatch(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    duration_minutes: int | None = Field(default=None, ge=5, le=180)
    question_count: int | None = Field(default=None, ge=1, le=12)


class QuestionOut(BaseModel):
    """A question as the evaluator sees it: with rubric, reference answer and evidence."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    position: int
    text: str
    type: str
    difficulty: str
    rubric: list[str]
    key_identifiers: list[str]
    reference_answer: str
    evidence_chunk_ids: list[str]
    generation: dict[str, Any] | None
    generated_at: datetime


class QuestionPatch(BaseModel):
    text: str | None = Field(default=None, min_length=10, max_length=1000)
    rubric: list[str] | None = Field(default=None, min_length=1, max_length=6)

    @field_validator("rubric")
    @classmethod
    def _rubric(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        points = [point.strip() for point in value if point.strip()]
        if not points:
            raise ValueError("A rubric needs at least one point.")
        return points


class RepoRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    url: str | None
    commit_sha: str | None
    status: str
    index_status: str


class AssessmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    description: str
    repo_id: uuid.UUID
    status: str
    duration_minutes: int
    question_count: int
    generation_status: str
    generation_error: str | None
    created_at: datetime
    updated_at: datetime
    published_at: datetime | None


class AssessmentRow(AssessmentOut):
    questions: int
    assignments: int
    repo: RepoRef | None


class AssessmentDetail(AssessmentOut):
    repo: RepoRef | None
    questions: list[QuestionOut]
    evidence: dict[str, EvidenceOut]  # every chunk the questions cite, by chunk id


class AssignIn(BaseModel):
    candidate_email: str

    @field_validator("candidate_email")
    @classmethod
    def _email(cls, value: str) -> str:
        return value.strip().lower()


class AssignmentOut(BaseModel):
    """An assignment in a list. Evaluators also get the candidate and the score."""

    id: uuid.UUID
    assessment_id: uuid.UUID
    assessment_title: str
    assessment_status: str
    duration_minutes: int
    question_count: int
    status: str  # assigned | in_progress | completed | expired
    assigned_at: datetime
    started_at: datetime | None
    expires_at: datetime | None
    completed_at: datetime | None
    seconds_remaining: int
    candidate_name: str | None = None
    candidate_email: str | None = None
    evaluation_status: str | None = None
    score: float | None = None
    answered: int | None = None
    authenticity: dict[str, float] | None = None  # score + supported/unverified/contradicted counts; evaluators only
    assigned_by: str | None = None  # the evaluator who sent it
    invite_status: str | None = None  # none | sent | failed; evaluators only
    invite_error: str | None = None  # set on the response to assigning or re-sending, when the email failed


class CandidateQuestion(BaseModel):
    """A question as the candidate sees it: no rubric, no reference answer, no code."""

    id: uuid.UUID
    position: int
    text: str
    type: str
    files: list[str]


class SessionOut(BaseModel):
    assignment_id: uuid.UUID
    assessment_title: str
    assessment_description: str
    status: str
    duration_minutes: int
    question_count: int
    started_at: datetime | None
    expires_at: datetime | None
    server_time: datetime
    seconds_remaining: int
    questions: list[CandidateQuestion]  # empty until the interview starts and after it ends
    answers: dict[str, str]  # question id -> saved text


class AnswerIn(BaseModel):
    text: str = Field(max_length=20000)


class AnswerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    question_id: uuid.UUID
    text: str
    submitted_at: datetime


class EvaluationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    answer_id: uuid.UUID
    status: Literal["done", "failed"]
    error: str | None
    score: float | None
    summary: str | None
    rubric_results: list[dict[str, Any]] | None
    observed: list[dict[str, Any]] | None
    candidate_claims: list[dict[str, Any]] | None
    inferences: list[str] | None
    strengths: list[str] | None
    gaps: list[str] | None
    evidence_chunk_ids: list[str] | None
    provenance: dict[str, Any] | None
    created_at: datetime


class DeskItem(BaseModel):
    question: QuestionOut
    answer: AnswerOut | None
    evaluation: EvaluationOut | None


class EvidenceDesk(BaseModel):
    """Everything needed to trace question -> evidence -> answer -> evaluation for one interview."""

    assignment: AssignmentOut
    repo: RepoRef | None
    items: list[DeskItem]
    evidence: dict[str, EvidenceOut]
