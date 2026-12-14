"""Repositories: submit for ingestion, check status, search the code, ask for a grounded explanation."""
import uuid
from collections.abc import Sequence

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import current_user
from app.db.models import Assessment, CodeChunk, Repository, User
from app.db.session import get_db
from app.schemas.repos import EvidenceOut, ExplainIn, ExplainOut, RepoIn, RepoOut
from app.services import ingestion, rag, retrieval
from app.services.chunker import CHUNKER_VERSION

router = APIRouter(prefix="/repos", tags=["repos"])
_NOT_FOUND = HTTPException(404, "Repository not found. Check the link, or ask its owner for access.")


def _involved(user: User):  # type: ignore[no-untyped-def]
    """Repositories this user may see: their own, or ones they wrote an assessment on.

    A candidate assigned to an assessment does NOT get its repository: the evidence is the answer key.
    """
    assessed = select(Assessment.repo_id).where(Assessment.evaluator_id == user.id)
    return or_(Repository.owner_id == user.id, Repository.id.in_(assessed))


def authorized_repo(repo_id: uuid.UUID, user: User = Depends(current_user),
                    db: Session = Depends(get_db)) -> Repository:
    """The repository, or 404 - the same answer whether it is missing or belongs to someone else."""
    query = select(Repository).where(Repository.id == repo_id)
    if user.role != "admin":
        query = query.where(_involved(user))
    repo = db.scalar(query)
    if repo is None:
        raise _NOT_FOUND
    return repo


def ready_repo(repo: Repository = Depends(authorized_repo)) -> Repository:
    if repo.status not in ingestion.DONE:
        raise HTTPException(409, "This repository is not ready yet. Wait until ingestion finishes, then try again."
                            if repo.status != "failed" else
                            f"This repository failed to ingest: {repo.error_message} Submit it again.")
    if repo.index_status == "stale":
        raise HTTPException(409, f"This repository's search index was built with {repo.embedding_model}, but the "
                            f"server now uses {get_settings().embedding_model}. Rebuild it with: "
                            f"POST /api/repos/{repo.id}/reindex (or make reindex).")
    return repo


@router.post("", response_model=RepoOut, status_code=202)
def submit(body: RepoIn, background: BackgroundTasks, response: Response,
           user: User = Depends(current_user), db: Session = Depends(get_db)) -> Repository:
    """Start ingestion. Submitting the same commit again returns the existing repository (200)."""
    source_type, source = ingestion.validate_source(body.url, body.local_path)
    sha, branch = ingestion.resolve_head(source_type, source)
    existing = ingestion.find_existing(db, user.id, source, sha)
    if existing:
        response.status_code = 200
        if ingestion.needs_reindex(existing):  # same code, but vectors are stale or gone: rebuild them in place
            background.add_task(ingestion.run_reindex, existing.id)
        return existing
    repo = Repository(owner_id=user.id, source_type=source_type, url=source, commit_sha=sha, branch=branch,
                      pipeline_version=CHUNKER_VERSION)
    db.add(repo)
    db.commit()
    background.add_task(ingestion.run_ingestion, repo.id)
    return repo


@router.get("", response_model=list[RepoOut])
def list_repos(user: User = Depends(current_user), db: Session = Depends(get_db)) -> Sequence[Repository]:
    query = select(Repository).order_by(Repository.created_at.desc())
    if user.role != "admin":
        query = query.where(_involved(user))
    return db.scalars(query).all()


@router.get("/{repo_id}", response_model=RepoOut)
def status(repo: Repository = Depends(authorized_repo)) -> Repository:
    return repo


@router.post("/{repo_id}/reindex", response_model=RepoOut, status_code=202)
def reindex(background: BackgroundTasks, repo: Repository = Depends(authorized_repo),
            user: User = Depends(current_user)) -> Repository:
    """Re-embed this repository's stored chunks with the current embedding model. Owner or admin only."""
    if user.role != "admin" and repo.owner_id != user.id:
        raise HTTPException(403, "Only the repository's owner or an admin can rebuild its index.")
    if repo.status not in ingestion.DONE:
        raise HTTPException(409, "Only a repository that finished ingesting can be reindexed.")
    background.add_task(ingestion.run_reindex, repo.id)
    return repo


@router.get("/{repo_id}/search", response_model=list[EvidenceOut])
def search(q: str = Query(min_length=2, max_length=300), k: int = Query(5, ge=1, le=20),
           commit: str | None = None, repo: Repository = Depends(ready_repo),
           db: Session = Depends(get_db)) -> list[retrieval.Evidence]:
    """Hybrid search. `commit` pins the version; a commit other than the indexed one returns nothing."""
    return retrieval.retrieve(db, repo, q, k, commit)


@router.get("/{repo_id}/chunks/{chunk_id}", response_model=EvidenceOut)
def chunk(chunk_id: str, repo: Repository = Depends(ready_repo), db: Session = Depends(get_db)) -> retrieval.Evidence:
    row = db.scalar(select(CodeChunk).where(CodeChunk.id == chunk_id, CodeChunk.repo_id == repo.id))
    if row is None:
        raise HTTPException(404, "That piece of code is not part of this repository.")
    return retrieval.as_evidence(row)


@router.post("/{repo_id}/explain", response_model=ExplainOut)
def explain(body: ExplainIn, repo: Repository = Depends(ready_repo), db: Session = Depends(get_db)) -> dict[str, object]:
    """Grounded answer to a question about this repository, with file and line citations."""
    answer = rag.explain(db, repo, body.question, body.k)
    return {"request_id": answer.request_id, "repo_id": repo.id, "commit_sha": repo.commit_sha,
            **answer.explanation.model_dump(), "evidence": answer.evidence,
            "dropped_citations": answer.dropped_citations, "llm": answer.llm}
