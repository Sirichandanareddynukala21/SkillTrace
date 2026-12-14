"""Health of every service the app depends on, each with the fix when it is down."""
import shutil
import time

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import ROOT, get_settings
from app.db.session import get_db
from app.services import embeddings, llm, vector_store

router = APIRouter(tags=["health"])
MIN_FREE_GB = 1.0
DB_DOWN = "The database is not reachable. Start it with: docker compose up -d db"
LLM_CHECK_TTL_S = 30
_llm_cache: tuple[float, dict[str, dict[str, str]]] = (0.0, {})

Status = dict[str, str]


def _status(ok: bool, detail: str) -> Status:
    return {"status": "ok" if ok else "down", "detail": detail}


def _llm_status() -> dict[str, Status]:
    """One row per configured provider. Cached briefly so the health page does not hammer them."""
    global _llm_cache
    checked_at, cached = _llm_cache
    if time.monotonic() - checked_at > LLM_CHECK_TTL_S or not cached:
        cached = {f"llm_{p.name}": _status(*p.check()) for p in llm.get_llm().providers}
        _llm_cache = (time.monotonic(), cached)
    return cached


@router.get("/health")
def health(db: Session = Depends(get_db)) -> dict[str, Status]:
    try:
        db.execute(text("SELECT 1"))
        database = _status(True, "Connected")
    except SQLAlchemyError:
        database = _status(False, DB_DOWN)
    free_gb = shutil.disk_usage(ROOT).free / 1e9
    disk = _status(free_gb >= MIN_FREE_GB, f"{free_gb:.1f} GB free"
                   + ("" if free_gb >= MIN_FREE_GB else ". Free up at least 1 GB of disk space."))
    try:
        vector_store.get_store().heartbeat()
        chroma = _status(True, "Connected" if get_settings().chroma_url else "Embedded store in data/chroma")
    except Exception:  # noqa: BLE001 - any client failure means the store is unusable
        chroma = _status(False, "The vector store is not reachable. Start it with: docker compose up -d chroma")
    embedder = embeddings.get_embedder()
    loaded = getattr(embedder, "ready", True)
    embedding = _status(True, f"{embedder.name} " + ("loaded" if loaded else "loads on first use"))
    return {"db": database, "disk": disk, "chroma": chroma, "embeddings": embedding, **_llm_status()}
