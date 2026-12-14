"""Changing the embedding model: stale indexes are detected, refused, and rebuilt in place."""
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import get_settings
from app.db.models import Assessment, CodeChunk, Repository
from app.db.session import SessionLocal
from app.services import embeddings, ingestion, vector_store
from tests.conftest import FakeEmbedder, ingest, login


class NewEmbedder(FakeEmbedder):
    """A different model: another name and another vector size, like CodeBERT (768) vs MiniLM (384)."""

    name, version = "new-embedder", "test-v1"

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [vector[:32] for vector in super().embed(texts)]


def _switch_model(monkeypatch: pytest.MonkeyPatch, embedder: FakeEmbedder) -> None:
    monkeypatch.setattr(get_settings(), "embedding_model", embedder.name)
    monkeypatch.setattr(embeddings, "get_embedder", lambda: embedder)


def _chunk_ids(repo_id: str) -> list[str]:
    with SessionLocal() as db:
        return sorted(db.scalars(select(CodeChunk.id).where(CodeChunk.repo_id == uuid.UUID(repo_id))))


def test_stale_index_is_refused_then_rebuilt_in_place(client: TestClient, make_repo,  # type: ignore[no-untyped-def]
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    headers = login(client)
    repo = ingest(client, headers, make_repo("shop"))
    ids_before, store = _chunk_ids(repo["id"]), vector_store.get_store()
    assert store.tag(uuid.UUID(repo["id"])) == "fake-embedder@test-v1"

    _switch_model(monkeypatch, NewEmbedder())
    stale = client.get(f"/api/repos/{repo['id']}", headers=headers).json()
    assert stale["index_status"] == "stale" and stale["status"] == "completed"  # detected, data untouched
    for call in (client.get(f"/api/repos/{repo['id']}/search", params={"q": "password"}, headers=headers),
                 client.post(f"/api/repos/{repo['id']}/explain", json={"question": "how?"}, headers=headers)):
        assert call.status_code == 409 and "fake-embedder" in call.json()["detail"] and "reindex" in call.json()["detail"]

    assert client.post(f"/api/repos/{repo['id']}/reindex", headers=headers).status_code == 202
    rebuilt = client.get(f"/api/repos/{repo['id']}", headers=headers).json()
    assert (rebuilt["index_status"], rebuilt["embedding_model"], rebuilt["embedding_dim"]) == ("current", "new-embedder", 32)
    assert rebuilt["id"] == repo["id"] and rebuilt["commit_sha"] == repo["commit_sha"]  # provenance kept
    assert rebuilt["owner_id"] == repo["owner_id"] and rebuilt["stats"] == repo["stats"]
    assert _chunk_ids(repo["id"]) == ids_before  # same chunks, same ids; only the vectors changed
    assert store.tag(uuid.UUID(repo["id"])) == "new-embedder@test-v1" and store.count(uuid.UUID(repo["id"])) == len(ids_before)
    top = client.get(f"/api/repos/{repo['id']}/search", params={"q": "credentials protected"}, headers=headers).json()
    assert top and top[0]["found_by"] == ["vector"] and top[0]["chunk_id"] in ids_before


def test_version_change_alone_makes_an_index_stale(client: TestClient, make_repo,  # type: ignore[no-untyped-def]
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    headers = login(client)
    repo = ingest(client, headers, make_repo("shop"))
    monkeypatch.setattr(get_settings(), "embedding_version", "test-v2")
    assert client.get(f"/api/repos/{repo['id']}", headers=headers).json()["index_status"] == "stale"
    # Even if the row were wrong, the collection's own tag is checked on every query.
    newer = FakeEmbedder()
    newer.version = "test-v2"
    monkeypatch.setattr(embeddings, "get_embedder", lambda: newer)
    with SessionLocal() as db:
        row = db.get(Repository, uuid.UUID(repo["id"]))
        with pytest.raises(vector_store.IndexMismatch, match="fake-embedder@test-v1"):
            vector_store.get_store().query(row.id, embeddings.index_tag(newer), newer.embed(["x"])[0], 5, row.commit_sha)


def test_submitting_again_reindexes_instead_of_duplicating(client: TestClient, make_repo,  # type: ignore[no-untyped-def]
                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    path, headers = make_repo("shop"), login(client)
    repo = ingest(client, headers, path)
    _switch_model(monkeypatch, NewEmbedder())
    again = ingest(client, headers, path)
    assert again["id"] == repo["id"] and again["index_status"] == "current" and again["embedding_model"] == "new-embedder"
    assert len(client.get("/api/repos", headers=headers).json()) == 1


def test_failed_reindex_keeps_the_old_index(client: TestClient, make_repo,  # type: ignore[no-untyped-def]
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    headers = login(client)
    repo = ingest(client, headers, make_repo("shop"))

    class Broken(NewEmbedder):
        def embed(self, texts: list[str]) -> list[list[float]]:
            raise embeddings.EmbeddingError("Couldn't load the embedding model new-embedder.")

    _switch_model(monkeypatch, Broken())
    ingestion.run_reindex(uuid.UUID(repo["id"]))
    after = client.get(f"/api/repos/{repo['id']}", headers=headers).json()
    assert after["status"] == "completed" and "Re-embedding failed" in after["error_message"]
    assert after["embedding_model"] == "fake-embedder" and after["index_status"] == "stale"
    store = vector_store.get_store()
    assert store.tag(uuid.UUID(repo["id"])) == "fake-embedder@test-v1" and store.count(uuid.UUID(repo["id"])) > 0


def test_only_owner_or_admin_can_reindex(client: TestClient, make_repo) -> None:  # type: ignore[no-untyped-def]
    asha, ravi, meera = login(client, name="asha"), login(client, name="ravi"), login(client, "evaluator", "meera")
    repo = ingest(client, asha, make_repo("shop"))
    assert client.post(f"/api/repos/{repo['id']}/reindex", headers=ravi).status_code == 404  # cannot even see it
    me = client.get("/api/auth/me", headers=meera).json()
    with SessionLocal() as db:
        db.add(Assessment(repo_id=uuid.UUID(repo["id"]), evaluator_id=uuid.UUID(me["id"]), title="Shop review"))
        db.commit()
    assert client.post(f"/api/repos/{repo['id']}/reindex", headers=meera).status_code == 403  # can see, cannot rebuild
    assert client.post(f"/api/repos/{repo['id']}/reindex", headers=asha).status_code == 202
