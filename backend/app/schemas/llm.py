"""Structures the LLM must return. Every LLM reply is validated against one of these."""
from typing import Literal

from pydantic import BaseModel, Field


class Citation(BaseModel):
    file_path: str
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)


class Claim(BaseModel):
    text: str
    # observed = the cited lines show it; inferred = the model's reasoning beyond the code
    kind: Literal["observed", "inferred"]
    citations: list[Citation] = []


class Explanation(BaseModel):
    answer: str
    insufficient_evidence: bool = False
    claims: list[Claim] = []


QuestionType = Literal["implementation", "responsibility", "flow", "design", "cross_file"]
Difficulty = Literal["easy", "medium", "hard"]


class QuestionDraft(BaseModel):
    question: str = Field(min_length=10)
    type: QuestionType
    difficulty: Difficulty
    key_identifiers: list[str]
    reference_answer: str
    rubric: list[str] = Field(min_length=2, max_length=5)
    evidence_chunk_ids: list[str] = []


class RubricResult(BaseModel):
    point: int = Field(ge=1)  # 1-based index into the question's rubric
    verdict: Literal["met", "partial", "missed", "contradicted"]
    candidate_said: str = ""  # the words of the answer this verdict rests on
    citations: list[Citation] = []
    note: str = ""


class ObservedFact(BaseModel):
    text: str
    citations: list[Citation] = []


class CandidateClaim(BaseModel):
    claim: str
    status: Literal["supported", "contradicted", "unverified"]
    citations: list[Citation] = []


class Judgement(BaseModel):
    """Keeps three things apart: what the repository shows, what the candidate said, what the judge infers."""

    summary: str
    rubric: list[RubricResult]
    observed: list[ObservedFact] = []
    candidate_claims: list[CandidateClaim] = []
    inferences: list[str] = []
    strengths: list[str] = []
    gaps: list[str] = []


# --- Resume comparison ---

class TechItem(BaseModel):
    name: str
    in_jd: bool = False
    in_resume: bool = False
    resume_quote: str = ""  # the words of the resume that mention it


class RequirementMatch(BaseModel):
    requirement: str
    status: Literal["matched", "partial", "missing"]
    resume_quote: str = ""  # the words of the resume this verdict rests on
    explanation: str = ""


class ResumeClaim(BaseModel):
    claim: str  # something the resume says the candidate built or did, checkable against code
    resume_quote: str = ""


class JDMatch(BaseModel):
    """The job description against the resume. Nothing here comes from a repository."""

    summary: str
    tech_stack: list[TechItem] = []
    requirements: list[RequirementMatch] = []
    claims: list[ResumeClaim] = []


class TechEvidence(BaseModel):
    name: str
    found: bool = False
    citations: list[Citation] = []


class ClaimCheck(BaseModel):
    claim: int = Field(ge=1)  # 1-based index into the claims that were asked about
    status: Literal["supported", "contradicted", "unverified"]
    citations: list[Citation] = []
    note: str = ""


class ImplementationDetail(BaseModel):
    topic: str  # e.g. Architecture, Framework, Database, API, AI/ML, Infrastructure
    detail: str
    citations: list[Citation] = []


class RepoCheck(BaseModel):
    """One repository against the resume's technologies and claims."""

    summary: str
    tech: list[TechEvidence] = []
    claims: list[ClaimCheck] = []
    implementation: list[ImplementationDetail] = []
