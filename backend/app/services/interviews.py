"""Interview sessions. The server clock is the only authority on time."""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import BackgroundTasks
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.logging import log_event
from app.db.models import Answer, Assessment, Assignment, Question
from app.services import evaluation

MAX_ANSWER_CHARS = 5000


class InterviewError(AppError):
    status = 409
    code = "interview_state"


def now() -> datetime:
    """Server time. A function so tests can move the clock."""
    return datetime.now(timezone.utc)


def seconds_remaining(assignment: Assignment) -> int:
    if assignment.status != "in_progress" or assignment.expires_at is None:
        return 0
    return max(0, int((assignment.expires_at - now()).total_seconds()))


def _close(db: Session, assignment: Assignment, status: str, at: datetime, background: BackgroundTasks) -> None:
    assignment.status, assignment.completed_at, assignment.evaluation_status = status, at, "running"
    db.commit()
    log_event("interview_closed", assignment_id=assignment.id, status=status)
    background.add_task(evaluation.run_evaluation, assignment.id)


def expire_if_due(db: Session, assignment: Assignment, background: BackgroundTasks) -> bool:
    """Close a session whose deadline has passed. Whatever was saved in time is evaluated."""
    if assignment.status == "in_progress" and assignment.expires_at and now() >= assignment.expires_at:
        _close(db, assignment, "expired", assignment.expires_at, background)
        return True
    return False


def start(db: Session, assignment: Assignment, assessment: Assessment, background: BackgroundTasks) -> None:
    """Begin the interview, or resume it if it is already running."""
    if expire_if_due(db, assignment, background) or assignment.status in ("completed", "expired"):
        raise InterviewError("This interview is already finished. It cannot be started again.")
    if assignment.status == "in_progress":
        return  # a refresh or a second tab: carry on with the same deadline
    if assessment.status != "published":
        raise InterviewError("This assessment is no longer open. Ask your evaluator.")
    assignment.status, assignment.started_at = "in_progress", now()
    assignment.expires_at = assignment.started_at + timedelta(minutes=assessment.duration_minutes)
    db.commit()
    log_event("interview_started", assignment_id=assignment.id, expires_at=assignment.expires_at)


def save_answer(db: Session, assignment: Assignment, question_id: uuid.UUID, text: str,
                background: BackgroundTasks) -> None:
    """Save or replace the answer to one question of this assignment's assessment, if time allows."""
    if expire_if_due(db, assignment, background):
        raise InterviewError("Time is up. Your saved answers were submitted; this one arrived too late.")
    if assignment.status != "in_progress":
        raise InterviewError("This interview is not in progress, so answers can no longer be changed."
                             if assignment.status != "assigned" else "Start the interview before answering.")
    question = db.get(Question, question_id)
    if question is None or question.assessment_id != assignment.assessment_id:
        raise AppError("That question is not part of this interview.")
    text = text.strip()
    if len(text) > MAX_ANSWER_CHARS:
        raise AppError(f"Answers can be at most {MAX_ANSWER_CHARS:,} characters. Shorten yours and save again.")
    answer = db.scalar(select(Answer).where(Answer.assignment_id == assignment.id, Answer.question_id == question_id))
    if not text:  # clearing the box means "not answered"
        db.execute(delete(Answer).where(Answer.assignment_id == assignment.id, Answer.question_id == question_id))
    elif answer:
        answer.text, answer.submitted_at = text, now()
    else:
        db.add(Answer(assignment_id=assignment.id, question_id=question_id, text=text, submitted_at=now()))
    db.commit()


def finish(db: Session, assignment: Assignment, background: BackgroundTasks) -> None:
    """Submit the interview. Finishing twice is harmless: the second call changes nothing."""
    if assignment.status in ("completed", "expired") or expire_if_due(db, assignment, background):
        return
    if assignment.status != "in_progress":
        raise InterviewError("Start the interview before finishing it.")
    _close(db, assignment, "completed", now(), background)
