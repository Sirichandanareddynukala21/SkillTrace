# SkillTrace AI

Checks whether a candidate really built the project they submit: it reads the repository, asks questions
only the author can answer, and checks every answer against the code. The full specification is in
`SkillTrace_AI_Master_Prompt.md`.

**Built so far:** Phase 0 (sign-in, roles, app shell), Phase 1 (the AI foundation: repository ingestion,
code search, grounded answers with file-and-line citations) and Phase 2 (assessments, generated questions,
the timed interview, evaluation and the Evidence Desk). Originality analysis, commit-history analysis and
the final authenticity verdict come in later phases.

## Quick start

Needs Docker Desktop (running, with 8 GB of memory) and a [Gemini API key](https://aistudio.google.com/apikey).

```bash
git clone https://github.com/Sirichandanareddynukala21/SkillTrace.git
cd SkillTrace
cp .env.example .env     # open .env and set GEMINI_API_KEY and JWT_SECRET (openssl rand -hex 32)
make up                  # the first build takes several minutes
```

Open http://localhost:5173/signin and sign in as `evaluator@demo.local` or `candidate@demo.local`, password
`Demo@123`. Stop with `make down`. If port 5173 is taken, set `FRONTEND_PORT` in `.env` to a free port (and
`APP_BASE_URL` to match) and open that port instead. Details: [Run with Docker](#run-with-docker).

## Architecture

```
 Browser ──► frontend (Vite, :5173) ──/api──► backend (FastAPI, :8010)
                                                 │
        ┌────────────────────┬───────────────────┼──────────────────────┬─────────────────────┐
        ▼                    ▼                   ▼                      ▼                     ▼
  PostgreSQL (:5433)   ChromaDB (:8001)   MiniLM embeddings       Gemini API            Ollama (:11435)
  users, repositories, vectors, one       (inside the backend)    primary LLM           fallback LLM
  files, chunk text,   collection per                             (hosted, needs key)   (local)
  audit log            repository
```

### Data flow: from a repository link to a cited answer

```
 POST /api/repos {url}
   │  1. validate     HTTPS + allow-listed host only; resolve HEAD commit (git ls-remote)
   │  2. clone        shallow, into a temporary folder; hooks, prompts and stored credentials disabled
   │  3. filter       tracked files only; drop secrets (.env, keys), generated, vendored, binary, oversized
   │  4. chunk        tree-sitter: functions / methods / classes; leftovers as module chunks;
   │                  other languages as 60-line windows; Markdown by heading
   │  5. store        chunk text + repository/commit/file/lines → PostgreSQL
   │  6. embed        MiniLM vectors → ChromaDB (collection tagged with model@version)
   ▼  7. clean up     temporary clone deleted, whether ingestion succeeded or failed
 status: pending → processing → completed | partially_completed | failed

 POST /api/repos/{id}/explain {question}
   │  1. BM25 keyword search (top 20)  ┐
   │  2. vector search (top 20)        ├─► Reciprocal Rank Fusion (k = 60) ─► drop overlapping chunks ─► top 5
   │  3. prompt = rules + evidence (file, line numbers, code) + question
   │  4. Gemini ──(timeout / 429 / 5xx)──► Ollama
   │  5. validate JSON; one repair attempt; drop citations that point outside the evidence
   ▼  6. audit log: chunk ids, provider, model, prompt hash
 answer + claims (observed | inferred) + citations (file:start-end) + the evidence itself
```

There is no reranker: the fused ranking is final.

### Phase 2: assessment, interview, evaluation

Phase 2 adds no AI machinery of its own. It calls the Phase 1 services (retrieval, the LLM interface,
chunk provenance) and stores what they produce.

```
              Evaluator                                    Candidate
                  │                                            │
   Assessment API (/api/assessments, /api/questions)   Interview API (/api/assignments/…)
                  │                                            │
                  └───────────────────┬────────────────────────┘
                                      ▼
        PostgreSQL: assessments, questions, assignments, answers, evaluations, audit_log
                                      │
                                      ▼
                          Phase 1 AI foundation
          BM25 + MiniLM ─► RRF ─► evidence ─► Gemini (Ollama fallback) ─► validated JSON
                                      │
                    questions + rubrics │ evaluations
                                      ▼
              provenance: repository, commit, chunk, file, line range
```

**Assessment workflow (evaluator).** Create a draft on a ready repository → generate questions → review
each question with its rubric and the code it came from (edit, remove, regenerate) → publish → assign
candidates by email. A published assessment is locked.

- *How a question is written:* a substantial function or class in the project's own source is picked as
  the seed (tests, docs and build scripts are skipped; seeds take turns between files). Related source
  chunks are fetched with the existing hybrid retrieval. Only that evidence goes to the LLM, which returns
  a question, a reference answer and a 2–3 point rubric. A question that does not name anything in its
  evidence is rejected and another seed is tried.
- *The mix for eight questions:* implementation ×2, execution flow ×2, file responsibility ×2, design
  reasoning ×1, cross-file ×1, at easy/medium difficulty (mostly easy, never hard).
- *Publishing checks:* the repository is ready and its index is current, there is at least one question,
  and every question has a rubric and evidence that still exists.

**Interview workflow (candidate).** Assigned interview → Start (the server sets the deadline) → one
question at a time, with Previous/Next and autosave → Finish, or the deadline passes.

- The candidate sees the question text and the file it is about. Never the rubric, the reference answer
  or any code, and an assignment gives no access to the repository.
- Time is decided by the server: `expires_at` is set at start and every save is checked against the
  server clock. The browser countdown is display only. A late save is refused, the session is closed, and
  whatever was saved in time is evaluated. Refreshing or reopening resumes the same session and deadline.
- One attempt per assignment. Finishing twice changes nothing.

**Evaluation workflow.** When an interview ends, each answer is judged in the background against the
question, its rubric, and repository evidence (the question's own chunks plus chunks retrieved with the
answer text).

- The judge marks every rubric point *met*, *partial*, *missed* or *contradicted*, quoting the candidate's
  words. **The score is computed in code**: met = 1, partial = 0.5, others 0, as a percentage. An
  interview's score is the mean over all its questions; an unanswered question scores 0.
- The result keeps three things apart: **observed** (what the cited code shows), **candidate claimed**
  (each claim marked supported, contradicted or unverifiable) and **inference** (the judge's reasoning).
- Before anything is stored: citations outside the evidence are dropped; an "observed" fact left without
  a citation is moved to inference; a quote the candidate did not write earns no credit.
- The **Evidence Desk** shows, per question: the question, the answer, the evaluation, the code, and
  provenance. Selecting a statement highlights its lines and draws a trace to them.
- If the LLM is unavailable, the evaluation is marked failed (answers are kept) and can be run again.

## Services and ports

| Service | Host port | In Docker it is reached at | Data volume |
|---|---|---|---|
| Frontend (Vite) | 5173 | – | – |
| Backend (FastAPI) | 8010 | `http://backend:8010` | `app_data` (embedding model cache) |
| PostgreSQL 16 | 5433 | `db:5432` | `pgdata` |
| ChromaDB | 8001 | `http://chroma:8000` | `chroma_data` |
| Ollama | 11435 | `http://ollama:11434` | `ollama_data` (pulled models) |

Host ports are set in `.env`. They avoid the usual defaults (5432, 8000, 11434) so the stack can run beside
other projects and beside an Ollama installed on the host.

## Prerequisites

- Docker Desktop with at least 8 GB of memory given to Docker.
- A Gemini API key (https://aistudio.google.com/apikey).
- For host mode and tests only: Node 20+, `make`, and Python 3.11 or [uv](https://docs.astral.sh/uv/).

## Run with Docker

```bash
cp .env.example .env        # then set GEMINI_API_KEY and JWT_SECRET
make up                     # builds and starts everything, waits until healthy (first build: several minutes)
make ollama-pull            # once: downloads the fallback model (about 2 GB) into the Ollama container
make docker-health          # every row should say ok
```

Open http://localhost:5173/signin. Demo accounts (password `Demo@123`): `evaluator@demo.local`,
`candidate@demo.local`, `admin@demo.local`. The admin account opens the System health page.

| Task | Command |
|---|---|
| Stop (data kept) | `make down` |
| Follow logs | `make logs` |
| Service status | `make ps` |
| Stop and delete all data | `make docker-reset` |
| Validate the Compose file | `make compose-check` |

On Windows PowerShell, use the same `docker compose` commands the Makefile wraps:
`docker compose up -d --build --wait`, `docker compose exec ollama ollama pull llama3.2`,
`docker compose down`, `docker compose down -v`.

The first ingestion downloads the embedding model (all-MiniLM-L6-v2, about 90 MB) into the `app_data` volume. After that,
ingestion and search work without internet; only cloning from GitHub and Gemini need a connection.

### Run on the host instead

`make demo` runs the backend and frontend directly on your machine, with only PostgreSQL in Docker. In this
mode ChromaDB is embedded (files in `data/chroma`) and Ollama is whatever `OLLAMA_BASE_URL` points at.
Windows: `scripts\demo.ps1`. Stop the Docker stack first (`make down`), since both use ports 8010 and 5173.

## LLM setup: Gemini first, Ollama as fallback

The whole app talks to one interface, `app/services/llm.py`. Both providers are reached over the
OpenAI-style chat API, and every reply records which provider and model produced it.

| Situation | What happens |
|---|---|
| Gemini answers | Its answer is used. |
| Gemini times out, is unreachable, or returns 429 / 5xx | Retried `LLM_MAX_RETRIES` times, then Ollama is tried. |
| Gemini rejects the key (401/403), the request (400) or the model name (404) | Error shown. No fallback: Ollama cannot fix a configuration mistake. |
| The model's JSON is invalid | One repair attempt on the same provider, then an error. No fallback. |
| Both providers fail | HTTP 503 with a plain message; details go to the log. |
| `LLM_LOCAL_ONLY=true` | Gemini is skipped; Ollama is used directly. |

**Gemini.** Put the key in `.env` as `GEMINI_API_KEY`. It is only ever read by the backend; the browser never
sees it. Choose a model your key can use and set `LLM_PRIMARY_MODEL`; `.env.example` shows the command that
lists them. A listed model can still be unavailable: when this was built, the larger flash models were
returning "high demand" errors and `gemini-flash-lite-latest` was serving, so that is the default.

**Ollama.** The fallback only works once a model is pulled.

- Docker Ollama (default): `make ollama-pull`. On macOS, Docker cannot use the GPU, so answers are slow.
- Host Ollama (faster on a Mac): install Ollama, run `ollama pull llama3.2`, then in `.env` set
  `DOCKER_OLLAMA_BASE_URL=http://host.docker.internal:11434/v1` and remove `ollama` from `COMPOSE_PROFILES`.

Check both providers with real calls, including a forced fallback:

```bash
make docker-llm-check       # backend in Docker
make llm-check              # backend on the host
```

## End-to-end RAG demo

```bash
make rag-demo URL=https://github.com/pallets/itsdangerous Q="How does the signer verify a signature?"
```

It signs in as the demo evaluator, ingests the repository, and prints the evidence that was sent to the
model, the answer, each claim with its citations, and which provider answered.

The same thing over the API (all routes need a sign-in token; a repository is visible only to its owner, to
an admin, and to the evaluator or candidate of an assessment on it):

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/repos` | `{url}` starts ingestion (202). The same commit again returns the existing repository (200). |
| GET | `/api/repos`, `/api/repos/{id}` | Your repositories; status, stage, progress, counts, skipped and failed files |
| GET | `/api/repos/{id}/search?q=&k=5&commit=` | Hybrid search with file, lines, code and which retriever found each result |
| GET | `/api/repos/{id}/chunks/{chunk_id}` | One chunk |
| POST | `/api/repos/{id}/explain` | `{question}` → grounded answer with citations |
| POST | `/api/repos/{id}/reindex` | Re-embed stored chunks with the current embedding model (owner or admin) |
| GET | `/api/health` | Database, disk, vector store, embedding model, Gemini, Ollama |

Phase 2 (evaluator = the evaluator who wrote the assessment, or an admin):

| Method | Path | Who | Purpose |
|---|---|---|---|
| POST, GET | `/api/assessments` | evaluator | Create a draft; list your assessments |
| GET, PATCH | `/api/assessments/{id}` | evaluator | Detail with questions and their evidence; edit a draft |
| POST | `/api/assessments/{id}/generate-questions` | evaluator | Write the missing questions in the background (`?replace=true` starts over) |
| PATCH, DELETE | `/api/questions/{id}` | evaluator | Edit wording or rubric; remove (draft only) |
| POST | `/api/questions/{id}/regenerate` | evaluator | Replace with a new question from another part of the code |
| POST | `/api/assessments/{id}/publish`, `/archive` | evaluator | Open for assignment; close |
| POST | `/api/assessments/{id}/assign` | evaluator | `{candidate_email}` → assignment; emails the invitation (`invite_status`, `invite_error`) |
| POST | `/api/assignments/{id}/send-invitation` | evaluator | retry an invitation email that failed |
| GET | `/api/assignments` | both | Candidates: their own. Evaluators: those of their assessments, with scores |
| POST | `/api/assignments/{id}/start` | candidate | Start or resume; returns the session |
| GET | `/api/assignments/{id}/session` | candidate | Status, server time, seconds left, questions and saved answers |
| PUT | `/api/assignments/{id}/answers/{question_id}` | candidate | Save or replace one answer |
| POST | `/api/assignments/{id}/finish` | candidate | Submit and start evaluation |
| GET | `/api/assignments/{id}/evidence-desk` | evaluator | Questions, answers, evaluations, evidence, provenance |
| POST | `/api/assignments/{id}/evaluate`, `/api/answers/{id}/evaluate` | evaluator | Run evaluation again |
| GET | `/api/evaluations/{id}` | evaluator | One evaluation |

A request for something that belongs to someone else gets 404; a request from the wrong role gets 403.

### Database entities

| Table | Holds |
|---|---|
| `users` | Accounts and roles |
| `repositories`, `repo_files`, `code_chunks` | Ingested repositories, their files, and chunk text with commit, file and lines |
| `assessments` | Title, repository, duration, question count, status (draft / published / archived) |
| `questions` | Text, type, difficulty, rubric, reference answer, and the chunk ids it is grounded in |
| `assignments` | Candidate ↔ assessment, status (assigned / in_progress / completed / expired), server-side start and deadline, score |
| `answers` | One per assignment and question |
| `evaluations` | Rubric verdicts, score, observed / claimed / inferred, evidence chunk ids, provenance |
| `audit_log` | Every LLM-backed step with model, prompt hash and chunk ids |

Migrations: `0001` initial schema, `0002` provenance columns, `0003` embedding version, `0004` Phase 2.

### Screens

| Role | Routes |
|---|---|
| Evaluator | `/resumes`, `/resumes/:id`, `/dashboard`, `/repositories`, `/repositories/:id`, `/assessments`, `/assessments/new`, `/assessments/:id`, `/assignments`, `/evaluations`, `/assignments/:id/evidence` |
| Candidate | `/dashboard`, `/my-resume`, `/interviews`, `/completed`, `/interviews/:id` |
| Admin | `/health` |

## Run the Phase 2 workflow

In the browser (http://localhost:5173/signin, password `Demo@123`):

1. Sign in as `evaluator@demo.local`. Repositories → add a public GitHub link → wait for **Ready**.
2. Assessments → New assessment → pick the repository → Create assessment.
3. Generate questions. Review each one (Show evidence), edit or regenerate if needed → Publish assessment.
4. Assign candidate: `candidate@demo.local`. The candidate is emailed an invitation (see below).
5. The candidate opens the emailed link (or signs in → Assigned → Open interview) → Start interview →
   answer → Finish. Signing in from the link returns to that interview; the clock starts only at Start.
6. Sign in as the evaluator → Results → Open Evidence Desk (rubric score and authenticity score).

Or the whole thing from the command line, with real LLM calls (about a minute):

```bash
make phase2-demo                                      # newest ready repository
make phase2-demo URL=https://github.com/owner/project # ingest this one first
```

## Resumes: compare with a job description and with GitHub projects

1. **The candidate uploads their resume** (candidate menu → My resume). PDF or Word `.docx`, up to
   `MAX_UPLOAD_MB` (default 5 MB). A newer upload becomes the current one; earlier ones are kept.
2. **It appears for the evaluators** under **Resumes uploaded** on the dashboard (and under Resumes), on
   its own within about 15 seconds. Every evaluator sees every uploaded resume.
3. **The evaluator compares it**, from the row: **With JD**, or **With JD + GitHub**. The job
   description is pasted or uploaded (PDF/DOCX) at that moment; it is not kept in a library. GitHub
   project links are read from the resume (its text and its hyperlinks) and can be edited, up to 3.
4. **The result, in detail:**
   - *Tech stack:* every technology named in the JD or the resume, as a table: in the JD / on the resume
     (with the resume's words) / in the GitHub code (with file and lines) / result.
   - *Requirements:* each JD requirement as matched, partly or missing, with the words of the resume it
     rests on and a one-line reason.
   - *Resume claims against the code:* what the resume says the candidate built, marked shown in the code,
     code shows otherwise, or not found, each with file-and-line references that open the cited code.
   - *How each project is built:* framework, dependencies, database, API, key logic and so on, each with
     the code that shows it, plus languages by lines of code.
   - *Two scores, computed in code, not by the model:* **JD match** = requirements met (partly counts
     half); **Resume backed by GitHub code** = claims shown in the code (not found counts half, contradicted
     counts zero - the same formula as interview authenticity).

How it works: Gemini (through the existing LLM layer, with the Ollama fallback) reads the JD and the
resume, then, per repository, the resume's technologies and claims next to code found by the existing
hybrid retrieval. GitHub projects are read with the existing ingestion, so they also appear under
Repositories for the evaluator who ran the comparison; a first comparison with a new project takes as
long as ingesting it. What the model returns is checked before it is stored: a resume quote must really
be in the resume, and a code citation must lie inside the evidence the model was shown. A requirement
"matched" on a quote the resume does not contain becomes missing; a technology or claim "found" without
a valid citation becomes not found; an uncited statement about a repository is dropped. A repository
that cannot be read is reported on its own and does not fail the comparison.

Uploads: the file's name, declared type and actual contents are all checked; scans with no selectable
text, password-protected PDFs and damaged files are refused with a reason and nothing is stored. Text
is extracted once at upload (`pypdf` for PDF, the standard library for DOCX). Originals are kept
unchanged under `UPLOAD_ROOT` (default `data/uploads`, gitignored; in Docker `/srv/data/uploads`,
inside the `app_data` volume) with generated names, and are only reachable through the API. Resume
contents and filenames are never logged.

Sample data: the seed (run on every start) adds two sample resumes, marked **Sample data** in the table,
and one finished comparison titled "Backend Engineer (sample data)" so the result screens can be seen
before any real upload. Everything in it is invented, including the repository and its code; it was
not produced by a model. Extra sign-in: `sample.candidate@demo.local` (same password).

Access: candidates upload and see only their own resume; they cannot see the evaluators' table or any
comparison. Evaluators cannot upload a resume for a candidate.

| Method | Path | Role | What it does |
|---|---|---|---|
| POST | `/api/resumes?filename=` | candidate | upload own resume (file as the request body) |
| GET | `/api/resumes/mine` | candidate | own uploads, newest first |
| GET | `/api/resumes` | evaluator | each candidate's current resume, with the latest comparison |
| GET | `/api/resumes/{id}`, `…/file` | evaluator | resume text and comparison history; the original file |
| POST | `/api/documents/text?filename=` | evaluator | read the text of a JD file (nothing stored) |
| POST | `/api/resumes/{id}/comparisons` | evaluator | `{jd_title, jd_text, with_github, repo_urls}` → starts a comparison |
| GET | `/api/comparisons/{id}` | evaluator | status while running, then the full result |

## Invitation email (Resend)

Assigning a candidate emails them an invitation with an **Open Interview** button. The link is
`APP_BASE_URL/interviews/<assignment id>`: the normal candidate page, with no token in it. The candidate
signs in as usual and lands on that interview.

Setup:

1. Create an account at resend.com, verify a sending domain, and create an API key.
2. In `.env` set `RESEND_API_KEY`, `EMAIL_FROM` (an address on the verified domain, e.g.
   `SkillTrace <interviews@your-domain.com>`) and `APP_BASE_URL` (where candidates reach the app;
   `http://localhost:5173` for local development).
3. Restart the backend: `make restart` on the host, `make up` for Docker. Compose passes `.env` to the
   backend container only; the frontend container never receives the key.

Without a domain, Resend's test sender `onboarding@resend.dev` works but only delivers to the address
your Resend account was registered with.

Rules:

- The candidate must already have a SkillTrace account; an unknown email is rejected and nothing is sent.
- A candidate can be assigned to an assessment once; a second attempt creates nothing and sends nothing.
- The assignment is saved before the email is attempted and is never rolled back. If the email fails (or
  email is not configured), the evaluator sees "Candidate assigned, but the invitation email could not be
  sent" with the reason, the row shows **Email not sent**, and **Send email again** retries it. The
  candidate still sees the interview when they sign in.
- An invitation that was sent cannot be sent again, and none is sent once the interview has started.
- The API key is never logged or returned; candidate addresses are not logged either.

## Environment variables

All are documented in `.env.example`. The ones you are likely to touch:

| Variable | Meaning |
|---|---|
| `GEMINI_API_KEY` | Gemini key. Required unless `LLM_LOCAL_ONLY=true`. |
| `LLM_PRIMARY_MODEL`, `LLM_FALLBACK_MODEL` | Model names for Gemini and Ollama. |
| `LLM_LOCAL_ONLY` | `true` = Ollama only. |
| `GEMINI_TIMEOUT_S`, `OLLAMA_TIMEOUT_S`, `LLM_MAX_RETRIES` | Bounds on every LLM call. |
| `OLLAMA_BASE_URL` / `DOCKER_OLLAMA_BASE_URL` | Where Ollama is, for host mode / Docker mode. |
| `EMBEDDING_MODEL`, `EMBEDDING_VERSION` | Embedding model and recipe version. Changing either makes indexes stale; run `make reindex`. |
| `EMBEDDING_BATCH_SIZE`, `EMBEDDING_MAX_TOKENS` | Batch size and input length for embedding. The vector size is read from the model. |
| `MAX_FILES`, `MAX_REPO_MB`, `MAX_FILE_KB`, `INGEST_TIMEOUT_S` | Ingestion limits. |
| `ALLOWED_GIT_HOSTS` | Hosts a repository link may use. |
| `UPLOAD_ROOT`, `MAX_UPLOAD_MB` | Where uploaded resumes are kept, and the size limit per file. |
| `RESEND_API_KEY`, `EMAIL_FROM` | Resend key and sender for invitation emails. Empty = no email is sent. |
| `APP_BASE_URL` | Public address of the frontend, used for links in emails. |
| `LOG_DIAGNOSTICS` | `true` adds prompts and queries to the logs. Off by default. |

## Persistence and re-indexing

- PostgreSQL holds users, repositories, files, chunk text and the audit log. ChromaDB holds only vectors.
- `make down` keeps all volumes; `make docker-reset` deletes them.
- Every index is tagged `model@version` (for example `sentence-transformers/all-MiniLM-L6-v2@mean-l2-v1`),
  on the repository row and on its Chroma collection. Vectors from two models are never mixed.
- If the configured model or version differs from an index's tag, or the vectors are missing, the index is
  **stale**: `index_status` shows `stale`, and search and explain refuse it with the command to fix it.
- Rebuild stale indexes with `make reindex` (host) or `make docker-reindex` (Docker), or one repository with
  `POST /api/repos/{id}/reindex`. Submitting the same commit again also rebuilds it. Reindexing re-embeds
  the chunk text already in PostgreSQL: nothing is cloned again, and chunk ids, commit, files and
  ownership are unchanged. The old vectors are only replaced once all new ones are computed.
- Changing the chunker (not the embedding model) changes chunk boundaries, so that needs a fresh submission.

## Retrieval benchmark

`make benchmark` compares five methods on a fixed fixture repository (`experiments/rq1_retrieval/`,
43 chunks, 22 answerable questions of five kinds plus 3 the repository cannot answer). Every method uses
the app's own chunker, fusion and duplicate suppression. A second question set covers a real repository
(`pallets/itsdangerous` at a pinned commit, 180 chunks, 19 questions); see the header of `run.py`.

Questions with a correct chunk in the top k (these are hit counts, not confidence values):

| Method | Fixture @1 | @3 | @5 | @10 | MRR | Real repo @1 | @3 | @5 | @10 | MRR |
|---|---|---|---|---|---|---|---|---|---|---|
| A. BM25 only | 13/22 | 16 | 18 | 20 | 0.68 | 7/19 | 9 | 12 | 14 | 0.47 |
| B. CodeBERT only | 1/22 | 5 | 5 | 8 | 0.14 | 0/19 | 0 | 0 | 2 | 0.01 |
| C. CodeBERT + BM25 | 4/22 | 9 | 12 | 17 | 0.35 | 3/19 | 5 | 6 | 12 | 0.26 |
| D. MiniLM only | 18/22 | 21 | 22 | 22 | 0.89 | 9/19 | 13 | 13 | 17 | 0.59 |
| E. MiniLM + BM25 (in use) | 14/22 | 21 | 22 | 22 | 0.80 | 11/19 | 12 | 15 | 16 | 0.65 |

Tried and not adopted, because none improved both repositories: fewer candidates per retriever, a BM25
score floor, adding the symbol name to the embedded text, and embedding long chunks in segments.

## Logs

One JSON object per line (`make logs`): ingestion start/finish/failure with counts, retrieval timing and hit
counts, each LLM call with provider, model, latency and token usage, every fallback, and a request id that
ties one RAG request together. API keys, tokens, source code, questions and answers are not logged unless
`LOG_DIAGNOSTICS=true`; keys are redacted even then.

## Tests

```bash
make test                   # backend (pytest) and frontend (Vitest); PowerShell: scripts\test.ps1
```

The backend suite uses SQLite, an in-memory Chroma, a small fake embedder and mocked HTTP for the LLM
providers, so it needs no Docker, no API key and no model download. The frontend suite drives the
evaluator and candidate flows through the real screens against an in-memory stand-in for the API.
`make llm-check`, `make rag-demo` and `make phase2-demo` are the manual checks against the real services.

## Known limitations

- **Retrieval still misses some questions.** On the real-repository set, 4 of 19 questions do not get a
  correct chunk in the top 5: mostly questions whose answer sits deep inside a long function (the
  embedding model reads only the first 256 tokens of a chunk) or where tests and docs outrank the source.
- Fusion can demote a correct chunk that only one retriever found: MiniLM alone puts the right chunk first
  more often on the small fixture than the fused ranking does. Fusion wins on the larger real repository.
- A question the repository cannot answer still retrieves the nearest chunks; it is the LLM step that
  reports insufficient evidence.
- The benchmark is small (41 questions, two repositories, Python and JavaScript only).
- Only public GitHub repositories (by default) and no .zip upload yet.
- The clone is shallow and temporary, so commit history is not analysed yet.
- No reranker and no LLM response cache.
- **Question and evaluation quality depend on the LLM.** They are checked for grounding and structure, not
  for being good questions. The local fallback model (`llama3.2`) is noticeably weaker than Gemini.
- **The rubric score is not the master prompt's Knowledge or Authenticity score.** The three checks
  (found in the code / means the same / matches how it works), the authenticity verdict, originality and
  commit analysis are not built.
- One attempt per assignment; no adaptive follow-up questions; no per-question time limit.
- Typing is autosaved about 1.5 seconds after the last keystroke, so closing the tab within that window
  loses those last characters.
- No telemetry (pastes, tab switches) and no proctoring of any kind.
- A session past its deadline is closed the next time anyone loads it or its list, not by a background job.
- Code on the Evidence Desk is plain monospace, without syntax colouring.
- Admins can use every evaluator API but have no evaluator screens.
- Docker Ollama on macOS runs on the CPU and is slow; use the host's Ollama for demos.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Health shows `llm_ollama` down, "Model … is not available" | `make ollama-pull` (Docker) or `ollama pull llama3.2` (host) |
| Health shows `llm_gemini` down | Check `GEMINI_API_KEY`, the model name and your connection |
| Answers say "No AI model is available" | Both providers failed; `make docker-llm-check` shows which and why |
| "Couldn't reach this repository" | The link must be a public `https://github.com/owner/project` |
| Port already in use | Change the port in `.env`, or stop the other program; `make down` before `make demo` |
| First ingestion sits at "Embedding 40%" | The embedding model is downloading (once, about 90 MB) |
| Search says the index "was built with …" or "is missing" | `make docker-reindex` (Docker) or `make reindex` (host) |
| Backend container restarts | `docker compose logs backend`; usually a missing `JWT_SECRET` in `.env` |
