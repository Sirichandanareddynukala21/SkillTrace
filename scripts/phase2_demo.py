"""End-to-end Phase 2 workflow over the real HTTP API, with real LLM calls.

Evaluator: pick a ready repository -> create assessment -> generate questions -> publish -> assign.
Candidate: start the timed interview -> answer -> finish.
Evaluator: open the Evidence Desk -> question, answer, repository evidence, evaluation, provenance.

Run:  make phase2-demo                      (uses the newest ready repository of the demo evaluator)
      make phase2-demo URL=https://github.com/owner/project

The script plays the candidate with four kinds of answer, so the evaluation has something to tell apart:
a correct one (the reference answer), a vague one, a wrong one, and no answer at all.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from rag_demo import call  # noqa: E402 - same tiny HTTP helper

PASSWORD = os.environ.get("DEMO_PASSWORD", "Demo@123")
VAGUE = "It handles that part of the project. It takes the input, does the processing and returns the result."
WRONG = "This function stores everything in a global MongoDB collection and encrypts it with MD5 before saving."


def login(role: str) -> str:
    return call("POST", "/auth/login", {"email": f"{role}@demo.local", "password": PASSWORD})["access_token"]


def wait(what: str, fetch, done, seconds: int = 900):  # type: ignore[no-untyped-def]
    deadline = time.time() + seconds
    while time.time() < deadline:
        state = fetch()
        if done(state):
            return state
        time.sleep(3)
    sys.exit(f"Timed out waiting for {what}.")


def cite(c: dict) -> str:
    return f"{c['file_path']}:{c['start_line']}-{c['end_line']}"


def main() -> None:
    evaluator, candidate = login("evaluator"), login("candidate")
    count = int(os.environ.get("QUESTIONS", "8"))

    # --- Evaluator: repository ---
    if len(sys.argv) > 1 and sys.argv[1]:
        repo = call("POST", "/repos", {"url": sys.argv[1]}, evaluator)
        repo = wait("ingestion", lambda: call("GET", f"/repos/{repo['id']}", token=evaluator),
                    lambda r: r["status"] not in ("pending", "processing") and r["index_status"] != "stale")
    else:
        ready = [r for r in call("GET", "/repos", token=evaluator)
                 if r["status"] in ("completed", "partially_completed") and r["index_status"] == "current"]
        if not ready:
            sys.exit("No ready repository. Pass a GitHub link: make phase2-demo URL=https://github.com/owner/project")
        repo = ready[0]
    if repo["status"] == "failed":
        sys.exit(repo["error_message"])
    print(f"1. Repository   {repo['url']} at commit {repo['commit_sha'][:10]} ({repo['stats']['chunks']} chunks)")

    # --- Evaluator: assessment, questions, review, publish, assign ---
    assessment = call("POST", "/assessments", {
        "title": f"Project walkthrough {time.strftime('%H:%M:%S')}", "description": "Questions about your own code.",
        "repo_id": repo["id"], "duration_minutes": 30, "question_count": count}, evaluator)
    print(f"2. Assessment   '{assessment['title']}' created as {assessment['status']}")
    call("POST", f"/assessments/{assessment['id']}/generate-questions", token=evaluator)
    detail = wait("question generation", lambda: call("GET", f"/assessments/{assessment['id']}", token=evaluator),
                  lambda a: a["generation_status"] != "running")
    if not detail["questions"]:
        sys.exit(f"No questions were generated: {detail['generation_error']}")
    print(f"3. Questions    {len(detail['questions'])} generated"
          + (f" (note: {detail['generation_error']})" if detail["generation_error"] else ""))
    for q in detail["questions"]:
        chunks = [detail["evidence"][i] for i in q["evidence_chunk_ids"]]
        print(f"\n   Q{q['position']} [{q['type']}, {q['difficulty']}] {q['text']}")
        print(f"      rubric:   " + " | ".join(q["rubric"]))
        print(f"      evidence: " + "; ".join(f"{c['file_path']}:{c['start_line']}-{c['end_line']}" for c in chunks)
              + f"   (by {q['generation']['provider']}/{q['generation']['model']})")
    call("POST", f"/assessments/{assessment['id']}/publish", token=evaluator)
    assignment = call("POST", f"/assessments/{assessment['id']}/assign", {"candidate_email": "candidate@demo.local"}, evaluator)
    print(f"\n4. Published and assigned to {assignment['candidate_email']}")

    # --- Candidate: timed interview ---
    mine = [a for a in call("GET", "/assignments", token=candidate) if a["id"] == assignment["id"]]
    session = call("POST", f"/assignments/{mine[0]['id']}/start", token=candidate)
    print(f"5. Candidate    started; server deadline {session['expires_at']} ({session['seconds_remaining']} s left); "
          f"sees {len(session['questions'])} questions with fields {sorted(session['questions'][0])}")
    plan = {}
    for n, shown in enumerate(session["questions"]):
        full = detail["questions"][n]
        last = n == len(session["questions"]) - 1 and n > 0
        kind = "unanswered" if last else ["correct", "vague", "wrong"][n % 3]
        text = {"correct": full["reference_answer"], "vague": VAGUE, "wrong": WRONG, "unanswered": ""}[kind]
        plan[shown["id"]] = kind
        if text:
            call("PUT", f"/assignments/{assignment['id']}/answers/{shown['id']}", {"text": text}, candidate)
    resumed = call("GET", f"/assignments/{assignment['id']}/session", token=candidate)
    print(f"   Answers saved: {len(resumed['answers'])} of {len(session['questions'])}; "
          f"after a reload the deadline is unchanged: {resumed['expires_at'] == session['expires_at']}")
    finished = call("POST", f"/assignments/{assignment['id']}/finish", token=candidate)
    print(f"6. Finished     status {finished['status']}")

    # --- Evaluator: Evidence Desk ---
    desk = wait("evaluation", lambda: call("GET", f"/assignments/{assignment['id']}/evidence-desk", token=evaluator),
                lambda d: d["assignment"]["evaluation_status"] in ("done", "failed"))
    summary = desk["assignment"]
    print(f"7. Evaluation   {summary['evaluation_status']}; rubric score {summary['score']} "
          f"({summary['answered']} of {summary['question_count']} answered)\n\n8. Evidence Desk")
    for item in desk["items"]:
        q, answer, ev = item["question"], item["answer"], item["evaluation"]
        print(f"\n   Q{q['position']} ({plan[q['id']]} answer): {q['text']}")
        if not answer:
            print("      not answered - scores 0")
            continue
        print(f"      answer:   {answer['text'][:110]}{'...' if len(answer['text']) > 110 else ''}")
        if ev["status"] == "failed":
            print(f"      evaluation failed: {ev['error']}")
            continue
        print(f"      score:    {ev['score']}   {ev['summary']}")
        for r in ev["rubric_results"]:
            where = f" [{cite(r['citations'][0])}]" if r["citations"] else ""
            print(f"      rubric {r['point']}: {r['verdict']:12} {q['rubric'][r['point'] - 1][:70]}{where}")
        for o in ev["observed"][:2]:
            print(f"      observed: {o['text'][:90]} [{cite(o['citations'][0])}]")
        for c in ev["candidate_claims"][:2]:
            print(f"      claimed:  {c['claim'][:70]} -> {c['status']}")
        for text in ev["inferences"][:1]:
            print(f"      inferred: {text[:90]}")
        p = ev["provenance"]
        print(f"      provenance: commit {p['commit_sha'][:10]}, {len(p['chunks'])} chunks, judged by {p['provider']}/{p['model']}"
              f"{' (fallback)' if p['fallback_used'] else ''}")
    print(f"\nOpen it in the browser: http://localhost:5173/assignments/{assignment['id']}/evidence (sign in as evaluator@demo.local)")


if __name__ == "__main__":
    main()
