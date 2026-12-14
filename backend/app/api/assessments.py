"""Evaluator side: assessments, generated questions and their review, publishing, assigning."""
import uuid
from collections.abc import Sequence
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.api.interviews import invite
from app.api.repos import authorized_repo
from app.core.security import require_role
from app.db.models import Assessment, Assignment, Question, Repository, User
from app.db.session import get_db
from app.schemas.assessments import (
    AssessmentDetail, AssessmentIn, AssessmentOut, AssessmentPatch, AssessmentRow, AssignIn, AssignmentOut,
    QuestionOut, QuestionPatch,
)
from app.services import ingestion, questions, retrieval

evaluator = require_role("evaluator", "admin")
router = APIRouter(tags=["assessments"])
_NOT_FOUND = HTTPException(404, "Assessment not found. It may have been removed, or it belongs to another evaluator.")


def own_assessment(assessment_id: uuid.UUID, user: User = Depends(evaluator),
                   db: Session = Depends(get_db)) -> Assessment:
    """The assessment, if this evaluator wrote it (admins see all). Otherwise 404."""
    assessment = db.get(Assessment, assessment_id)
    if assessment is None or (user.role != "admin" and assessment.evaluator_id != user.id):
        raise _NOT_FOUND
    return assessment


def draft_assessment(assessment: Assessment = Depends(own_assessment)) -> Assessment:
    if assessment.status != "draft":
        raise HTTPException(409, f"This assessment is {assessment.status}, so it can no longer be changed. "
                            "Create a new assessment to make changes.")
    return assessment


def own_question(question_id: uuid.UUID, user: User = Depends(evaluator),
                 db: Session = Depends(get_db)) -> tuple[Question, Assessment]:
    """A question of a draft assessment this evaluator wrote."""
    question = db.get(Question, question_id)
    if question is None:
        raise HTTPException(404, "Question not found.")
    return question, draft_assessment(own_assessment(question.assessment_id, user, db))


def _detail(db: Session, assessment: Assessment) -> dict[str, object]:
    items = list(db.scalars(select(Question).where(Question.assessment_id == assessment.id).order_by(Question.position)))
    evidence = retrieval.chunks_by_id(db, assessment.repo_id, (i for q in items for i in q.evidence_chunk_ids or []))
    return {**AssessmentOut.model_validate(assessment).model_dump(), "repo": db.get(Repository, assessment.repo_id),
            "questions": items, "evidence": evidence}


@router.post("/assessments", response_model=AssessmentOut, status_code=201)
def create(body: AssessmentIn, user: User = Depends(evaluator), db: Session = Depends(get_db)) -> Assessment:
    """Create a draft assessment on a repository this evaluator can access and that is ready."""
    repo = authorized_repo(body.repo_id, user, db)
    if repo.status not in ingestion.DONE or repo.index_status != "current":
        raise HTTPException(409, "This repository is not ready yet. Wait for ingestion to finish (or rebuild its "
                            "index if it is stale), then create the assessment.")
    assessment = Assessment(repo_id=repo.id, evaluator_id=user.id, title=body.title, description=body.description,
                            duration_minutes=body.duration_minutes, question_count=body.question_count)
    db.add(assessment)
    db.commit()
    return assessment


@router.get("/assessments", response_model=list[AssessmentRow])
def list_assessments(user: User = Depends(evaluator), db: Session = Depends(get_db)) -> Sequence[dict[str, object]]:
    question_count = select(func.count()).where(Question.assessment_id == Assessment.id).scalar_subquery()
    assignment_count = select(func.count()).where(Assignment.assessment_id == Assessment.id).scalar_subquery()
    query = (select(Assessment, Repository, question_count, assignment_count)
             .outerjoin(Repository, Repository.id == Assessment.repo_id).order_by(Assessment.created_at.desc()))
    if user.role != "admin":
        query = query.where(Assessment.evaluator_id == user.id)
    return [{**AssessmentOut.model_validate(a).model_dump(), "repo": repo, "questions": n_questions,
             "assignments": n_assignments} for a, repo, n_questions, n_assignments in db.execute(query)]


@router.get("/assessments/{assessment_id}", response_model=AssessmentDetail)
def detail(assessment: Assessment = Depends(own_assessment), db: Session = Depends(get_db)) -> dict[str, object]:
    """The assessment with its questions, rubrics and the code each question is grounded in."""
    return _detail(db, assessment)


@router.patch("/assessments/{assessment_id}", response_model=AssessmentOut)
def update(body: AssessmentPatch, assessment: Assessment = Depends(draft_assessment),
           db: Session = Depends(get_db)) -> Assessment:
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(assessment, field, value.strip() if isinstance(value, str) else value)
    db.commit()
    return assessment


@router.post("/assessments/{assessment_id}/generate-questions", response_model=AssessmentOut, status_code=202)
def generate(background: BackgroundTasks, replace: bool = False, assessment: Assessment = Depends(draft_assessment),
             db: Session = Depends(get_db)) -> Assessment:
    """Start writing questions in the background, up to the assessment's question count.

    `replace=true` discards the current questions first; otherwise only the missing ones are written.
    """
    if assessment.generation_status == "running":
        raise HTTPException(409, "Questions are already being generated. Wait for that to finish.")
    if replace:
        db.execute(delete(Question).where(Question.assessment_id == assessment.id))
    assessment.generation_status, assessment.generation_error = "running", None
    db.commit()
    background.add_task(questions.generate_for_assessment, assessment.id)
    return assessment


@router.patch("/questions/{question_id}", response_model=QuestionOut)
def edit_question(body: QuestionPatch, found: tuple[Question, Assessment] = Depends(own_question),
                  db: Session = Depends(get_db)) -> Question:
    """Edit the wording or the rubric. The evidence the question is grounded in stays as it is."""
    question, _ = found
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(question, field, value.strip() if isinstance(value, str) else value)
    db.commit()
    return question


@router.delete("/questions/{question_id}", status_code=204)
def remove_question(found: tuple[Question, Assessment] = Depends(own_question),
                    db: Session = Depends(get_db)) -> Response:
    question, assessment = found
    db.delete(question)
    db.flush()
    remaining = db.scalars(select(Question).where(Question.assessment_id == assessment.id).order_by(Question.position))
    for position, item in enumerate(remaining, 1):
        item.position = position
    db.commit()
    return Response(status_code=204)


@router.post("/questions/{question_id}/regenerate", response_model=QuestionOut)
def regenerate_question(found: tuple[Question, Assessment] = Depends(own_question),
                        db: Session = Depends(get_db)) -> Question:
    """Replace one question with a new one of the same type, grounded in a different part of the code."""
    question, assessment = found
    return questions.regenerate(db, assessment, question)


@router.post("/assessments/{assessment_id}/publish", response_model=AssessmentOut)
def publish(assessment: Assessment = Depends(draft_assessment), db: Session = Depends(get_db)) -> Assessment:
    """Open the assessment for assignment. Checks the repository, the questions and their evidence first."""
    repo = db.get(Repository, assessment.repo_id)
    items = list(db.scalars(select(Question).where(Question.assessment_id == assessment.id)))
    known = retrieval.chunks_by_id(db, assessment.repo_id, (i for q in items for i in q.evidence_chunk_ids or []))
    problems = []
    if repo is None or repo.status not in ingestion.DONE:
        problems.append("its repository is not ready")
    elif repo.index_status != "current":
        problems.append("its repository's search index is stale (rebuild it first)")
    if assessment.generation_status == "running":
        problems.append("questions are still being generated")
    if not items:
        problems.append("it has no questions (generate them first)")
    ungrounded = [q.position for q in items if not [i for i in q.evidence_chunk_ids or [] if i in known]]
    if ungrounded:
        problems.append(f"question {', '.join(map(str, ungrounded))} has no repository evidence")
    unscored = [q.position for q in items if not q.rubric]
    if unscored:
        problems.append(f"question {', '.join(map(str, unscored))} has no rubric")
    if problems:
        raise HTTPException(409, f"This assessment can't be published yet: {'; '.join(problems)}.")
    assessment.status, assessment.published_at = "published", datetime.now(timezone.utc)
    assessment.question_count = len(items)  # what candidates will actually get
    db.commit()
    return assessment


@router.post("/assessments/{assessment_id}/archive", response_model=AssessmentOut)
def archive(assessment: Assessment = Depends(own_assessment), db: Session = Depends(get_db)) -> Assessment:
    """Close the assessment: no new assignments and no new starts. Finished interviews stay available."""
    assessment.status = "archived"
    db.commit()
    return assessment


@router.post("/assessments/{assessment_id}/assign", response_model=AssignmentOut, status_code=201)
def assign(body: AssignIn, assessment: Assessment = Depends(own_assessment), user: User = Depends(evaluator),
           db: Session = Depends(get_db)) -> dict[str, object]:
    """Give a registered candidate access to a published assessment, then email them the invitation.

    The assignment is saved first and stays even if the email fails; the response then says so.
    """
    if assessment.status != "published":
        raise HTTPException(409, "Publish this assessment before assigning it." if assessment.status == "draft"
                            else "This assessment is archived and can't be assigned.")
    candidate = db.scalar(select(User).where(User.email == body.candidate_email, User.role == "candidate"))
    if candidate is None:
        raise HTTPException(404, "No candidate account uses that email. Ask the candidate to register first, "
                            "then assign again.")
    if db.scalar(select(Assignment.id).where(Assignment.assessment_id == assessment.id,
                                             Assignment.candidate_id == candidate.id)):
        raise HTTPException(409, "This candidate is already assigned to this assessment.")
    assignment = Assignment(assessment_id=assessment.id, candidate_id=candidate.id)
    db.add(assignment)
    db.commit()
    return invite(db, assignment, assessment, candidate, user)
