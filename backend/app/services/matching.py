"""Resume comparison: resume against a job description, and resume against the candidate's GitHub projects.

The model reads the texts and the retrieved code; this module checks what it returns and computes the
scores. A resume quote must really be in the resume and a code citation must lie inside the evidence the
model was shown - anything else is downgraded before it is stored.
"""
import hashlib
import logging
import re
import time
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import log_event
from app.db.models import RepoFile, Repository, Resume, ResumeComparison
from app.db.session import SessionLocal
from app.schemas.llm import Citation, JDMatch, RepoCheck
from app.services import evaluation, ingestion, retrieval
from app.services import llm as llm_service
from app.services.chunker import CHUNKER_VERSION
from app.services.rag import render
from app.services.retrieval import Evidence, cites_evidence, format_evidence

MAX_TEXT = 20_000  # characters of JD or resume sent to the model
MAX_REPOS = 3
MAX_TECH, MAX_CLAIMS, MAX_EVIDENCE = 12, 6, 14
REQUIREMENT_CREDIT = {"matched": 1.0, "partial": 0.5, "missing": 0.0}
_GITHUB = re.compile(r"(?:https?://)?(?:www\.)?github\.com/([\w.-]+)/([\w.-]+)", re.IGNORECASE)
_NOT_LANGUAGES = {"rst", "txt", "typed", "lock", "csv"}  # file kinds the ingester counts that are not code
_NOT_REPOS = {"orgs", "topics", "features", "settings", "sponsors", "about", "marketplace"}


def github_links(*texts: str) -> list[str]:
    """Repository links (github.com/owner/project) found in the texts, normalised, in order, without repeats."""
    found: dict[str, str] = {}
    for owner, name in _GITHUB.findall("\n".join(texts)):
        name = name.rstrip(".").removesuffix(".git")
        if name and owner.lower() not in _NOT_REPOS:
            found.setdefault(f"{owner}/{name}".lower(), f"https://github.com/{owner}/{name}")
    return list(found.values())[:10]


def _squash(text: str) -> str:
    return " ".join(text.lower().split())


def _quoted(quote: str, source: str) -> str:
    """Keep a quote only if the source really says it."""
    return quote.strip() if quote.strip() and _squash(quote) in _squash(source) else ""


def compare_with_jd(jd_text: str, resume_text: str) -> tuple[dict[str, Any], float | None, dict[str, Any]]:
    """The checked JD-resume match, its score, and where it came from."""
    prompt = render("jd_match.txt", jd=jd_text[:MAX_TEXT], resume=resume_text[:MAX_TEXT])
    match, result = llm_service.get_llm().generate_json(prompt, JDMatch)
    resume = _squash(resume_text)
    for tech in match.tech_stack:
        tech.resume_quote = _quoted(tech.resume_quote, resume_text)
        # On the resume only if the resume really names it.
        tech.in_resume = bool(tech.resume_quote) or _squash(tech.name) in resume
        tech.in_jd = tech.in_jd or _squash(tech.name) in _squash(jd_text)
    for requirement in match.requirements:
        requirement.resume_quote = _quoted(requirement.resume_quote, resume_text)
        if requirement.status != "missing" and not requirement.resume_quote:
            requirement.status = "missing"  # credit needs words the resume actually contains
            requirement.explanation = (requirement.explanation + " No matching text was found in the resume.").strip()
    for claim in match.claims:
        claim.resume_quote = _quoted(claim.resume_quote, resume_text)
    match.claims = [c for c in match.claims if c.resume_quote][:MAX_CLAIMS]  # only things the resume really says
    # ponytail: every requirement weighs the same. Add must-have / nice-to-have weights if evaluators ask.
    score = (round(100 * sum(REQUIREMENT_CREDIT[r.status] for r in match.requirements) / len(match.requirements), 1)
             if match.requirements else None)
    provenance = {"provider": result.provider, "model": result.model, "fallback_used": result.fallback_used,
                  "prompt_hash": hashlib.sha256(prompt.encode()).hexdigest()}
    return match.model_dump(), score, provenance


def ready_repository(db: Session, owner_id: uuid.UUID, url: str) -> Repository:
    """This repository, ingested with the existing pipeline (reused if the same commit is already there)."""
    _, source = ingestion.validate_source(url, None)
    sha, branch = ingestion.resolve_head("github", source)
    repo = ingestion.find_existing(db, owner_id, source, sha)
    if repo is None:
        repo = Repository(owner_id=owner_id, source_type="github", url=source, commit_sha=sha, branch=branch,
                          pipeline_version=CHUNKER_VERSION)
        db.add(repo)
        db.commit()
        ingestion.run_ingestion(repo.id)  # runs in its own session and never raises
    deadline = time.monotonic() + get_settings().ingest_timeout_s
    db.refresh(repo)
    while repo.status in ("pending", "processing") and time.monotonic() < deadline:  # someone else is ingesting it
        time.sleep(2)
        db.refresh(repo)
    if repo.status not in ingestion.DONE:
        raise AppError(repo.error_message or "This repository could not be read in time.")
    if ingestion.needs_reindex(repo):
        ingestion.run_reindex(repo.id)
        db.refresh(repo)
    return repo


def _valid(citations: list[Citation], evidence: list[Evidence]) -> list[Citation]:
    return [c for c in citations if cites_evidence(c.file_path, c.start_line, c.end_line, evidence)]


def check_repository(db: Session, repo: Repository, url: str, tech: list[str], claims: list[str]) -> dict[str, Any]:
    """What one repository shows about the resume's technologies and claims, with cited code."""
    evidence: dict[str, Evidence] = {}
    for query in [*claims, *tech]:
        for found in retrieval.retrieve(db, repo, query, 2):
            if len(evidence) < MAX_EVIDENCE:
                evidence.setdefault(found.chunk_id, found)
    shown = list(evidence.values())
    languages = dict(db.execute(select(RepoFile.language, func.sum(RepoFile.loc)).where(RepoFile.repo_id == repo.id)
                                .group_by(RepoFile.language)).all())
    base = {"url": url, "name": url.removeprefix("https://github.com/"), "commit_sha": repo.commit_sha,
            "languages": {k: int(v) for k, v in languages.items() if k and k not in ingestion.NOT_CODE | _NOT_LANGUAGES}}
    if not shown:
        return base | {"error": "No readable code was found in this repository."}
    prompt = render("repo_check.txt", repo=base["name"], evidence=format_evidence(shown),
                    tech="\n".join(f"- {name}" for name in tech) or "(none)",
                    claims="\n".join(f"{n}. {claim}" for n, claim in enumerate(claims, 1)) or "(none)")
    check, result = llm_service.get_llm().generate_json(prompt, RepoCheck)

    asked = {_squash(name): name for name in tech}
    found_tech = []
    for item in check.tech:
        citations = _valid(item.citations, shown)
        if _squash(item.name) in asked and item.found and citations:  # "found" needs lines that show it
            found_tech.append({"name": asked[_squash(item.name)], "citations": [c.model_dump() for c in citations]})
    by_number = {c.claim: c for c in reversed(check.claims) if 1 <= c.claim <= len(claims)}
    checked = []
    for number, claim in enumerate(claims, 1):
        verdict = by_number.get(number)
        citations = _valid(verdict.citations, shown) if verdict else []
        status = verdict.status if verdict and (verdict.status == "unverified" or citations) else "unverified"
        checked.append({"claim": claim, "status": status, "note": verdict.note if verdict else "",
                        "citations": [c.model_dump() for c in citations]})
    implementation = [{"topic": i.topic, "detail": i.detail, "citations": [c.model_dump() for c in _valid(i.citations, shown)]}
                      for i in check.implementation]
    implementation = [i for i in implementation if i["citations"]]  # an uncited "fact" is not kept

    cited = [c for group in (found_tech, checked, implementation) for entry in group for c in entry["citations"]]
    code = [asdict(e) | {"repo_id": str(e.repo_id)} for e in shown
            if any(cites_evidence(c["file_path"], c["start_line"], c["end_line"], [e]) for c in cited)]
    return base | {"summary": check.summary, "tech": found_tech, "claims": checked, "implementation": implementation,
                   "evidence": code, "provider": result.provider, "model": result.model,
                   "prompt_hash": hashlib.sha256(prompt.encode()).hexdigest()}


_RANK = {"supported": 2, "contradicted": 1, "unverified": 0}


def run_comparison(comparison_id: uuid.UUID) -> None:
    """Background job. Ends in done or failed; never raises."""
    with SessionLocal() as db:
        comparison = db.get(ResumeComparison, comparison_id)
        resume = db.get(Resume, comparison.resume_id) if comparison else None
        if comparison is None or resume is None:
            return

        def stage(text: str) -> None:
            comparison.stage = text
            db.commit()

        log_event("comparison_started", comparison_id=comparison_id, with_github=comparison.with_github)
        try:
            stage("Comparing the job description with the resume")
            jd_match, comparison.jd_score, provenance = compare_with_jd(comparison.jd_text, resume.text)
            result: dict[str, Any] = {"jd": jd_match, "repositories": [], "claims": []}
            if comparison.with_github:
                tech = [t["name"] for t in jd_match["tech_stack"] if t["in_resume"] or t["in_jd"]][:MAX_TECH]
                claims = [c["claim"] for c in jd_match["claims"]]
                for url in comparison.repo_urls:
                    name = url.removeprefix("https://github.com/")
                    stage(f"Reading {name}")
                    try:
                        repo = ready_repository(db, comparison.evaluator_id, url)
                        stage(f"Checking the resume against {name}")
                        result["repositories"].append(check_repository(db, repo, url, tech, claims))
                    except AppError as failure:  # one unreadable repository does not sink the comparison
                        db.rollback()
                        result["repositories"].append({"url": url, "name": name, "error": failure.detail})
                        log_event("comparison_repo_failed", logging.WARNING, comparison_id=comparison_id, **failure.diagnostics)
                # Each claim takes its best verdict over all repositories; then the same formula as interviews.
                for index, claim in enumerate(claims):
                    verdicts = [r["claims"][index] | {"repository": r["name"]} for r in result["repositories"] if "claims" in r]
                    if verdicts:
                        result["claims"].append(max(verdicts, key=lambda v: _RANK[v["status"]]))
                found = evaluation.authenticity(result["claims"])
                comparison.github_score = found["score"] if found else None
                provenance["repositories"] = [{k: r.get(k) for k in ("url", "commit_sha", "provider", "model", "prompt_hash")}
                                              for r in result["repositories"]]
            comparison.result, comparison.provenance = result, provenance
            comparison.status, comparison.error = "done", None
        except AppError as failure:
            db.rollback()
            comparison.status, comparison.error = "failed", failure.detail
            log_event("comparison_failed", logging.WARNING, comparison_id=comparison_id, **failure.diagnostics)
        except Exception as failure:  # noqa: BLE001 - a background job must record the failure, not vanish
            db.rollback()
            comparison.status = "failed"
            comparison.error = "The comparison stopped unexpectedly. Try again; if it repeats, check the backend log."
            log_event("comparison_crashed", logging.ERROR, comparison_id=comparison_id, error=type(failure).__name__)
        comparison.stage, comparison.completed_at = None, datetime.now(timezone.utc)
        db.commit()
        log_event("comparison_finished", comparison_id=comparison_id, status=comparison.status)
