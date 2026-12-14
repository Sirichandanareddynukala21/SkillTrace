"""Assignments, the candidate's timed interview, and the evaluator's Evidence Desk."""
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import current_user, require_role
from app.db.models import Answer, Assessment, Assignment, CodeChunk, Evaluation, Question, Repository, User
from app.db.session import get_db
from app.schemas.assessments import AnswerIn, AssignmentOut, EvaluationOut, EvidenceDesk, SessionOut
from app.services import email, evaluation, interviews, retrieval

router = APIRouter(tags=["interviews"])
candidate_only = require_role("candidate")
evaluator = require_role("evaluator", "admin")
_NOT_FOUND = HTTPException(404, "Interview not found. Check your assigned interviews.")


def assignment_out(assignment: Assignment, assessment: Assessment, candidate: User | None = None,
                   answered: int | None = None, authenticity: dict[str, float] | None = None,
                   assigned_by: str | None = None) -> dict[str, object]:
    """Shared list shape. Candidate details and scores are only filled in for evaluators."""
    out: dict[str, object] = {
        "id": assignment.id, "assessment_id": assessment.id, "assessment_title": assessment.title,
        "assessment_status": assessment.status, "duration_minutes": assessment.duration_minutes,
        "question_count": assessment.question_count, "status": assignment.status,
        "assigned_at": assignment.assigned_at, "started_at": assignment.started_at,
        "expires_at": assignment.expires_at, "completed_at": assignment.completed_at,
        "seconds_remaining": interviews.seconds_remaining(assignment), "assigned_by": assigned_by,
    }
    if candidate is not None:
        out |= {"candidate_name": candidate.name, "candidate_email": candidate.email, "answered": answered,
                "evaluation_status": assignment.evaluation_status, "score": assignment.score,
                "authenticity": authenticity, "invite_status": assignment.invite_status}
    return out


def invite(db: Session, assignment: Assignment, assessment: Assessment, candidate: User,
           sender: User) -> dict[str, object]:
    """Email the invitation and record whether it went out. The assignment stays whatever happens."""
    problem = email.send_invitation(candidate.email, assessment.title, sender.name, assignment.id)
    assignment.invite_status = "failed" if problem else "sent"
    db.commit()
    out = assignment_out(assignment, assessment, candidate)
    if problem:
        out["invite_error"] = f"Candidate assigned, but the invitation email could not be sent: {problem}."
    return out


def own_assignment(assignment_id: uuid.UUID, user: User = Depends(candidate_only),
                   db: Session = Depends(get_db)) -> Assignment:
    """The candidate's own assignment, or 404 - the same answer as for one that does not exist."""
    assignment = db.get(Assignment, assignment_id)
    if assignment is None or assignment.candidate_id != user.id:
        raise _NOT_FOUND
    return assignment


def assessed_assignment(assignment_id: uuid.UUID, user: User = Depends(evaluator),
                        db: Session = Depends(get_db)) -> tuple[Assignment, Assessment]:
    """An assignment of an assessment this evaluator wrote (admins see all)."""
    assignment = db.get(Assignment, assignment_id)
    assessment = db.get(Assessment, assignment.assessment_id) if assignment else None
    if assignment is None or assessment is None or (user.role != "admin" and assessment.evaluator_id != user.id):
        raise HTTPException(404, "Interview not found. It may belong to another evaluator.")
    return assignment, assessment


@router.get("/assignments", response_model=list[AssignmentOut])
def list_assignments(background: BackgroundTasks, user: User = Depends(current_user),
                     db: Session = Depends(get_db)) -> list[dict[str, object]]:
    """Candidates get their own assignments; evaluators get those of their assessments, with scores."""
    answered = select(func.count()).where(Answer.assignment_id == Assignment.id).scalar_subquery()
    query = (select(Assignment, Assessment, User, answered)
             .join(Assessment, Assessment.id == Assignment.assessment_id)
             .join(User, User.id == Assignment.candidate_id).order_by(Assignment.assigned_at.desc()))
    if user.role == "candidate":
        query = query.where(Assignment.candidate_id == user.id)
    elif user.role == "evaluator":
        query = query.where(Assessment.evaluator_id == user.id)
    rows = db.execute(query).all()
    for assignment, _, _, _ in rows:
        interviews.expire_if_due(db, assignment, background)  # deadlines pass even when nobody is on the page
    if user.role == "candidate":
        senders = {u.id: u.name for u in db.scalars(select(User).where(User.id.in_({a.evaluator_id for _, a, _, _ in rows})))}
        return [assignment_out(assignment, assessment, assigned_by=senders.get(assessment.evaluator_id))
                for assignment, assessment, _, _ in rows]
    authentic = evaluation.authenticity_by_assignment(db, [assignment.id for assignment, _, _, _ in rows])
    return [assignment_out(assignment, assessment, candidate, count, authentic.get(assignment.id))
            for assignment, assessment, candidate, count in rows]


def _session(db: Session, assignment: Assignment) -> dict[str, object]:
    assessment = db.get(Assessment, assignment.assessment_id)
    if assessment is None:
        raise _NOT_FOUND
    questions: list[dict[str, object]] = []
    answers: dict[str, str] = {}
    if assignment.status == "in_progress":  # questions are only visible while the clock is running
        items = list(db.scalars(select(Question).where(Question.assessment_id == assessment.id).order_by(Question.position)))
        seeds = {q.evidence_chunk_ids[0] for q in items if q.evidence_chunk_ids}
        paths = dict(db.execute(select(CodeChunk.id, CodeChunk.file_path).where(CodeChunk.id.in_(seeds))).all())
        questions = [{"id": q.id, "position": q.position, "text": q.text, "type": q.type,
                      "files": [paths[q.evidence_chunk_ids[0]]] if q.evidence_chunk_ids and q.evidence_chunk_ids[0] in paths else []}
                     for q in items]
        answers = {str(a.question_id): a.text for a in db.scalars(select(Answer).where(Answer.assignment_id == assignment.id))}
    return {"assignment_id": assignment.id, "assessment_title": assessment.title,
            "assessment_description": assessment.description, "status": assignment.status,
            "duration_minutes": assessment.duration_minutes, "question_count": assessment.question_count,
            "started_at": assignment.started_at, "expires_at": assignment.expires_at,
            "server_time": interviews.now(), "seconds_remaining": interviews.seconds_remaining(assignment),
            "questions": questions, "answers": answers}


def _refused(error: interviews.InterviewError) -> JSONResponse:
    """Refuse the request with a normal response rather than an exception.

    The refusal may have just closed an expired session, which queues its evaluation as a background
    task - and FastAPI only runs background tasks when the endpoint returns a response.
    """
    return JSONResponse({"detail": error.detail, "code": error.code}, status_code=error.status)


@router.post("/assignments/{assignment_id}/start", response_model=SessionOut)
def start(background: BackgroundTasks, assignment: Assignment = Depends(own_assignment),
          db: Session = Depends(get_db)) -> dict[str, object] | JSONResponse:
    """Start the clock, or resume a running interview with its original deadline."""
    assessment = db.get(Assessment, assignment.assessment_id)
    if assessment is None:
        raise _NOT_FOUND
    try:
        interviews.start(db, assignment, assessment, background)
    except interviews.InterviewError as refused:
        return _refused(refused)
    return _session(db, assignment)


@router.get("/assignments/{assignment_id}/session", response_model=SessionOut)
def session(background: BackgroundTasks, assignment: Assignment = Depends(own_assignment),
            db: Session = Depends(get_db)) -> dict[str, object]:
    """Current state: status, server time, time left, and (while running) questions and saved answers."""
    interviews.expire_if_due(db, assignment, background)
    return _session(db, assignment)


@router.put("/assignments/{assignment_id}/answers/{question_id}", response_model=SessionOut)
def save_answer(question_id: uuid.UUID, body: AnswerIn, background: BackgroundTasks,
                assignment: Assignment = Depends(own_assignment), db: Session = Depends(get_db)) -> dict[str, object] | JSONResponse:
    """Save or replace the answer to one question. Refused once the server-side deadline has passed."""
    try:
        interviews.save_answer(db, assignment, question_id, body.text, background)
    except interviews.InterviewError as refused:
        return _refused(refused)
    return _session(db, assignment)


@router.post("/assignments/{assignment_id}/finish", response_model=SessionOut)
def finish(background: BackgroundTasks, assignment: Assignment = Depends(own_assignment),
           db: Session = Depends(get_db)) -> dict[str, object]:
    """Submit the interview and start evaluation. Calling it again changes nothing."""
    interviews.finish(db, assignment, background)
    return _session(db, assignment)


@router.get("/assignments/{assignment_id}/evidence-desk", response_model=EvidenceDesk)
def evidence_desk(background: BackgroundTasks, found: tuple[Assignment, Assessment] = Depends(assessed_assignment),
                  db: Session = Depends(get_db)) -> dict[str, object]:
    """Each question with the candidate's answer, the evaluation, and the code both were judged against."""
    assignment, assessment = found
    interviews.expire_if_due(db, assignment, background)
    candidate = db.get(User, assignment.candidate_id)
    items = list(db.scalars(select(Question).where(Question.assessment_id == assessment.id).order_by(Question.position)))
    answers = {a.question_id: a for a in db.scalars(select(Answer).where(Answer.assignment_id == assignment.id))}
    evaluations = {e.answer_id: e for e in db.scalars(
        select(Evaluation).where(Evaluation.answer_id.in_([a.id for a in answers.values()])))} if answers else {}
    chunk_ids = [i for q in items for i in q.evidence_chunk_ids or []]
    chunk_ids += [i for e in evaluations.values() for i in e.evidence_chunk_ids or []]
    return {
        "assignment": assignment_out(assignment, assessment, candidate, len(answers),
                                     evaluation.authenticity(c for e in evaluations.values() if e.status == "done"
                                                             for c in e.candidate_claims or [])),
        "repo": db.get(Repository, assessment.repo_id),
        "items": [{"question": q, "answer": answers.get(q.id),
                   "evaluation": evaluations.get(answers[q.id].id) if q.id in answers else None} for q in items],
        "evidence": retrieval.chunks_by_id(db, assessment.repo_id, chunk_ids),
    }


@router.post("/assignments/{assignment_id}/send-invitation", response_model=AssignmentOut)
def send_invitation(found: tuple[Assignment, Assessment] = Depends(assessed_assignment),
                    user: User = Depends(evaluator), db: Session = Depends(get_db)) -> dict[str, object]:
    """Try the invitation email again after it failed. Refused once it has been sent, so nobody gets it twice."""
    assignment, assessment = found
    candidate = db.get(User, assignment.candidate_id)
    if assignment.invite_status == "sent":
        raise HTTPException(409, "The invitation email was already sent.")
    if assignment.status != "assigned" or candidate is None:
        raise HTTPException(409, "This interview has already been started, so no invitation is needed.")
    return invite(db, assignment, assessment, candidate, user)


@router.post("/assignments/{assignment_id}/evaluate", response_model=AssignmentOut, status_code=202)
def evaluate_all(background: BackgroundTasks, found: tuple[Assignment, Assessment] = Depends(assessed_assignment),
                 db: Session = Depends(get_db)) -> dict[str, object]:
    """Run the evaluation again for every answer of a finished interview (for example after an LLM outage)."""
    assignment, assessment = found
    if assignment.status not in ("completed", "expired"):
        raise HTTPException(409, "This interview is not finished yet, so there is nothing to evaluate.")
    if assignment.evaluation_status == "running":
        raise HTTPException(409, "Evaluation is already running. Wait for it to finish.")
    assignment.evaluation_status = "running"
    db.commit()
    background.add_task(evaluation.run_evaluation, assignment.id)
    return assignment_out(assignment, assessment, db.get(User, assignment.candidate_id))


@router.post("/answers/{answer_id}/evaluate", response_model=EvaluationOut)
def evaluate_one(answer_id: uuid.UUID, user: User = Depends(evaluator), db: Session = Depends(get_db)) -> Evaluation:
    """Evaluate one answer again and return the new result."""
    answer = db.get(Answer, answer_id)
    if answer is None:
        raise HTTPException(404, "Answer not found.")
    assignment, _ = assessed_assignment(answer.assignment_id, user, db)
    if assignment.status not in ("completed", "expired"):
        raise HTTPException(409, "This interview is not finished yet, so its answers can't be evaluated.")
    result = evaluation.evaluate_stored_answer(db, answer)
    evaluation.refresh_assignment_score(db, assignment)
    return result


@router.get("/evaluations/{evaluation_id}", response_model=EvaluationOut)
def get_evaluation(evaluation_id: uuid.UUID, user: User = Depends(evaluator), db: Session = Depends(get_db)) -> Evaluation:
    found = db.get(Evaluation, evaluation_id)
    answer = db.get(Answer, found.answer_id) if found else None
    if found is None or answer is None:
        raise HTTPException(404, "Evaluation not found.")
    assessed_assignment(answer.assignment_id, user, db)
    return found

