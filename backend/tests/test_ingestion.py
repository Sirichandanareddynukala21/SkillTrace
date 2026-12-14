"""Source validation, filtering, limits, cleanup, provenance and idempotency."""
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import get_settings
from app.db.models import CodeChunk, RepoFile
from app.db.session import SessionLocal
from app.services import embeddings, ingestion
from app.services.ingestion import IngestError, validate_source
from tests.conftest import git, ingest, login


@pytest.mark.parametrize("url", [
    "https://github.com/pallets/flask", "https://github.com/pallets/flask.git", "https://GitHub.com/pallets/flask/",
])
def test_valid_urls_are_canonicalised(url: str) -> None:
    assert validate_source(url, None) == ("github", "https://github.com/pallets/flask")


@pytest.mark.parametrize("url", [
    "http://github.com/a/b", "git@github.com:a/b.git", "ssh://git@github.com/a/b", "file:///etc/passwd",
    "https://evil.example.com/a/b", "https://user:pass@github.com/a/b", "https://github.com/a",
    "https://github.com/a/b/tree/main", "https://github.com/a/b?x=1", "https://github.com/../b",
    "https://github.com.evil.com/a/b", "not a url",
])
def test_invalid_urls_are_rejected(url: str) -> None:
    with pytest.raises(IngestError):
        validate_source(url, None)


def test_local_paths_are_confined(make_repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    repo = make_repo("confined")
    assert validate_source(None, str(repo)) == ("local", str(repo))
    for bad in (str(tmp_path), str(repo / ".." / ".." / ".."), "/etc"):
        with pytest.raises(IngestError):
            validate_source(None, bad)
    with pytest.raises(IngestError):
        validate_source("https://github.com/a/b", str(repo))  # both
    with pytest.raises(IngestError):
        validate_source(None, None)  # neither
    monkeypatch.setattr(get_settings(), "allow_local_repos", False)
    with pytest.raises(IngestError, match="switched off"):
        validate_source(None, str(repo))


def test_ingest_filters_secrets_and_generated_files(client: TestClient, make_repo) -> None:  # type: ignore[no-untyped-def]
    path = make_repo("shop")
    repo = ingest(client, login(client), path)
    assert repo["status"] == "completed" and repo["progress"] == 100 and repo["stage"] == "Ready"
    assert repo["commit_sha"] == git(path, "rev-parse", "HEAD") and repo["branch"] == "main"
    assert repo["pipeline_version"] == "ts-1" and repo["embedding_model"] == "fake-embedder"
    assert (repo["embedding_version"], repo["embedding_dim"], repo["index_status"]) == ("test-v1", 64, "current")
    assert repo["primary_language"] in {"python", "javascript"} and repo["ingested_at"]
    skipped = repo["stats"]["skipped"]
    assert skipped == {"secret": 3, "ignored_directory": 1, "generated": 2, "binary": 1}
    with SessionLocal() as db:
        files = {f.path for f in db.scalars(select(RepoFile))}
        chunks = list(db.scalars(select(CodeChunk)))
    assert files == {"auth.py", "web/cart.js", "README.md", "notes.xyz"}
    assert repo["stats"]["chunks"] == len(chunks) > 0
    assert not any("supersecretvalue" in c.content for c in chunks)
    assert all(c.commit_sha == repo["commit_sha"] and c.parser_version == "ts-1" for c in chunks)


def test_same_commit_is_idempotent_and_new_commit_is_new(client: TestClient, make_repo) -> None:  # type: ignore[no-untyped-def]
    path, headers = make_repo("idem"), login(client)
    first = ingest(client, headers, path)
    again = client.post("/api/repos", json={"local_path": str(path)}, headers=headers)
    assert again.status_code == 200 and again.json()["id"] == first["id"]
    with SessionLocal() as db:
        assert len(list(db.scalars(select(CodeChunk)))) == first["stats"]["chunks"]  # nothing indexed twice
    make_repo("idem", {"extra.py": "def extra():\n    a = 1\n    return a\n"})
    second = ingest(client, headers, path)
    assert second["id"] != first["id"] and second["commit_sha"] != first["commit_sha"]
    # Another user submitting the same commit gets their own repository.
    other = ingest(client, login(client, name="ravi"), path)
    assert other["id"] != second["id"] and other["commit_sha"] == second["commit_sha"]


def test_limits(client: TestClient, make_repo, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    headers, settings = login(client), get_settings()
    monkeypatch.setattr(settings, "max_file_kb", 0)
    tiny = ingest(client, headers, make_repo("limit-size"))
    assert tiny["status"] == "failed" and "no source files" in tiny["error_message"]
    monkeypatch.setattr(settings, "max_file_kb", 1024)
    monkeypatch.setattr(settings, "max_files", 2)
    many = ingest(client, headers, make_repo("limit-files"))
    assert many["status"] == "failed" and "limit of 2 files" in many["error_message"]
    monkeypatch.setattr(settings, "max_files", 2000)
    # Time limit: let the clone finish, then make the clock jump past the deadline.
    monkeypatch.setattr(settings, "ingest_timeout_s", 30)
    real_clone, clock = ingestion._workspace, ingestion.time.monotonic

    def slow_clone(repo):  # type: ignore[no-untyped-def]
        monkeypatch.setattr(ingestion.time, "monotonic", lambda: clock() + 60)
        return real_clone(repo)

    monkeypatch.setattr(ingestion, "_workspace", slow_clone)
    slow = ingest(client, headers, make_repo("limit-time"))
    assert slow["status"] == "failed" and "longer than the limit of 30 seconds" in slow["error_message"]


def test_workspace_is_removed_after_success_and_failure(client: TestClient, make_repo,  # type: ignore[no-untyped-def]
                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    clones: list[Path] = []
    real_git = ingestion._git

    def recording_git(*args: str, **kwargs):  # type: ignore[no-untyped-def]
        if args[0] == "clone":
            clones.append(Path(args[-1]))
        return real_git(*args, **kwargs)

    monkeypatch.setattr(ingestion, "_git", recording_git)
    headers = login(client)
    assert ingest(client, headers, make_repo("clean-ok"))["status"] == "completed"
    monkeypatch.setattr(get_settings(), "max_repo_mb", 0)  # fails inside the workspace, after cloning
    failed = ingest(client, headers, make_repo("clean-fail"))
    assert failed["status"] == "failed" and "larger than the limit of 0 MB" in failed["error_message"]
    assert len(clones) == 2 and not any(c.exists() or c.parent.exists() for c in clones)

    # Failing later, once chunks are already saved: the half-built index is removed again.
    monkeypatch.setattr(get_settings(), "max_repo_mb", 100)

    class BrokenEmbedder:
        name, version = "fake-embedder", "test-v1"

        def embed(self, texts: list[str]) -> list[list[float]]:
            raise embeddings.EmbeddingError("Couldn't load the embedding model. Try again.")

    monkeypatch.setattr(embeddings, "get_embedder", lambda: BrokenEmbedder())
    failed = ingest(client, headers, make_repo("clean-embed-fail"))
    assert failed["status"] == "failed" and "embedding model" in failed["error_message"]
    assert len(clones) == 3 and not clones[2].exists()
    with SessionLocal() as db:
        assert not list(db.scalars(select(CodeChunk).where(CodeChunk.repo_id == uuid.UUID(failed["id"]))))
        assert not list(db.scalars(select(RepoFile).where(RepoFile.repo_id == uuid.UUID(failed["id"]))))
    search = client.get(f"/api/repos/{failed['id']}/search", params={"q": "password"}, headers=headers)
    assert search.status_code == 409 and "failed to ingest" in search.json()["detail"]


def test_partial_failure_is_reported(client: TestClient, make_repo) -> None:  # type: ignore[no-untyped-def]
    files = {"ok.py": "def fine():\n    a = 1\n    return a\n", "broken.py": b"\xff\xfe\xfa not utf-8 \xff\n" * 3}
    repo = ingest(client, login(client), make_repo("partial", files))
    assert repo["status"] == "partially_completed"
    assert repo["stats"]["failed_files"] == ["broken.py"] and repo["stats"]["files_indexed"] == 1


def test_empty_and_unreachable_repositories(client: TestClient, make_repo) -> None:  # type: ignore[no-untyped-def]
    headers = login(client)
    only_secrets = ingest(client, headers, make_repo("empty", {".env": "A=1\nB=2\nC=3\n"}))
    assert only_secrets["status"] == "failed" and "no source files" in only_secrets["error_message"]
    bad = client.post("/api/repos", json={"url": "ftp://github.com/a/b"}, headers=headers)
    assert bad.status_code == 422 and "public repository link" in bad.json()["detail"]
    assert client.post("/api/repos", json={"url": "https://github.com/a/b"}).status_code == 401


def test_missing_vector_index_is_reported_and_rebuilt(client: TestClient, make_repo) -> None:  # type: ignore[no-untyped-def]
    from app.services import vector_store

    path, headers = make_repo("lost-index"), login(client)
    first = ingest(client, headers, path)
    vector_store.get_store().delete(uuid.UUID(first["id"]))  # e.g. the vector store volume was wiped
    search = client.get(f"/api/repos/{first['id']}/search", params={"q": "password"}, headers=headers)
    assert search.status_code == 409 and "reindex" in search.json()["detail"]
    rebuilt = ingest(client, headers, path)  # submitting again rebuilds the vectors in place
    assert rebuilt["id"] == first["id"] and rebuilt["status"] == "completed"
    assert client.get(f"/api/repos/{first['id']}/search", params={"q": "password"}, headers=headers).json()
