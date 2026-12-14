"""Resumes: candidates upload their own; evaluators see them and compare them with a job description
and with the candidate's GitHub projects."""
import uuid
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import log_event
from app.core.security import current_user, require_role
from app.db.models import Resume, ResumeComparison, User
from app.db.session import get_db
from app.schemas.resumes import ComparisonIn, ComparisonOut, DocumentText, ResumeDetail, ResumeOut, ResumeRow
from app.services import documents, ingestion, matching, storage

candidate_only = require_role("candidate")
evaluator = require_role("evaluator", "admin")
router = APIRouter(tags=["resumes"])


async def uploaded_file(request: Request, filename: str = Query(min_length=1, max_length=255),
                        _: User = Depends(current_user)) -> documents.Document:
    """The request body as a checked document. The file is the raw body; its name comes in `?filename=`.

    Reading stops as soon as the size limit is passed, so an oversized upload is never held in memory.
    """
    megabytes = get_settings().max_upload_mb
    too_large = documents.DocumentError(f"This file is larger than {megabytes} MB. Upload a smaller one.")
    if int(request.headers.get("content-length") or 0) > megabytes * 1024 * 1024:
        raise too_large
    data = bytearray()
    async for piece in request.stream():
        data += piece
        if len(data) > megabytes * 1024 * 1024:
            raise too_large
    return documents.read_document(bytes(data), filename, request.headers.get("content-type"))


# --- candidate ---

@router.post("/resumes", response_model=ResumeOut, status_code=201)
def upload_resume(document: documents.Document = Depends(uploaded_file), user: User = Depends(candidate_only),
                  db: Session = Depends(get_db)) -> Resume:
    """A candidate uploads their own resume (PDF or DOCX). Earlier uploads are kept; this one becomes current."""
    key = storage.save("resumes", document.extension, document.data)
    latest = db.scalar(select(func.max(Resume.version)).where(Resume.candidate_id == user.id)) or 0
    resume = Resume(candidate_id=user.id, filename=document.filename, content_type=document.content_type,
                    size_bytes=document.size_bytes, sha256=document.sha256, storage_key=key, text=document.text,
                    github_links=matching.github_links(document.text, *document.links), version=latest + 1)
    db.add(resume)
    try:
        db.commit()
    except Exception:
        storage.delete(key)  # no orphan file when the record could not be saved
        raise
    # Never the filename or the text: both are personal.
    log_event("resume_uploaded", resume_id=resume.id, version=resume.version, size_bytes=document.size_bytes,
              type=document.extension)
    return resume


@router.get("/resumes/mine", response_model=list[ResumeOut])
def my_resumes(user: User = Depends(candidate_only), db: Session = Depends(get_db)) -> list[Resume]:
    """The candidate's own uploads, newest first."""
    return list(db.scalars(select(Resume).where(Resume.candidate_id == user.id).order_by(Resume.version.desc())))


# --- evaluators (the whole evaluator team sees every uploaded resume) ---

def _row(db: Session, resume: Resume, detail: bool = False) -> dict[str, object]:
    candidate = db.get(User, resume.candidate_id)
    history = list(db.scalars(select(ResumeComparison).where(ResumeComparison.resume_id == resume.id)
                              .order_by(ResumeComparison.created_at.desc(), ResumeComparison.id)))
    out: dict[str, object] = {c.name: getattr(resume, c.name) for c in Resume.__table__.columns if c.name != "storage_key"}
    out |= {"candidate_name": candidate.name if candidate else "", "candidate_email": candidate.email if candidate else "",
            "comparisons": len(history), "latest": history[0] if history else None}
    return out | {"history": history} if detail else out


@router.get("/resumes", response_model=list[ResumeRow])
def list_resumes(_: User = Depends(evaluator), db: Session = Depends(get_db)) -> list[dict[str, object]]:
    """Each candidate's current resume, newest upload first."""
    newest = select(Resume.candidate_id, func.max(Resume.version).label("version")).group_by(Resume.candidate_id).subquery()
    current = db.scalars(select(Resume).join(newest, (Resume.candidate_id == newest.c.candidate_id)
                                             & (Resume.version == newest.c.version)).order_by(Resume.uploaded_at.desc()))
    return [_row(db, resume) for resume in current]


def a_resume(resume_id: uuid.UUID, _: User = Depends(evaluator), db: Session = Depends(get_db)) -> Resume:
    resume = db.get(Resume, resume_id)
    if resume is None:
        raise HTTPException(404, "Resume not found.")
    return resume


@router.get("/resumes/{resume_id}", response_model=ResumeDetail)
def get_resume(resume: Resume = Depends(a_resume), db: Session = Depends(get_db)) -> dict[str, object]:
    """The resume with its extracted text and every comparison run on it."""
    return _row(db, resume, detail=True)


@router.get("/resumes/{resume_id}/file")
def download_resume(resume: Resume = Depends(a_resume)) -> Response:
    """The resume exactly as the candidate uploaded it."""
    return Response(storage.read(resume.storage_key), media_type=resume.content_type, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(resume.filename)}", "X-Content-Type-Options": "nosniff"})


@router.post("/documents/text", response_model=DocumentText)
def document_text(document: documents.Document = Depends(uploaded_file), _: User = Depends(evaluator)) -> dict[str, str]:
    """Read the text out of a PDF or DOCX (a job description file). Nothing is stored."""
    return {"filename": document.filename, "text": document.text}


@router.post("/resumes/{resume_id}/comparisons", response_model=ComparisonOut, status_code=202)
def compare(body: ComparisonIn, background: BackgroundTasks, resume: Resume = Depends(a_resume),
            user: User = Depends(evaluator), db: Session = Depends(get_db)) -> ResumeComparison:
    """Compare this resume with a job description and, if asked, with GitHub projects. Runs in the background."""
    urls: list[str] = []
    if body.with_github:
        for url in body.repo_urls:
            source = ingestion.validate_source(url, None)[1]  # same rule as repository ingestion
            if source not in urls:
                urls.append(source)
        if not urls:
            raise HTTPException(422, "Add at least one GitHub project link to compare with, or compare with the "
                                "job description only.")
        if len(urls) > matching.MAX_REPOS:
            raise HTTPException(422, f"Compare with at most {matching.MAX_REPOS} GitHub projects at a time.")
    comparison = ResumeComparison(resume_id=resume.id, evaluator_id=user.id, jd_title=body.jd_title, jd_text=body.jd_text,
                                  with_github=body.with_github, repo_urls=urls, stage="Starting")
    db.add(comparison)
    db.commit()
    background.add_task(matching.run_comparison, comparison.id)
    return comparison


@router.get("/comparisons/{comparison_id}", response_model=ComparisonOut)
def get_comparison(comparison_id: uuid.UUID, _: User = Depends(evaluator), db: Session = Depends(get_db)) -> ResumeComparison:
    comparison = db.get(ResumeComparison, comparison_id)
    if comparison is None:
        raise HTTPException(404, "Comparison not found.")
    return comparison
