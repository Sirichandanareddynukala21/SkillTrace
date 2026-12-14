"""The invitation email: sent on assignment through Resend (mocked here), never at the assignment's expense."""
import io
import json
import logging
from typing import Any

import httpx
import pytest

from app.core.config import get_settings
from app.core.logging import JsonFormatter, log
from app.services import email
from tests.conftest import login, published_assessment

W = dict[str, Any]
RESEND_KEY = "re_test-key-do-not-log-1234567890"


@pytest.fixture()
def resend(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Configure email and replace Resend's HTTP API. `sent` collects requests; `reply` is what Resend answers."""
    box: dict[str, Any] = {"sent": [], "reply": httpx.Response(200, json={"id": "email-1"})}

    def handler(request: httpx.Request) -> httpx.Response:
        box["sent"].append(request)
        if isinstance(box["reply"], Exception):
            raise box["reply"]
        return box["reply"]

    monkeypatch.setattr(get_settings(), "resend_api_key", RESEND_KEY)
    monkeypatch.setattr(get_settings(), "email_from", "SkillTrace <interviews@skilltrace.test>")
    monkeypatch.setattr(email, "_client", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    return box


def _assign(w: W, assessment_id: str, address: str = "asha@demo.local", headers: dict[str, str] | None = None) -> httpx.Response:
    return w["client"].post(f"/api/assessments/{assessment_id}/assign", json={"candidate_email": address},
                            headers=headers or w["evaluator"])


def test_assigning_emails_the_candidate_a_link_to_their_interview(workspace: W, resend: dict[str, Any]) -> None:
    assessment = published_assessment(workspace, title="Shop <backend>", question_count=2)
    res = _assign(workspace, assessment["id"])
    assignment = res.json()
    assert res.status_code == 201 and assignment["invite_status"] == "sent" and assignment["invite_error"] is None

    [request] = resend["sent"]
    mail = json.loads(request.content)
    link = f"https://app.test/interviews/{assignment['id']}"  # the existing candidate route; no token, no query
    assert str(request.url) == "https://api.resend.com/emails" and request.headers["authorization"] == f"Bearer {RESEND_KEY}"
    assert mail["to"] == ["asha@demo.local"] and mail["from"] == "SkillTrace <interviews@skilltrace.test>"
    assert "Shop <backend>" in mail["subject"]
    for part in ("Interview Invitation", "Shop <backend>", "meera", link, "timer starts only when you press Start",
                 "not expecting this invitation"):
        assert part in mail["text"], part
    assert "Shop &lt;backend&gt;" in mail["html"] and "<backend>" not in mail["html"]  # titles are escaped
    assert f'href="{link}"' in mail["html"] and "Open Interview" in mail["html"] and "meera" in mail["html"]
    assert "?" not in link and RESEND_KEY not in request.content.decode()

    # Opening the link does not start the clock: the interview is still waiting for Start.
    session = workspace["client"].get(f"/api/assignments/{assignment['id']}/session", headers=workspace["candidate"]).json()
    assert session["status"] == "assigned" and session["questions"] == [] and session["started_at"] is None
    listed = workspace["client"].get("/api/assignments", headers=workspace["evaluator"]).json()[0]
    assert listed["invite_status"] == "sent"
    mine = workspace["client"].get("/api/assignments", headers=workspace["candidate"]).json()[0]
    assert mine["invite_status"] is None and mine["assigned_by"] == "meera"


def test_no_email_for_unknown_candidates_duplicates_or_unauthorized_users(workspace: W, resend: dict[str, Any]) -> None:
    client = workspace["client"]
    assessment = published_assessment(workspace, question_count=2)
    assert _assign(workspace, assessment["id"], "nobody@demo.local").status_code == 404
    assert _assign(workspace, assessment["id"], headers=workspace["candidate"]).status_code == 403
    assert _assign(workspace, assessment["id"], headers=login(client, "evaluator", "other")).status_code == 404
    assert client.post(f"/api/assessments/{assessment['id']}/assign", json={"candidate_email": "asha@demo.local"}).status_code == 401
    assert resend["sent"] == []

    first = _assign(workspace, assessment["id"]).json()
    assert _assign(workspace, assessment["id"]).status_code == 409  # duplicate: no second assignment...
    assert len(resend["sent"]) == 1  # ...and no second email
    assert len(client.get("/api/assignments", headers=workspace["evaluator"]).json()) == 1

    again = f"/api/assignments/{first['id']}/send-invitation"
    assert client.post(again, headers=workspace["evaluator"]).status_code == 409  # already sent
    assert client.post(again, headers=workspace["candidate"]).status_code == 403
    assert client.post(again, headers=login(client, "evaluator", "other")).status_code == 404
    assert len(resend["sent"]) == 1


def test_a_failed_email_keeps_the_assignment_and_tells_the_evaluator(workspace: W, resend: dict[str, Any]) -> None:
    client, candidate = workspace["client"], workspace["candidate"]
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    log.addHandler(handler)
    try:
        resend["reply"] = httpx.Response(403, json={"message": f"The domain is not verified. key={RESEND_KEY}"})
        assessment = published_assessment(workspace, question_count=2)
        res = _assign(workspace, assessment["id"])
        assignment = res.json()
        assert res.status_code == 201 and assignment["status"] == "assigned" and assignment["invite_status"] == "failed"
        assert assignment["invite_error"].startswith("Candidate assigned, but the invitation email could not be sent")
        assert "domain is not verified" in assignment["invite_error"] and RESEND_KEY not in res.text

        resend["reply"] = httpx.ConnectError("no route to host")  # the provider is unreachable
        retry = client.post(f"/api/assignments/{assignment['id']}/send-invitation", headers=workspace["evaluator"]).json()
        assert retry["invite_status"] == "failed" and "could not be reached" in retry["invite_error"]
    finally:
        log.removeHandler(handler)
    logged = stream.getvalue()
    assert "invitation_email_failed" in logged and RESEND_KEY not in logged and "asha@demo.local" not in logged

    # The assignment is real: the evaluator lists it as failed, and the candidate can take the interview.
    assert client.get("/api/assignments", headers=workspace["evaluator"]).json()[0]["invite_status"] == "failed"
    assert [a["id"] for a in client.get("/api/assignments", headers=candidate).json()] == [assignment["id"]]

    resend["reply"] = httpx.Response(200, json={"id": "email-2"})  # the provider recovers: sending again works, once
    sent = client.post(f"/api/assignments/{assignment['id']}/send-invitation", headers=workspace["evaluator"]).json()
    assert sent["invite_status"] == "sent" and sent["invite_error"] is None and len(resend["sent"]) == 3
    assert client.post(f"/api/assignments/{assignment['id']}/start", headers=candidate).json()["status"] == "in_progress"
    started = client.post(f"/api/assignments/{assignment['id']}/send-invitation", headers=workspace["evaluator"])
    assert started.status_code == 409 and len(resend["sent"]) == 3


def test_without_email_settings_assigning_still_works_and_says_so(workspace: W, monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[int] = []
    monkeypatch.setattr(email, "_client", lambda: called.append(1))
    assessment = published_assessment(workspace, question_count=2)
    assignment = _assign(workspace, assessment["id"]).json()
    assert assignment["invite_status"] == "failed" and "not set up" in assignment["invite_error"] and called == []


def test_the_whole_flow_from_repository_to_evidence_desk(workspace: W, resend: dict[str, Any]) -> None:
    client, evaluator, candidate = workspace["client"], workspace["evaluator"], workspace["candidate"]
    assert workspace["repo"]["status"] == "completed"  # added and ingested by the evaluator
    assessment = published_assessment(workspace, question_count=2)  # created, questions generated, published
    assert all(q["evidence_chunk_ids"] and q["rubric"] for q in assessment["questions"])  # grounded in the repository
    assignment = _assign(workspace, assessment["id"]).json()
    link = f"https://app.test/interviews/{assignment['id']}"
    assert link in json.loads(resend["sent"][0].content)["text"]

    base = f"/api/assignments/{assignment['id']}"
    session = client.post(f"{base}/start", headers=candidate).json()  # the candidate presses Start
    for question in session["questions"]:
        saved = client.put(f"{base}/answers/{question['id']}", headers=candidate,
                           json={"text": "It checks the length first and then hashes the password with bcrypt and a fresh salt."})
        assert saved.status_code == 200
    assert client.post(f"{base}/finish", headers=candidate).json()["status"] == "completed"

    ravi = login(client, "candidate", "ravi")  # another candidate sees none of it
    assert client.get("/api/assignments", headers=ravi).json() == []
    assert client.get(f"{base}/session", headers=ravi).status_code == 404

    [result] = client.get("/api/assignments", headers=evaluator).json()
    assert (result["status"], result["evaluation_status"], result["candidate_email"]) == ("completed", "done", "asha@demo.local")
    assert result["completed_at"] and result["score"] is not None
    desk = client.get(f"{base}/evidence-desk", headers=evaluator).json()
    for item in desk["items"]:
        judged = item["evaluation"]
        assert item["answer"] and judged["status"] == "done" and judged["rubric_results"]
        assert {"observed", "candidate_claims", "inferences"} <= set(judged)
        assert all(chunk in desk["evidence"] for chunk in judged["evidence_chunk_ids"])
