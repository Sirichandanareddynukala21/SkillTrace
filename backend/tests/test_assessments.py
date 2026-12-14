"""Evaluator side: assessments, grounded question generation, review, publishing and assigning."""
import json
import uuid
from typing import Any

import httpx
from sqlalchemy import select

from app.db.models import AuditLog, Repository
from app.db.session import SessionLocal
from app.services import questions, retrieval
from app.services.questions import PLAN
from tests.conftest import INTERVIEW_REPO, assigned, chat_reply, ingest, login, new_assessment, published_assessment, smart_llm

W = dict[str, Any]


def _generate(w: W, assessment_id: str, **params: Any) -> dict[str, Any]:
    res = w["client"].post(f"/api/assessments/{assessment_id}/generate-questions", params=params, headers=w["evaluator"])
    assert res.status_code == 202, res.text
    return w["client"].get(f"/api/assessments/{assessment_id}", headers=w["evaluator"]).json()


def test_create_retrieve_update(workspace: W) -> None:
    client, headers = workspace["client"], workspace["evaluator"]
    created = new_assessment(workspace)
    assert (created["status"], created["duration_minutes"], created["question_count"]) == ("draft", 30, 8)
    listed = client.get("/api/assessments", headers=headers).json()
    assert [(a["id"], a["questions"], a["assignments"], a["repo"]["commit_sha"]) for a in listed] == [
        (created["id"], 0, 0, workspace["repo"]["commit_sha"])]
    patched = client.patch(f"/api/assessments/{created['id']}", json={"title": "  Shop review  ", "duration_minutes": 45},
                           headers=headers).json()
    assert (patched["title"], patched["duration_minutes"], patched["description"]) == ("Shop review", 45, "About your shop project")


def test_create_validates_input_and_repository(workspace: W, make_repo) -> None:  # type: ignore[no-untyped-def]
    client, headers, repo_id = workspace["client"], workspace["evaluator"], workspace["repo"]["id"]
    base = {"title": "Shop backend", "repo_id": repo_id}
    for bad in ({"title": "ab"}, {"duration_minutes": 0}, {"duration_minutes": 999}, {"question_count": 0},
                {"question_count": 13}, {"repo_id": "not-a-uuid"}):
        res = client.post("/api/assessments", json={**base, **bad}, headers=headers)
        assert res.status_code == 422 and res.json()["detail"], bad
    # A repository the evaluator cannot access looks like one that does not exist.
    other = ingest(client, login(client, "evaluator", "ravi"), make_repo("someone-elses", INTERVIEW_REPO))
    assert client.post("/api/assessments", json={**base, "repo_id": other["id"]}, headers=headers).status_code == 404
    assert client.post("/api/assessments", json={**base, "repo_id": str(uuid.uuid4())}, headers=headers).status_code == 404
    # A repository that is not ready cannot be assessed.
    with SessionLocal() as db:
        pending = Repository(owner_id=uuid.UUID(workspace["repo"]["owner_id"]), source_type="local", status="processing")
        db.add(pending)
        db.commit()
        res = client.post("/api/assessments", json={**base, "repo_id": str(pending.id)}, headers=headers)
    assert res.status_code == 409 and "not ready" in res.json()["detail"]


def test_only_the_owning_evaluator_can_see_or_change_an_assessment(workspace: W) -> None:
    client, candidate, other = workspace["client"], workspace["candidate"], login(workspace["client"], "evaluator", "ravi")
    created = new_assessment(workspace)
    url = f"/api/assessments/{created['id']}"
    body = {"title": "Shop backend", "repo_id": workspace["repo"]["id"]}
    for method, path, payload in (("get", "/api/assessments", None), ("post", "/api/assessments", body), ("get", url, None),
                                  ("patch", url, {"title": "Hacked"}), ("post", f"{url}/generate-questions", None),
                                  ("post", f"{url}/publish", None), ("post", f"{url}/assign", {"candidate_email": "asha@demo.local"})):
        assert client.request(method, path, json=payload, headers=candidate).status_code == 403, (method, path)
        assert client.request(method, path, json=payload).status_code == 401, (method, path)
    for method, path, payload in (("get", url, None), ("patch", url, {"title": "Hacked"}),
                                  ("post", f"{url}/generate-questions", None), ("post", f"{url}/publish", None),
                                  ("post", f"{url}/assign", {"candidate_email": "asha@demo.local"})):
        assert client.request(method, path, json=payload, headers=other).status_code == 404, (method, path)
    assert client.get("/api/assessments", headers=other).json() == []
    assert client.get(url, headers=workspace["evaluator"]).json()["title"] == "Shop backend"


def test_eight_questions_are_generated_from_retrieved_repository_evidence(workspace: W, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    calls: list[str] = []
    real_retrieve = retrieval.retrieve

    def spying_retrieve(db, repo, query, k=5, commit_sha=None):  # type: ignore[no-untyped-def]
        calls.append(query)
        return real_retrieve(db, repo, query, k, commit_sha)

    monkeypatch.setattr(retrieval, "retrieve", spying_retrieve)
    assessment = new_assessment(workspace)
    detail = _generate(workspace, assessment["id"])
    items, evidence, repo = detail["questions"], detail["evidence"], workspace["repo"]
    assert detail["generation_status"] == "done" and detail["generation_error"] is None
    assert [q["position"] for q in items] == list(range(1, 9))
    assert [(q["type"], q["difficulty"]) for q in items] == PLAN  # the plan decides the mix, not the model
    assert {q["type"] for q in items} == {"implementation", "responsibility", "flow", "design", "cross_file"}

    # Phase 2 goes through the existing Phase 1 retrieval: one call per question, about that seed.
    assert len(calls) == 8 and len(workspace["sent"]) == 8
    seeds = [evidence[q["evidence_chunk_ids"][0]] for q in items]
    assert len({s["chunk_id"] for s in seeds}) == 8 and len({s["file_path"] for s in seeds}) >= 3
    assert not any(s["file_path"].startswith("tests/") or s["file_path"].endswith(".md") for s in seeds)

    for question, seed, request in zip(items, seeds, workspace["sent"]):
        # Provenance: every cited chunk is a real chunk of this repository at this commit, with file and lines.
        assert question["evidence_chunk_ids"] and "not-a-real-chunk" not in question["evidence_chunk_ids"]
        for chunk_id in question["evidence_chunk_ids"]:
            chunk = evidence[chunk_id]
            assert chunk["repo_id"] == repo["id"] and chunk["commit_sha"] == repo["commit_sha"]
            assert chunk["file_path"] and chunk["start_line"] <= chunk["end_line"] and chunk["content"]
        # The model was shown that code, and the question names something from it.
        prompt = json.loads(request.content)["messages"][-1]["content"]
        assert f"[chunk {seed['chunk_id']}] {seed['file_path']} lines {seed['start_line']}-{seed['end_line']}" in prompt
        assert seed["content"].splitlines()[0] in prompt
        assert "tests/test_orders.py" not in prompt and "README.md" not in prompt  # context is source code only
        assert question["key_identifiers"] and "invented_identifier" not in question["key_identifiers"]
        assert any(i in question["text"] for i in question["key_identifiers"])
        assert len(question["rubric"]) == 3 and question["reference_answer"]
        assert question["generation"]["provider"] == "gemini" and len(question["generation"]["prompt_hash"]) == 64
    with SessionLocal() as db:
        assert len(list(db.scalars(select(AuditLog).where(AuditLog.event == "question_generated")))) == 8


def test_generation_tops_up_or_replaces(workspace: W) -> None:
    client, headers = workspace["client"], workspace["evaluator"]
    detail = _generate(workspace, new_assessment(workspace, question_count=3)["id"])
    first = [q["evidence_chunk_ids"][0] for q in detail["questions"]]
    assert len(first) == 3
    assert client.delete(f"/api/questions/{detail['questions'][1]['id']}", headers=headers).status_code == 204
    after_delete = client.get(f"/api/assessments/{detail['id']}", headers=headers).json()["questions"]
    assert [q["position"] for q in after_delete] == [1, 2]  # renumbered
    topped = _generate(workspace, detail["id"])["questions"]
    kept = [q["evidence_chunk_ids"][0] for q in after_delete]
    assert len(topped) == 3 and topped[2]["evidence_chunk_ids"][0] not in kept  # not a part already asked about
    replaced = _generate(workspace, detail["id"], replace=True)["questions"]
    assert len(replaced) == 3 and {q["id"] for q in replaced}.isdisjoint(q["id"] for q in topped)


def test_ungrounded_questions_are_rejected_and_outages_reported(workspace: W, mock_llm) -> None:  # type: ignore[no-untyped-def]
    replies = {"n": 0}

    def sometimes_ungrounded(request: httpx.Request) -> httpx.Response:
        replies["n"] += 1
        if replies["n"] == 1:  # a question about nothing in the evidence
            return chat_reply({"question": "What is your favourite web framework and why?", "type": "implementation",
                               "difficulty": "easy", "key_identifiers": ["django"], "reference_answer": "x",
                               "rubric": ["a", "b"], "evidence_chunk_ids": []})
        return smart_llm(request)

    mock_llm(sometimes_ungrounded)
    detail = _generate(workspace, new_assessment(workspace, question_count=2)["id"])
    assert len(detail["questions"]) == 2 and replies["n"] == 3  # the rejected one cost an extra seed, nothing saved
    assert not any("framework" in q["text"] for q in detail["questions"])

    mock_llm(lambda request: httpx.Response(503))
    failed = _generate(workspace, new_assessment(workspace)["id"])
    assert failed["generation_status"] == "failed" and failed["questions"] == []
    assert "No AI model is available" in failed["generation_error"]
    publish = workspace["client"].post(f"/api/assessments/{failed['id']}/publish", headers=workspace["evaluator"])
    assert publish.status_code == 409 and "no questions" in publish.json()["detail"]


def test_a_repository_with_nothing_to_ask_about(workspace: W, make_repo) -> None:  # type: ignore[no-untyped-def]
    client, headers = workspace["client"], workspace["evaluator"]
    tiny = ingest(client, headers, make_repo("tiny", {"a.py": "def f():\n    x = 1\n    return x\n"}))
    detail = _generate(workspace, new_assessment(workspace, repo_id=tiny["id"])["id"])
    assert detail["generation_status"] == "failed" and "long enough to ask about" in detail["generation_error"]


def test_review_edit_remove_and_regenerate(workspace: W) -> None:
    client, headers = workspace["client"], workspace["evaluator"]
    detail = _generate(workspace, new_assessment(workspace, question_count=3)["id"])
    question = detail["questions"][0]
    url = f"/api/questions/{question['id']}"
    edited = client.patch(url, json={"text": "Walk me through hash_password in your own words.",
                                     "rubric": ["Mentions the length check", "  ", "Mentions the salt"]}, headers=headers).json()
    assert edited["text"].startswith("Walk me through") and edited["rubric"] == ["Mentions the length check", "Mentions the salt"]
    assert edited["evidence_chunk_ids"] == question["evidence_chunk_ids"]  # editing words never changes the evidence
    assert client.patch(url, json={"text": "short"}, headers=headers).status_code == 422
    assert client.patch(url, json={"rubric": ["  "]}, headers=headers).status_code == 422

    regenerated = client.post(f"{url}/regenerate", headers=headers).json()
    assert regenerated["id"] == question["id"] and regenerated["position"] == 1 and regenerated["type"] == question["type"]
    used_before = {q["evidence_chunk_ids"][0] for q in detail["questions"]}
    assert regenerated["evidence_chunk_ids"][0] not in used_before

    other, candidate = login(client, "evaluator", "ravi"), workspace["candidate"]
    for method, path in (("patch", url), ("delete", url), ("post", f"{url}/regenerate")):
        assert client.request(method, path, json={"text": "A long enough question?"}, headers=other).status_code == 404
        assert client.request(method, path, json={"text": "A long enough question?"}, headers=candidate).status_code == 403
    assert client.patch(f"/api/questions/{uuid.uuid4()}", json={"text": "A long enough question?"}, headers=headers).status_code == 404


def test_publish_checks_and_locks_the_assessment(workspace: W, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    client, headers = workspace["client"], workspace["evaluator"]
    assessment = new_assessment(workspace, question_count=3)
    url = f"/api/assessments/{assessment['id']}"
    empty = client.post(f"{url}/publish", headers=headers)
    assert empty.status_code == 409 and "no questions" in empty.json()["detail"]
    detail = _generate(workspace, assessment["id"])
    client.delete(f"/api/questions/{detail['questions'][0]['id']}", headers=headers)

    from app.core.config import get_settings
    with monkeypatch.context() as patch:  # a stale index blocks publishing
        patch.setattr(get_settings(), "embedding_version", "something-newer")
        stale = client.post(f"{url}/publish", headers=headers)
        assert stale.status_code == 409 and "stale" in stale.json()["detail"]

    published = client.post(f"{url}/publish", headers=headers).json()
    assert published["status"] == "published" and published["published_at"] and published["question_count"] == 2
    question_id = detail["questions"][1]["id"]
    for method, path, body in (("patch", url, {"title": "Changed"}), ("post", f"{url}/generate-questions", None),
                               ("post", f"{url}/publish", None), ("patch", f"/api/questions/{question_id}", {"text": "A long enough question?"}),
                               ("delete", f"/api/questions/{question_id}", None), ("post", f"/api/questions/{question_id}/regenerate", None)):
        locked = client.request(method, path, json=body, headers=headers)
        assert locked.status_code == 409 and "can no longer be changed" in locked.json()["detail"], (method, path)


def test_assigning_candidates(workspace: W) -> None:
    client, headers = workspace["client"], workspace["evaluator"]
    draft = new_assessment(workspace)
    not_yet = client.post(f"/api/assessments/{draft['id']}/assign", json={"candidate_email": "asha@demo.local"}, headers=headers)
    assert not_yet.status_code == 409 and "Publish" in not_yet.json()["detail"]

    assessment = published_assessment(workspace, question_count=2)
    url = f"/api/assessments/{assessment['id']}/assign"
    assert client.post(url, json={"candidate_email": "nobody@demo.local"}, headers=headers).status_code == 404
    assert client.post(url, json={"candidate_email": "meera@demo.local"}, headers=headers).status_code == 404  # not a candidate
    assignment = assigned(workspace, assessment["id"], " Asha@Demo.local ")
    assert (assignment["status"], assignment["candidate_email"], assignment["assessment_title"]) == ("assigned", "asha@demo.local", "Shop backend")
    assert client.post(url, json={"candidate_email": "asha@demo.local"}, headers=headers).status_code == 409

    # The candidate sees it; another candidate does not; the evaluator's list carries the candidate.
    ravi = login(client, "candidate", "ravi")
    mine = client.get("/api/assignments", headers=workspace["candidate"]).json()
    assert [a["id"] for a in mine] == [assignment["id"]] and mine[0]["candidate_email"] is None and mine[0]["score"] is None
    assert client.get("/api/assignments", headers=ravi).json() == []
    assert [a["candidate_name"] for a in client.get("/api/assignments", headers=headers).json()] == ["asha"]
    assert client.get("/api/assignments", headers=login(client, "evaluator", "other")).json() == []

    archived = client.post(f"/api/assessments/{assessment['id']}/archive", headers=headers).json()
    assert archived["status"] == "archived"
    assert client.post(url, json={"candidate_email": "ravi@demo.local"}, headers=headers).status_code == 409


def test_seed_selection_prefers_source_and_spreads_over_files(workspace: W) -> None:
    with SessionLocal() as db:
        seeds = questions.seed_chunks(db, db.get(Repository, uuid.UUID(workspace["repo"]["id"])))
    assert len(seeds) == 10 and all(not s.file_path.startswith("tests/") for s in seeds)
    assert questions._source_path("src/app/billing.py") and questions._source_path("web/cart.js")
    for not_source in ("setup.py", "tests/test_x.py", "docs/conf.py", "src/conftest.py", "web/cart.test.js", "alembic/env.py"):
        assert not questions._source_path(not_source), not_source
    assert len({s.file_path for s in seeds[:4]}) == 4  # one from each file before any file gets a second
    assert all(s.end_line - s.start_line + 1 >= 6 for s in seeds)
