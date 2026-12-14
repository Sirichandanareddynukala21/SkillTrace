"""End to end: ingest a repository, retrieve evidence, send it to the LLM, validate the cited answer."""
import json
import uuid
from typing import Any

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db.models import AuditLog, Repository
from app.db.session import SessionLocal
from tests.conftest import chat_reply, ingest, login

QUESTION = "How does verify_password check a password?"
GOOD = {
    "answer": "verify_password encodes the input and compares it with bcrypt.checkpw.",
    "insufficient_evidence": False,
    "claims": [
        {"text": "It calls bcrypt.checkpw on the encoded input.", "kind": "observed",
         "citations": [{"file_path": "auth.py", "start_line": 12, "end_line": 13}]},
        {"text": "Hashes are probably stored in a users table.", "kind": "inferred", "citations": []},
    ],
}


def _prompt(request: httpx.Request) -> str:
    return json.loads(request.content)["messages"][-1]["content"]


def _explain(client: TestClient, headers: dict[str, str], repo_id: str, question: str = QUESTION) -> Any:
    return client.post(f"/api/repos/{repo_id}/explain", json={"question": question}, headers=headers)


def test_retrieved_code_reaches_the_llm_and_citations_are_valid(client: TestClient, make_repo, mock_llm) -> None:  # type: ignore[no-untyped-def]
    headers = login(client)
    repo = ingest(client, headers, make_repo("shop"))
    sent = mock_llm(lambda request: chat_reply(GOOD, "gemini-test-001"))
    res = _explain(client, headers, repo["id"])
    assert res.status_code == 200, res.text
    body = res.json()

    # 1. Relevant chunks were retrieved, each with full provenance.
    top = body["evidence"][0]
    assert top["symbol_name"] == "verify_password" and top["file_path"] == "auth.py"
    assert all(e["repo_id"] == repo["id"] and e["commit_sha"] == repo["commit_sha"] for e in body["evidence"])

    # 2. Exactly that evidence was put into the one request sent to the model.
    assert len(sent) == 1 and sent[0].url.host == "gemini.test"
    prompt = _prompt(sent[0])
    assert QUESTION in prompt
    for e in body["evidence"]:
        assert f"[chunk {e['chunk_id']}] {e['file_path']} lines {e['start_line']}-{e['end_line']}" in prompt
        assert all(line in prompt for line in e["content"].splitlines())
    assert "13:     return bcrypt.checkpw(candidate, hashed)" in prompt  # numbered so the model can cite lines
    assert "supersecretvalue" not in prompt  # excluded files never reach the model

    # 3. The answer carries valid file and line citations, and says who produced it.
    assert body["answer"] == GOOD["answer"] and body["insufficient_evidence"] is False
    assert body["claims"][0] == GOOD["claims"][0] and body["claims"][1]["kind"] == "inferred"
    assert body["dropped_citations"] == 0 and body["commit_sha"] == repo["commit_sha"]
    assert body["llm"] == body["llm"] | {"provider": "gemini", "model": "gemini-test-001", "fallback_used": False}

    # 4. The call is on the audit trail with the chunk ids that supported it.
    with SessionLocal() as db:
        entry = db.scalars(select(AuditLog).where(AuditLog.event == "rag_explain")).one()
    assert entry.payload["chunk_ids"] == [e["chunk_id"] for e in body["evidence"]]
    assert entry.payload["request_id"] == body["request_id"] and entry.model_name == "gemini-test-001"
    assert len(entry.prompt_hash) == 64


def test_fabricated_citations_are_dropped(client: TestClient, make_repo, mock_llm) -> None:  # type: ignore[no-untyped-def]
    headers = login(client)
    repo = ingest(client, headers, make_repo("shop"))
    invented = {"answer": "It uses a vault.", "insufficient_evidence": False, "claims": [
        {"text": "Passwords go to vault.py.", "kind": "observed",
         "citations": [{"file_path": "vault.py", "start_line": 1, "end_line": 9}]},
        {"text": "It checks on line 500.", "kind": "observed",
         "citations": [{"file_path": "auth.py", "start_line": 500, "end_line": 510},
                       {"file_path": "auth.py", "start_line": 11, "end_line": 13}]},
    ]}
    mock_llm(lambda request: chat_reply(invented))
    body = _explain(client, headers, repo["id"]).json()
    assert body["dropped_citations"] == 2
    assert body["claims"][0]["citations"] == [] and body["claims"][0]["kind"] == "inferred"  # no longer "observed"
    assert body["claims"][1]["citations"] == [{"file_path": "auth.py", "start_line": 11, "end_line": 13}]


def test_insufficient_evidence_is_reported(client: TestClient, make_repo, mock_llm) -> None:  # type: ignore[no-untyped-def]
    headers = login(client)
    repo = ingest(client, headers, make_repo("shop"))
    sent = mock_llm(lambda request: chat_reply(
        {"answer": "The snippets do not show any payment code.", "insufficient_evidence": True, "claims": []}))
    body = _explain(client, headers, repo["id"], "How are refunds paid out?").json()
    assert body["insufficient_evidence"] is True and body["claims"] == []
    assert 'set "insufficient_evidence" to true' in _prompt(sent[0])  # the instruction is in the prompt
    assert "not the whole repository" in _prompt(sent[0]) and "Never invent" in _prompt(sent[0])


def test_nothing_indexed_means_no_llm_call(client: TestClient, mock_llm) -> None:  # type: ignore[no-untyped-def]
    headers = login(client)
    me = client.get("/api/auth/me", headers=headers).json()
    with SessionLocal() as db:
        empty = Repository(owner_id=uuid.UUID(me["id"]), source_type="local", commit_sha="abc",
                           status="completed", embedding_model="fake-embedder", embedding_version="test-v1")
        db.add(empty)
        db.commit()
        repo_id = str(empty.id)
    sent = mock_llm(lambda request: chat_reply(GOOD))
    body = _explain(client, headers, repo_id).json()
    assert body["insufficient_evidence"] is True and body["llm"] is None and body["evidence"] == [] and sent == []


def test_fallback_and_outage_through_the_api(client: TestClient, make_repo, mock_llm) -> None:  # type: ignore[no-untyped-def]
    headers = login(client)
    repo = ingest(client, headers, make_repo("shop"))
    mock_llm(lambda r: httpx.Response(503) if r.url.host == "gemini.test" else chat_reply(GOOD, "llama-test"))
    body = _explain(client, headers, repo["id"]).json()
    assert body["llm"]["provider"] == "ollama" and body["llm"]["fallback_used"] is True
    assert body["claims"][0]["citations"]  # the fallback's answer goes through the same validation

    mock_llm(lambda r: httpx.Response(503))
    down = _explain(client, headers, repo["id"])
    assert down.status_code == 503 and down.json()["code"] == "llm_unavailable"
    assert "No AI model is available" in down.json()["detail"] and "Traceback" not in down.text

    mock_llm(lambda r: httpx.Response(401))
    rejected = _explain(client, headers, repo["id"])
    assert rejected.status_code == 502 and "GEMINI_API_KEY" in rejected.json()["detail"]

    mock_llm(lambda r: chat_reply("not json at all"))
    assert _explain(client, headers, repo["id"]).json()["code"] == "llm_invalid_output"
