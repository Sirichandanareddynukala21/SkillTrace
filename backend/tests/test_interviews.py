"""Candidate side: the timed interview. Then evaluation and the Evidence Desk."""
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest

from app.schemas.llm import RubricResult
from app.services import evaluation, interviews, retrieval
from tests.conftest import assigned, login, published_assessment

W = dict[str, Any]
GOOD = "It checks the length first and then hashes the password with bcrypt and a fresh salt."


def _setup(w: W, **overrides: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    assessment = published_assessment(w, **{"question_count": 3, **overrides})
    return assessment, assigned(w, assessment["id"])


def _url(assignment: dict[str, Any], suffix: str) -> str:
    return f"/api/assignments/{assignment['id']}/{suffix}"


def _clock(monkeypatch: pytest.MonkeyPatch, **ahead: float) -> None:
    moment = datetime.now(timezone.utc) + timedelta(**ahead)
    monkeypatch.setattr(interviews, "now", lambda: moment)


def test_questions_appear_only_after_start_and_hide_the_answer_key(workspace: W) -> None:
    client, candidate = workspace["client"], workspace["candidate"]
    assessment, assignment = _setup(workspace)
    before = client.get(_url(assignment, "session"), headers=candidate).json()
    assert before["status"] == "assigned" and before["questions"] == [] and before["seconds_remaining"] == 0

    session = client.post(_url(assignment, "start"), headers=candidate).json()
    assert session["status"] == "in_progress" and len(session["questions"]) == 3 and session["answers"] == {}
    assert 29 * 60 < session["seconds_remaining"] <= 30 * 60
    started, expires = datetime.fromisoformat(session["started_at"]), datetime.fromisoformat(session["expires_at"])
    assert expires - started == timedelta(minutes=30)  # the deadline is set by the server, from the assessment
    for shown, full in zip(session["questions"], assessment["questions"]):
        assert set(shown) == {"id", "position", "text", "type", "files"}  # no rubric, reference answer or code
        assert shown["text"] == full["text"] and shown["files"] == [assessment["evidence"][full["evidence_chunk_ids"][0]]["file_path"]]
    leaked = json.dumps(session)
    assert "rubric" not in leaked and "reference_answer" not in leaked and "bcrypt.hashpw" not in leaked


def test_answers_are_saved_replaced_and_survive_a_refresh(workspace: W) -> None:
    client, candidate = workspace["client"], workspace["candidate"]
    _, assignment = _setup(workspace)
    session = client.post(_url(assignment, "start"), headers=candidate).json()
    q1, q2 = session["questions"][0]["id"], session["questions"][1]["id"]
    assert client.put(_url(assignment, f"answers/{q1}"), json={"text": "first draft"}, headers=candidate).status_code == 200
    client.put(_url(assignment, f"answers/{q1}"), json={"text": f"  {GOOD}  "}, headers=candidate)
    client.put(_url(assignment, f"answers/{q2}"), json={"text": "to be cleared"}, headers=candidate)
    client.put(_url(assignment, f"answers/{q2}"), json={"text": "   "}, headers=candidate)  # cleared = not answered

    # A refresh, or pressing Start again, resumes the same session with the same deadline.
    resumed = client.post(_url(assignment, "start"), headers=candidate).json()
    reloaded = client.get(_url(assignment, "session"), headers=candidate).json()
    assert resumed["expires_at"] == reloaded["expires_at"] == session["expires_at"]
    assert reloaded["answers"] == {q1: GOOD} and reloaded["status"] == "in_progress"

    too_long = client.put(_url(assignment, f"answers/{q1}"), json={"text": "x" * 5001}, headers=candidate)
    assert too_long.status_code == 400 and "5,000 characters" in too_long.json()["detail"]


def test_answers_cannot_cross_sessions_assessments_or_candidates(workspace: W) -> None:
    client, candidate = workspace["client"], workspace["candidate"]
    _, assignment = _setup(workspace)
    other_assessment = published_assessment(workspace, title="Another one", question_count=2)
    foreign_question = other_assessment["questions"][0]["id"]
    not_started = client.put(_url(assignment, f"answers/{foreign_question}"), json={"text": "x"}, headers=candidate)
    assert not_started.status_code == 409 and "Start the interview" in not_started.json()["detail"]
    assert client.post(_url(assignment, "finish"), headers=candidate).status_code == 409  # cannot finish before starting

    session = client.post(_url(assignment, "start"), headers=candidate).json()
    question = session["questions"][0]["id"]
    wrong = client.put(_url(assignment, f"answers/{foreign_question}"), json={"text": "x"}, headers=candidate)
    assert wrong.status_code == 400 and "not part of this interview" in wrong.json()["detail"]
    assert client.put(_url(assignment, f"answers/{uuid.uuid4()}"), json={"text": "x"}, headers=candidate).status_code == 400

    ravi, evaluator = login(client, "candidate", "ravi"), workspace["evaluator"]
    for method, suffix in (("get", "session"), ("post", "start"), ("put", f"answers/{question}"), ("post", "finish")):
        assert client.request(method, _url(assignment, suffix), json={"text": "x"}, headers=ravi).status_code == 404
        assert client.request(method, _url(assignment, suffix), json={"text": "x"}, headers=evaluator).status_code == 403
        assert client.request(method, _url(assignment, suffix), json={"text": "x"}).status_code == 401
    assert client.get(_url(assignment, "session"), headers=candidate).json()["answers"] == {}  # nothing got through


def test_the_server_clock_ends_the_session(workspace: W, monkeypatch: pytest.MonkeyPatch) -> None:
    client, candidate = workspace["client"], workspace["candidate"]
    _, assignment = _setup(workspace, duration_minutes=10)
    session = client.post(_url(assignment, "start"), headers=candidate).json()
    q1, q2 = session["questions"][0]["id"], session["questions"][1]["id"]

    _clock(monkeypatch, minutes=9, seconds=50)
    in_time = client.put(_url(assignment, f"answers/{q1}"), json={"text": GOOD}, headers=candidate)
    assert in_time.status_code == 200 and in_time.json()["seconds_remaining"] <= 10

    _clock(monkeypatch, minutes=10, seconds=1)
    judged_before = len(workspace["sent"])
    late = client.put(_url(assignment, f"answers/{q2}"), json={"text": "too late"}, headers=candidate)
    assert late.status_code == 409 and "Time is up" in late.json()["detail"]
    after = client.get(_url(assignment, "session"), headers=candidate).json()
    assert after["status"] == "expired" and after["questions"] == [] and after["seconds_remaining"] == 0
    assert client.post(_url(assignment, "start"), headers=candidate).status_code == 409  # no second attempt
    # What was saved in time was submitted and evaluated; the late answer was not stored.
    assert len(workspace["sent"]) == judged_before + 1
    desk = client.get(_url(assignment, "evidence-desk"), headers=workspace["evaluator"]).json()
    assert [bool(i["answer"]) for i in desk["items"]] == [True, False, False]
    assert desk["assignment"]["status"] == "expired" and desk["assignment"]["evaluation_status"] == "done"


def test_an_unattended_session_expires_when_anyone_looks(workspace: W, monkeypatch: pytest.MonkeyPatch) -> None:
    client, candidate = workspace["client"], workspace["candidate"]
    _, assignment = _setup(workspace, duration_minutes=5)
    client.post(_url(assignment, "start"), headers=candidate)
    _clock(monkeypatch, hours=2)
    listed = client.get("/api/assignments", headers=workspace["evaluator"]).json()[0]
    assert listed["status"] == "expired" and listed["seconds_remaining"] == 0
    assert datetime.fromisoformat(listed["completed_at"]) == datetime.fromisoformat(listed["expires_at"])


def test_finish_is_safe_to_repeat_and_closes_the_session(workspace: W) -> None:
    client, candidate = workspace["client"], workspace["candidate"]
    _, assignment = _setup(workspace)
    session = client.post(_url(assignment, "start"), headers=candidate).json()
    q1 = session["questions"][0]["id"]
    client.put(_url(assignment, f"answers/{q1}"), json={"text": GOOD}, headers=candidate)
    before = len(workspace["sent"])
    first = client.post(_url(assignment, "finish"), headers=candidate)
    assert first.status_code == 200 and first.json()["status"] == "completed" and first.json()["questions"] == []
    assert len(workspace["sent"]) == before + 1  # one answer, one evaluation call
    again = client.post(_url(assignment, "finish"), headers=candidate)
    assert again.status_code == 200 and again.json()["status"] == "completed"
    assert len(workspace["sent"]) == before + 1  # the second finish evaluated nothing again
    closed = client.put(_url(assignment, f"answers/{q1}"), json={"text": "changed my mind"}, headers=candidate)
    assert closed.status_code == 409 and "no longer be changed" in closed.json()["detail"]
    assert client.post(_url(assignment, "start"), headers=candidate).status_code == 409
    mine = client.get("/api/assignments", headers=candidate).json()[0]
    assert mine["status"] == "completed" and mine["score"] is None  # candidates do not see scores


def _finished(w: W, monkeypatch: pytest.MonkeyPatch | None = None) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    client, candidate = w["client"], w["candidate"]
    assessment, assignment = _setup(w)
    session = client.post(_url(assignment, "start"), headers=candidate).json()
    client.put(_url(assignment, f"answers/{session['questions'][0]['id']}"), json={"text": GOOD}, headers=candidate)
    client.put(_url(assignment, f"answers/{session['questions'][1]['id']}"), json={"text": "No idea."}, headers=candidate)
    client.post(_url(assignment, "finish"), headers=candidate)
    return assessment, assignment, client.get(_url(assignment, "evidence-desk"), headers=w["evaluator"]).json()


def test_evaluation_uses_question_answer_rubric_and_repository_evidence(workspace: W, monkeypatch: pytest.MonkeyPatch) -> None:
    queries: list[str] = []
    real_retrieve = retrieval.retrieve
    monkeypatch.setattr(retrieval, "retrieve", lambda db, repo, query, k=5, commit_sha=None: (
        queries.append(query), real_retrieve(db, repo, query, k, commit_sha))[1])
    assessment, assignment, desk = _finished(workspace)
    question = assessment["questions"][0]
    item = desk["items"][0]
    result = item["evaluation"]

    # The judge was shown all four inputs, and the answer was run through the existing retrieval.
    prompt = json.loads(workspace["sent"][-2].content)["messages"][-1]["content"]
    seed = assessment["evidence"][question["evidence_chunk_ids"][0]]
    assert f"QUESTION: {question['text']}" in prompt and f"ANSWER: {GOOD}" in prompt
    assert all(f"{n}. {point}" in prompt for n, point in enumerate(question["rubric"], 1))
    assert f"[chunk {seed['chunk_id']}] {seed['file_path']} lines" in prompt and seed["content"].splitlines()[0] in prompt
    assert GOOD in queries and "No idea." in queries

    # Rubric verdicts are checked: a quote the candidate never wrote earns nothing.
    verdicts = [(r["point"], r["verdict"]) for r in result["rubric_results"]]
    assert verdicts == [(1, "met"), (2, "partial"), (3, "missed")]
    assert result["rubric_results"][0]["candidate_said"] == "It checks the length"
    assert "No matching statement" in result["rubric_results"][2]["note"] and result["rubric_results"][2]["candidate_said"] == ""
    assert result["score"] == 50.0  # (1 + 0.5 + 0) / 3, computed from the rubric, not supplied by the model

    # Observed / claimed / inferred are kept apart, and only cited facts count as observed.
    assert [o["text"] for o in result["observed"]] == ["The function validates its input first."]
    assert "Passwords are stored in a vault." in result["inferences"]  # no valid citation: demoted to inference
    assert [(c["claim"], c["status"]) for c in result["candidate_claims"]] == [
        ("It checks the length", "supported"), ("It uses md5.", "unverified")]
    cited = result["rubric_results"][0]["citations"] + result["observed"][0]["citations"]
    assert all(c["file_path"] == seed["file_path"] for c in cited)  # the invented ghost.py citation is gone

    # Provenance: repository, commit, and each chunk with file and lines.
    provenance, repo = result["provenance"], workspace["repo"]
    assert (provenance["repo_id"], provenance["commit_sha"], provenance["provider"]) == (repo["id"], repo["commit_sha"], "gemini")
    assert len(provenance["prompt_hash"]) == 64 and provenance["chunks"][0]["chunk_id"] == seed["chunk_id"]
    assert all({"chunk_id", "file_path", "start_line", "end_line"} <= set(c) for c in provenance["chunks"])
    assert result["evidence_chunk_ids"] == [c["chunk_id"] for c in provenance["chunks"]]
    assert all(chunk_id in desk["evidence"] and desk["evidence"][chunk_id]["content"] for chunk_id in result["evidence_chunk_ids"])


def test_evidence_desk_traces_question_answer_evaluation(workspace: W) -> None:
    assessment, assignment, desk = _finished(workspace)
    assert (desk["repo"]["id"], desk["repo"]["commit_sha"]) == (workspace["repo"]["id"], workspace["repo"]["commit_sha"])
    assert [i["question"]["id"] for i in desk["items"]] == [q["id"] for q in assessment["questions"]]
    assert [i["answer"]["text"] if i["answer"] else None for i in desk["items"]] == [GOOD, "No idea.", None]
    assert desk["items"][2]["evaluation"] is None  # unanswered: nothing to evaluate, scores 0
    assert desk["items"][0]["question"]["rubric"] and desk["items"][0]["question"]["reference_answer"]
    summary = desk["assignment"]
    assert (summary["candidate_email"], summary["answered"], summary["evaluation_status"]) == ("asha@demo.local", 2, "done")
    scores = [i["evaluation"]["score"] for i in desk["items"][:2]]
    assert summary["score"] == round((scores[0] + scores[1] + 0) / 3, 1)

    evaluation_id = desk["items"][0]["evaluation"]["id"]
    assert workspace["client"].get(f"/api/evaluations/{evaluation_id}", headers=workspace["evaluator"]).json()["score"] == scores[0]


def test_evaluations_and_evidence_are_closed_to_everyone_else(workspace: W) -> None:
    client, candidate = workspace["client"], workspace["candidate"]
    assessment, assignment, desk = _finished(workspace)
    answer_id, evaluation_id = desk["items"][0]["answer"]["id"], desk["items"][0]["evaluation"]["id"]
    other, ravi = login(client, "evaluator", "ravi"), login(client, "candidate", "ravi2")
    protected = (("get", _url(assignment, "evidence-desk")), ("post", _url(assignment, "evaluate")),
                 ("post", f"/api/answers/{answer_id}/evaluate"), ("get", f"/api/evaluations/{evaluation_id}"))
    for method, path in protected:
        assert client.request(method, path, headers=candidate).status_code == 403, path  # not even their own
        assert client.request(method, path, headers=ravi).status_code == 403, path
        assert client.request(method, path, headers=other).status_code == 404, path
        assert client.request(method, path).status_code == 401, path
    # The candidate cannot reach the rubric or the code through any other door either.
    repo_id, chunk_id = workspace["repo"]["id"], assessment["questions"][0]["evidence_chunk_ids"][0]
    for path in (f"/api/assessments/{assessment['id']}", f"/api/repos/{repo_id}", f"/api/repos/{repo_id}/search?q=password",
                 f"/api/repos/{repo_id}/chunks/{chunk_id}"):
        assert client.get(path, headers=candidate).status_code in (403, 404), path
    assert client.get("/api/repos", headers=candidate).json() == []


def test_failed_evaluation_is_reported_and_can_be_rerun(workspace: W, mock_llm) -> None:  # type: ignore[no-untyped-def]
    from tests.conftest import smart_llm

    client, candidate, evaluator = workspace["client"], workspace["candidate"], workspace["evaluator"]
    _, assignment = _setup(workspace)
    session = client.post(_url(assignment, "start"), headers=candidate).json()
    client.put(_url(assignment, f"answers/{session['questions'][0]['id']}"), json={"text": GOOD}, headers=candidate)
    mock_llm(lambda request: httpx.Response(503))  # both providers down while evaluating
    assert client.post(_url(assignment, "finish"), headers=candidate).json()["status"] == "completed"
    desk = client.get(_url(assignment, "evidence-desk"), headers=evaluator).json()
    failed = desk["items"][0]["evaluation"]
    assert desk["assignment"]["evaluation_status"] == "failed" and desk["assignment"]["score"] is None
    assert failed["status"] == "failed" and "No AI model is available" in failed["error"] and failed["score"] is None
    assert desk["items"][0]["answer"]["text"] == GOOD  # the answer itself is safe

    mock_llm(smart_llm)
    assert client.post(_url(assignment, "evaluate"), headers=evaluator).status_code == 202
    desk = client.get(_url(assignment, "evidence-desk"), headers=evaluator).json()
    assert desk["assignment"]["evaluation_status"] == "done" and desk["items"][0]["evaluation"]["status"] == "done"
    again = client.post(f"/api/answers/{desk['items'][0]['answer']['id']}/evaluate", headers=evaluator)
    assert again.status_code == 200 and again.json()["id"] == desk["items"][0]["evaluation"]["id"]  # replaced, not duplicated


def test_unfinished_interviews_cannot_be_evaluated(workspace: W) -> None:
    client = workspace["client"]
    _, assignment = _setup(workspace)
    client.post(_url(assignment, "start"), headers=workspace["candidate"])
    res = client.post(_url(assignment, "evaluate"), headers=workspace["evaluator"])
    assert res.status_code == 409 and "not finished" in res.json()["detail"]


def test_rubric_score_is_deterministic() -> None:
    make = lambda *verdicts: [RubricResult(point=n, verdict=v) for n, v in enumerate(verdicts, 1)]  # noqa: E731
    assert evaluation.rubric_score(make("met", "met", "met", "met")) == 100.0
    assert evaluation.rubric_score(make("met", "partial", "missed", "contradicted")) == 37.5
    assert evaluation.rubric_score(make("missed", "contradicted")) == 0.0 and evaluation.rubric_score([]) == 0.0


def test_authenticity_is_the_share_of_claims_the_code_backs() -> None:
    claim = lambda status: {"claim": "x", "status": status}  # noqa: E731
    assert evaluation.authenticity([]) is None  # nothing to judge is not the same as 0%
    assert evaluation.authenticity([claim("supported")] * 3 + [claim("unverified"), claim("contradicted")]) == {
        "score": 70.0, "supported": 3, "unverified": 1, "contradicted": 1}
