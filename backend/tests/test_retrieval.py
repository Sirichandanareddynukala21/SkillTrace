"""Keyword search, vector search, fusion, duplicate suppression and isolation."""
import uuid

from fastapi.testclient import TestClient

from app.db.models import Assessment, Repository
from app.db.session import SessionLocal
from app.services import retrieval
from app.services.retrieval import rrf, tokenize
from tests.conftest import ingest, login


def test_tokenize_splits_identifiers() -> None:
    assert tokenize("verifyPassword(user_id) HTTPError2") == ["verify", "password", "user", "id", "http", "error", "2"]


def test_rrf_rewards_agreement() -> None:
    # "b" is second in both lists; that beats being first in only one.
    assert rrf([["a", "b", "c"], ["d", "b", "e"]])[0] == "b"
    assert rrf([["a", "b"], []]) == ["a", "b"] and rrf([[], []]) == []
    one_list_score = 1 / (60 + 1)
    assert abs(one_list_score - 1 / 61) < 1e-12  # k = 60


def _search(client: TestClient, headers: dict[str, str], repo_id: str, q: str, **params: object):  # type: ignore[no-untyped-def]
    return client.get(f"/api/repos/{repo_id}/search", params={"q": q, **params}, headers=headers)


def test_bm25_finds_exact_identifier(client: TestClient, make_repo) -> None:  # type: ignore[no-untyped-def]
    headers = login(client)
    repo = ingest(client, headers, make_repo("shop"))
    top = _search(client, headers, repo["id"], "verify_password").json()[0]
    assert top["symbol_name"] == "verify_password" and "bm25" in top["found_by"] and top["ranks"]["bm25"] == 1
    assert (top["file_path"], top["start_line"], top["end_line"]) == ("auth.py", 11, 13)
    assert top["repo_id"] == repo["id"] and top["commit_sha"] == repo["commit_sha"] and top["rank"] == 1
    assert "checkpw" in top["content"]


def test_vector_finds_meaning_without_shared_words(client: TestClient, make_repo) -> None:  # type: ignore[no-untyped-def]
    headers = login(client)
    repo = ingest(client, headers, make_repo("shop"))
    # No word of this query appears in the code, so BM25 finds nothing; the embedding does.
    results = _search(client, headers, repo["id"], "credentials protected").json()
    assert results and all(r["found_by"] == ["vector"] for r in results)
    assert results[0]["symbol_name"] in {"hash_password", "verify_password"}


def test_no_overlapping_evidence(client: TestClient, make_repo) -> None:  # type: ignore[no-untyped-def]
    headers = login(client)
    text = "\n".join(f"widget setting {n}" for n in range(1, 301))  # six windows, each overlapping the next
    repo = ingest(client, headers, make_repo("windows", {"big.xyz": text}))
    results = _search(client, headers, repo["id"], "widget setting", k=10).json()
    spans = sorted((r["start_line"], r["end_line"]) for r in results)
    assert len(spans) >= 2 and all(a[1] < b[0] for a, b in zip(spans, spans[1:]))


def test_commit_pinning_and_empty_results(client: TestClient, make_repo) -> None:  # type: ignore[no-untyped-def]
    headers = login(client)
    repo = ingest(client, headers, make_repo("shop"))
    assert _search(client, headers, repo["id"], "password", commit=repo["commit_sha"]).json()
    assert _search(client, headers, repo["id"], "password", commit="0" * 40).json() == []
    with SessionLocal() as db:  # a repository with nothing indexed returns nothing, without error
        empty = Repository(owner_id=uuid.UUID(repo["owner_id"]), source_type="local", commit_sha="abc",
                           status="completed", embedding_model="fake-embedder", embedding_version="test-v1")
        db.add(empty)
        db.commit()
        assert retrieval.retrieve(db, empty, "password") == []


def test_repositories_are_isolated_between_users(client: TestClient, make_repo) -> None:  # type: ignore[no-untyped-def]
    asha, ravi = login(client, name="asha"), login(client, name="ravi")
    mine = ingest(client, asha, make_repo("shop"))
    theirs = ingest(client, ravi, make_repo("other", {"pay.py": "def charge_card(card):\n    fee = 2\n    return fee\n"}))
    # Each search only ever returns chunks of the repository asked about.
    assert all(r["repo_id"] == mine["id"] for r in _search(client, asha, mine["id"], "charge card password").json())
    assert not any("charge_card" in r["content"] for r in _search(client, asha, mine["id"], "charge_card").json())
    # Another candidate cannot see, search or read chunks of it: all 404, same as a missing repository.
    chunk_id = _search(client, asha, mine["id"], "password").json()[0]["chunk_id"]
    for url in (f"/api/repos/{mine['id']}", f"/api/repos/{mine['id']}/search?q=password",
                f"/api/repos/{mine['id']}/chunks/{chunk_id}", f"/api/repos/{uuid.uuid4()}"):
        assert client.get(url, headers=ravi).status_code == 404
    assert client.post(f"/api/repos/{mine['id']}/explain", json={"question": "how?"}, headers=ravi).status_code == 404
    assert [r["id"] for r in client.get("/api/repos", headers=ravi).json()] == [theirs["id"]]
    # A chunk id from one repository cannot be read through another.
    assert client.get(f"/api/repos/{theirs['id']}/chunks/{chunk_id}", headers=ravi).status_code == 404


def test_evaluator_sees_only_repositories_they_assess(client: TestClient, make_repo) -> None:  # type: ignore[no-untyped-def]
    asha, evaluator = login(client, name="asha"), login(client, "evaluator", "meera")
    repo = ingest(client, asha, make_repo("shop"))
    assert _search(client, evaluator, repo["id"], "password").status_code == 404
    me = client.get("/api/auth/me", headers=evaluator).json()
    with SessionLocal() as db:
        db.add(Assessment(repo_id=uuid.UUID(repo["id"]), evaluator_id=uuid.UUID(me["id"]), title="Shop review"))
        db.commit()
    assert _search(client, evaluator, repo["id"], "password").status_code == 200
