"""End-to-end RAG demo over the HTTP API: ingest a repository, then ask a question about it.

Run:  make rag-demo URL=https://github.com/owner/project Q="How does login work?"
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any

API = os.environ.get("API_URL", f"http://localhost:{os.environ.get('BACKEND_PORT', '8010')}/api")
EMAIL, PASSWORD = os.environ.get("DEMO_EMAIL", "evaluator@demo.local"), os.environ.get("DEMO_PASSWORD", "Demo@123")


def call(method: str, path: str, body: dict[str, Any] | None = None, token: str | None = None) -> Any:
    request = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body else None)
    request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        sys.exit(f"{method} {path} failed ({error.code}): {json.load(error).get('detail')}")
    except OSError:
        sys.exit(f"The backend is not reachable at {API}. Start it with: make up (or make demo)")


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit('Usage: rag_demo.py <repository-url> "<question>"')
    source, question = sys.argv[1], sys.argv[2]
    token = call("POST", "/auth/login", {"email": EMAIL, "password": PASSWORD})["access_token"]
    key = "url" if source.startswith("http") else "local_path"
    repo = call("POST", "/repos", {key: source}, token)
    while repo["status"] in ("pending", "processing"):
        print(f"  {repo['stage'] or 'Queued'} {repo['progress']}%")
        time.sleep(2)
        repo = call("GET", f"/repos/{repo['id']}", token=token)
    print(f"\nRepository {repo['url']} at commit {repo['commit_sha'][:10]}: {repo['status']}")
    if repo["status"] == "failed":
        sys.exit(repo["error_message"])
    print(f"  {repo['stats']['files_indexed']} files, {repo['stats']['chunks']} chunks, "
          f"skipped {repo['stats']['skipped']}, failed {repo['stats']['failed_file_count']}")

    answer = call("POST", f"/repos/{repo['id']}/explain", {"question": question}, token)
    print(f"\nQuestion: {question}\n\nEvidence sent to the model:")
    for e in answer["evidence"]:
        print(f"  {e['rank']}. {e['file_path']}:{e['start_line']}-{e['end_line']} "
              f"{e['symbol_name'] or e['chunk_type']} (found by {', '.join(e['found_by'])})")
    print(f"\nAnswer: {answer['answer']}")
    if answer["insufficient_evidence"]:
        print("  (the model reported that the evidence is insufficient)")
    for claim in answer["claims"]:
        cited = ", ".join(f"{c['file_path']}:{c['start_line']}-{c['end_line']}" for c in claim["citations"])
        print(f"  [{claim['kind']}] {claim['text']} {('(' + cited + ')') if cited else ''}")
    llm = answer["llm"]
    if llm:
        print(f"\nProduced by {llm['provider']} / {llm['model']} in {llm['latency_ms']} ms"
              f"{' (fallback)' if llm['fallback_used'] else ''}; request {answer['request_id']}; "
              f"{answer['dropped_citations']} invalid citations dropped")


if __name__ == "__main__":
    main()
