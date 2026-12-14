"""Resumes: a candidate uploads one, evaluators see it and compare it with a job description and GitHub projects."""
import io
import json
import re
import uuid
import zipfile
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from app.core.config import get_settings
from app.core.errors import AppError
from app.db.models import Repository
from app.services import matching
from app.services.documents import DOCX, PDF
from tests.conftest import chat_reply, login

W = dict[str, Any]
_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
JD = "AI Engineer at Company X. Must know Python and FastAPI. Kubernetes experience required. Five years of experience."
RESUME = ["Asha Rao", "Skills: Python, FastAPI, PostgreSQL", "Built a shop backend with bcrypt password hashing",
          "Wrote order handling with stock reservation", "Code: github.com/asha/shop and https://github.com/asha/rag-service.git."]


def make_pdf(text: str) -> bytes:
    """A one-page PDF whose page says `text` (nothing, for a scan-like PDF with no selectable text)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode() if text else b""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)


def make_docx(paragraphs: list[str], links: tuple[str, ...] = (), document: bool = True) -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in paragraphs)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        if document:
            archive.writestr("word/document.xml", f'<w:document xmlns:w="{_NS}"><w:body>{body}</w:body></w:document>')
        if links:
            archive.writestr("word/_rels/document.xml.rels", "<Relationships>" + "".join(
                f'<Relationship Id="r{i}" Target="{url}" TargetMode="External"/>' for i, url in enumerate(links)) + "</Relationships>")
    return buffer.getvalue()


def _upload(w: W, data: bytes, filename: str, content_type: str | None = None, headers: dict[str, str] | None = None,
            url: str = "/api/resumes") -> Any:
    kind = content_type if content_type is not None else (PDF if filename.endswith(".pdf") else DOCX)
    return w["client"].post(url, params={"filename": filename}, content=data,
                            headers={**(headers or w["candidate"]), "Content-Type": kind})


def _resume(w: W) -> dict[str, Any]:
    res = _upload(w, make_docx(RESUME, links=("https://github.com/Asha/Shop", "https://github.com/asha/notes", "https://linkedin.com/in/asha")), "Asha Rao.docx")
    assert res.status_code == 201, res.text
    return res.json()


def matcher(request: httpx.Request) -> httpx.Response:
    """Plays the model for both comparison prompts, mixing honest output with things the code must reject."""
    prompt = json.loads(request.content)["messages"][-1]["content"]
    if "JOB DESCRIPTION:" in prompt:
        return chat_reply({
            "summary": "Strong on Python, no Kubernetes.",
            "tech_stack": [
                {"name": "Python", "in_jd": True, "in_resume": True, "resume_quote": "Skills: Python, FastAPI, PostgreSQL"},
                {"name": "FastAPI", "in_jd": True, "in_resume": True, "resume_quote": ""},
                {"name": "Kubernetes", "in_jd": True, "in_resume": True, "resume_quote": "Deployed on Kubernetes"},  # invented
                {"name": "PostgreSQL", "in_jd": False, "in_resume": True, "resume_quote": "PostgreSQL"},
            ],
            "requirements": [
                {"requirement": "Python", "status": "matched", "resume_quote": "Skills: Python", "explanation": "Listed."},
                {"requirement": "FastAPI", "status": "partial", "resume_quote": "FastAPI", "explanation": "Listed only."},
                {"requirement": "Kubernetes", "status": "matched", "resume_quote": "Deployed on Kubernetes", "explanation": "Says so."},
                {"requirement": "Five years of experience", "status": "missing", "explanation": "Not stated."},
            ],
            "claims": [
                {"claim": "Built password hashing with bcrypt", "resume_quote": "bcrypt password hashing"},
                {"claim": "Wrote order handling with stock reservation", "resume_quote": "order handling with stock reservation"},
                {"claim": "Led a team of ten", "resume_quote": "Led a team of ten engineers"},  # the resume never says this
            ],
        })
    assert "REPOSITORY EVIDENCE:" in prompt and "Asha Rao" not in prompt  # the resume itself is not sent with the code
    header = re.search(r"\[chunk (\w+)\] (\S+) lines (\d+)-(\d+)", prompt)
    assert header, "the prompt carries no evidence"
    real = {"file_path": header.group(2), "start_line": int(header.group(3)), "end_line": int(header.group(3)) + 1}
    ghost = {"file_path": "ghost.py", "start_line": 1, "end_line": 9}
    return chat_reply({
        "summary": "A small shop backend.",
        "tech": [{"name": "python", "found": True, "citations": [real, ghost]}, {"name": "FastAPI", "found": True, "citations": [ghost]},
                 {"name": "Kubernetes", "found": False}, {"name": "Rust", "found": True, "citations": [real]}],  # Rust was never asked about
        "claims": [{"claim": 1, "status": "supported", "note": "Shown.", "citations": [real]},
                   {"claim": 2, "status": "supported", "note": "Trust me.", "citations": [ghost]},
                   {"claim": 7, "status": "supported", "citations": [real]}],
        "implementation": [{"topic": "Key logic", "detail": "Passwords are hashed before storing.", "citations": [real]},
                           {"topic": "Database", "detail": "Uses a vault.", "citations": [ghost]}],
    })


def _compare(w: W, resume_id: str, headers: dict[str, str] | None = None, **body: Any) -> Any:
    return w["client"].post(f"/api/resumes/{resume_id}/comparisons", json={"jd_title": "AI Engineer", "jd_text": JD, **body},
                            headers=headers or w["evaluator"])


def test_candidate_uploads_a_resume_and_evaluators_see_it(workspace: W) -> None:
    client, candidate, evaluator = workspace["client"], workspace["candidate"], workspace["evaluator"]
    assert client.get("/api/resumes", headers=evaluator).json() == []
    assert client.get("/api/resumes/mine", headers=candidate).json() == []
    before = len(list((get_settings().upload_root / "resumes").glob("*")))

    pdf = make_pdf("Asha Rao - Python - github.com/asha/old-project")
    first = _upload(workspace, pdf, "../../Asha Rao.pdf")
    assert first.status_code == 201 and (first.json()["filename"], first.json()["version"]) == ("Asha Rao.pdf", 1)
    assert first.json()["github_links"] == ["https://github.com/asha/old-project"]
    second = _resume(workspace)
    assert (second["version"], second["content_type"], len(second["sha256"])) == (2, DOCX, 64)
    # Links in the text and behind hyperlinks, each repository once; a non-GitHub link is ignored.
    assert second["github_links"] == ["https://github.com/asha/shop", "https://github.com/asha/rag-service", "https://github.com/asha/notes"]
    assert "storage_key" not in json.dumps(second) and "text" not in second
    assert [r["version"] for r in client.get("/api/resumes/mine", headers=candidate).json()] == [2, 1]  # both kept
    stored = list((get_settings().upload_root / "resumes").glob("*"))
    assert len(stored) == before + 2 and pdf in {p.read_bytes() for p in stored} and all("Asha" not in p.name for p in stored)

    # Evaluators - any evaluator on the team - see each candidate's current resume.
    login(client, "candidate", "ravi")
    [row] = client.get("/api/resumes", headers=login(client, "evaluator", "other")).json()
    assert (row["id"], row["candidate_name"], row["candidate_email"], row["version"]) == (second["id"], "asha", "asha@demo.local", 2)
    assert (row["comparisons"], row["latest"]) == (0, None)
    detail = client.get(f"/api/resumes/{second['id']}", headers=evaluator).json()
    assert detail["text"].startswith("Asha Rao\nSkills: Python, FastAPI, PostgreSQL") and detail["history"] == []
    download = client.get(f"/api/resumes/{second['id']}/file", headers=evaluator)
    assert download.headers["content-type"] == DOCX and "attachment" in download.headers["content-disposition"]
    assert str(get_settings().upload_root) not in json.dumps(detail)


def test_resumes_are_closed_to_the_wrong_roles(workspace: W) -> None:
    client, candidate, evaluator = workspace["client"], workspace["candidate"], workspace["evaluator"]
    resume = _resume(workspace)
    ravi = login(client, "candidate", "ravi")
    assert client.get("/api/resumes/mine", headers=ravi).json() == []  # a candidate sees only their own
    assert _upload(workspace, make_pdf("x y z"), "cv.pdf", headers=evaluator).status_code == 403  # candidates upload their own
    assert client.get("/api/resumes/mine", headers=evaluator).status_code == 403
    for method, path, body in (("get", "/api/resumes", None), ("get", f"/api/resumes/{resume['id']}", None),
                               ("get", f"/api/resumes/{resume['id']}/file", None),
                               ("post", f"/api/resumes/{resume['id']}/comparisons", {"jd_text": JD})):
        for headers in (candidate, ravi):  # not even the candidate's own, through the evaluator routes
            assert client.request(method, path, json=body, headers=headers).status_code == 403, (method, path)
        assert client.request(method, path, json=body).status_code == 401, (method, path)
    assert _upload(workspace, make_pdf("JD text"), "jd.pdf", url="/api/documents/text").status_code == 403
    assert client.get(f"/api/resumes/{uuid.uuid4()}", headers=evaluator).status_code == 404


def test_bad_uploads_are_rejected_and_nothing_is_stored(workspace: W) -> None:
    client = workspace["client"]
    before = len(list((get_settings().upload_root / "resumes").glob("*")))
    good_pdf, good_docx = make_pdf("Real resume"), make_docx(["Real resume"])
    cases: list[tuple[str, bytes, str, str | None, str]] = [
        ("file type", b"#!/bin/sh\nrm -rf /", "resume.sh", "application/x-sh", "Only PDF and Word"),
        ("file type", b"plain text", "resume.txt", "text/plain", "Only PDF and Word"),
        ("double extension", good_pdf, "resume.pdf.exe", PDF, "Only PDF and Word"),
        ("type does not match name", good_pdf, "resume.pdf", "image/png", "does not match"),
        ("not really a pdf", b"<html>hello</html>", "resume.pdf", PDF, "not a real PDF"),
        ("not really a docx", good_pdf, "resume.docx", DOCX, "not a real Word"),
        ("empty", b"", "resume.pdf", PDF, "empty"),
        ("oversized", b"%PDF-" + b"0" * (1024 * 1024 + 1), "resume.pdf", PDF, "larger than 1 MB"),
        ("damaged pdf", b"%PDF-1.4\nthis is not a pdf body", "resume.pdf", PDF, "could not be read"),
        ("pdf with no text", make_pdf(""), "scan.pdf", PDF, "No text could be read"),
        ("zip that is not a docx", make_docx([], document=False), "resume.docx", DOCX, "not a Word document"),
        ("damaged docx", good_docx[:60] + b"\x00" * 40, "resume.docx", DOCX, "could not be read"),
        ("docx with no text", make_docx([]), "resume.docx", DOCX, "No text could be read"),
    ]
    for name, data, filename, content_type, expected in cases:
        res = _upload(workspace, data, filename, content_type)
        assert res.status_code == 422 and expected in res.json()["detail"], (name, res.status_code, res.text)
    assert client.get("/api/resumes/mine", headers=workspace["candidate"]).json() == []  # no partial record
    assert len(list((get_settings().upload_root / "resumes").glob("*"))) == before


def test_compare_with_a_job_description(workspace: W, mock_llm: Callable[..., list[httpx.Request]]) -> None:
    client, evaluator = workspace["client"], workspace["evaluator"]
    sent = mock_llm(matcher)
    resume = _resume(workspace)
    # The job description can come from a file: its text is read, nothing is stored.
    read = _upload(workspace, make_docx([JD]), "AI Engineer JD.docx", headers=evaluator, url="/api/documents/text")
    assert read.status_code == 200 and read.json() == {"filename": "AI Engineer JD.docx", "text": JD}
    assert _compare(workspace, resume["id"], jd_text="too short").status_code == 422

    started = _compare(workspace, resume["id"])
    assert started.status_code == 202
    done = client.get(f"/api/comparisons/{started.json()['id']}", headers=evaluator).json()
    assert (done["status"], done["error"], done["with_github"], done["jd_text"]) == ("done", None, False, JD)
    assert len(sent) == 1 and done["github_score"] is None and done["result"]["repositories"] == []
    prompt = json.loads(sent[0].content)["messages"][-1]["content"]
    assert JD in prompt and "Built a shop backend with bcrypt password hashing" in prompt

    jd = done["result"]["jd"]
    stack = {t["name"]: (t["in_jd"], t["in_resume"]) for t in jd["tech_stack"]}
    assert stack == {"Python": (True, True), "FastAPI": (True, True),  # no quote given, but the resume names it
                     "Kubernetes": (True, False),  # the model said "on the resume" with a quote the resume does not contain
                     "PostgreSQL": (False, True)}
    statuses = [(r["requirement"], r["status"]) for r in jd["requirements"]]
    assert statuses == [("Python", "matched"), ("FastAPI", "partial"), ("Kubernetes", "missing"), ("Five years of experience", "missing")]
    assert "No matching text was found in the resume" in jd["requirements"][2]["explanation"]
    assert done["jd_score"] == 37.5  # (1 + 0.5 + 0 + 0) / 4, computed here and not by the model
    assert [c["claim"] for c in jd["claims"]] == ["Built password hashing with bcrypt", "Wrote order handling with stock reservation"]
    assert done["provenance"]["provider"] == "gemini" and len(done["provenance"]["prompt_hash"]) == 64

    [row] = client.get("/api/resumes", headers=evaluator).json()
    assert row["comparisons"] == 1 and (row["latest"]["jd_score"], row["latest"]["jd_title"]) == (37.5, "AI Engineer")
    assert [h["id"] for h in client.get(f"/api/resumes/{resume['id']}", headers=evaluator).json()["history"]] == [done["id"]]
    assert client.get(f"/api/comparisons/{done['id']}", headers=workspace["candidate"]).status_code == 403


def test_compare_with_github_projects_keeps_only_what_the_code_shows(
        workspace: W, mock_llm: Callable[..., list[httpx.Request]], monkeypatch: pytest.MonkeyPatch) -> None:
    client, evaluator = workspace["client"], workspace["evaluator"]
    sent = mock_llm(matcher)
    resume = _resume(workspace)

    def ready(db: Any, owner_id: uuid.UUID, url: str) -> Repository:
        if url.endswith("/gone"):
            raise AppError("Couldn't reach this repository. Check that the link is public, then try again.")
        return db.get(Repository, uuid.UUID(workspace["repo"]["id"]))  # the repository the workspace already ingested

    monkeypatch.setattr(matching, "ready_repository", ready)
    for urls, problem in (([], "at least one"), (["https://gitlab.com/asha/shop"], "public repository link"),
                          ([f"https://github.com/asha/p{n}" for n in range(4)], "at most 3")):
        refused = _compare(workspace, resume["id"], with_github=True, repo_urls=urls)
        assert refused.status_code == 422 and problem in refused.json()["detail"], urls
    assert sent == []

    started = _compare(workspace, resume["id"], with_github=True,
                       repo_urls=["https://github.com/asha/shop.git", "https://github.com/asha/shop", "https://github.com/asha/gone"])
    assert started.status_code == 202 and started.json()["repo_urls"] == ["https://github.com/asha/shop", "https://github.com/asha/gone"]
    done = client.get(f"/api/comparisons/{started.json()['id']}", headers=evaluator).json()
    assert done["status"] == "done" and done["jd_score"] == 37.5 and len(sent) == 2  # one JD call, one per readable repository
    shop, gone = done["result"]["repositories"]
    assert gone == {"url": "https://github.com/asha/gone", "name": "asha/gone", "error": "Couldn't reach this repository. Check that the link is public, then try again."}

    # Technology counts as "in the code" only with a citation inside the evidence, and only if it was asked about.
    assert [t["name"] for t in shop["tech"]] == ["Python"] and all(c["file_path"] != "ghost.py" for c in shop["tech"][0]["citations"])
    claims = {c["claim"]: c["status"] for c in shop["claims"]}
    assert claims == {"Built password hashing with bcrypt": "supported",
                      "Wrote order handling with stock reservation": "unverified"}  # its only citation was invented
    assert [i["detail"] for i in shop["implementation"]] == ["Passwords are hashed before storing."]  # the uncited "fact" is gone
    assert shop["commit_sha"] == workspace["repo"]["commit_sha"] and "python" in shop["languages"]
    cited = shop["tech"][0]["citations"][0]
    assert any(e["file_path"] == cited["file_path"] and e["start_line"] <= cited["start_line"] and e["content"] for e in shop["evidence"])

    assert [(c["claim"], c["status"], c["repository"]) for c in done["result"]["claims"]] == [
        ("Built password hashing with bcrypt", "supported", "asha/shop"),
        ("Wrote order handling with stock reservation", "unverified", "asha/shop")]
    assert done["github_score"] == 75.0  # (1 + 0.5) / 2: supported counts 1, unverified 0.5
    assert [r["url"] for r in done["provenance"]["repositories"]] == ["https://github.com/asha/shop", "https://github.com/asha/gone"]


def test_a_failed_comparison_says_why_and_leaves_the_resume_alone(workspace: W, mock_llm: Callable[..., list[httpx.Request]]) -> None:
    client, evaluator = workspace["client"], workspace["evaluator"]
    mock_llm(lambda request: httpx.Response(503, text="overloaded"))
    resume = _resume(workspace)
    failed = client.get(f"/api/comparisons/{_compare(workspace, resume['id']).json()['id']}", headers=evaluator).json()
    assert failed["status"] == "failed" and failed["error"] and failed["result"] is None and failed["jd_score"] is None
    [row] = client.get("/api/resumes", headers=evaluator).json()
    assert row["id"] == resume["id"] and row["latest"]["status"] == "failed"


def test_github_links_are_found_in_any_form() -> None:
    assert matching.github_links("see https://github.com/Asha/Shop.git, github.com/asha/shop/ and www.github.com/asha/rag-service.",
                                 "http://github.com/asha", "https://github.com/orgs/acme", "https://gitlab.com/asha/x") == [
        "https://github.com/Asha/Shop", "https://github.com/asha/rag-service"]
