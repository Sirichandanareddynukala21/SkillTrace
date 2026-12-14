"""Re-embed every repository whose vectors are missing or were built by another embedding model.

Run:  make reindex            (backend on the host)
      make docker-reindex     (backend in Docker)
Add --all to rebuild every finished repository, stale or not.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy import select  # noqa: E402

from app.core.logging import setup_logging  # noqa: E402
from app.db.models import Repository  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.services import embeddings, ingestion, vector_store  # noqa: E402


def main() -> int:
    setup_logging()
    target = embeddings.index_tag(embeddings.get_embedder())
    store = vector_store.get_store()
    with SessionLocal() as db:
        repos = list(db.scalars(select(Repository).where(Repository.status.in_(ingestion.DONE))))
        todo = [(r.id, r.url, store.tag(r.id)) for r in repos if "--all" in sys.argv or ingestion.needs_reindex(r)]
    print(f"{len(repos)} finished repositories, {len(todo)} to re-embed with {target}")
    failed = 0
    for repo_id, url, old in todo:
        ingestion.run_reindex(repo_id)
        with SessionLocal() as db:
            repo = db.get(Repository, repo_id)
            ok = repo is not None and store.tag(repo_id) == target
            failed += not ok
            print(f"  {'ok  ' if ok else 'FAIL'} {repo_id} {url}: {old or 'no index'} -> {store.tag(repo_id)} "
                  f"({store.count(repo_id)} vectors, dim {repo.embedding_dim if repo else '?'})"
                  + ("" if ok else f" - {repo.error_message if repo else 'repository vanished'}"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
