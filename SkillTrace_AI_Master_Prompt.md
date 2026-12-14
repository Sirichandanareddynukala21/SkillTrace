# SkillTrace AI: Master Build Prompt

> **How to use this file**
> 1. Create an empty project folder and open it in your AI coding tool (Claude Code, Cursor, Windsurf or GitHub Copilot agent).
> 2. Save this file in the folder as `PROMPT.md`.
> 3. Paste this as your first message: *"Read PROMPT.md completely. Confirm you understand it in 10 bullet points, then build Phase 0 only."*
> 4. After each phase works on your laptop, paste the kickoff line for the next phase from Section 16.
> 5. Using ChatGPT or another chat-only tool instead? Paste Sections 1 to 15 once, then ask for one phase at a time.

---

## 1. Your role and mission

You are a senior full-stack AI engineer and product designer. Build **SkillTrace AI**, a web application that checks whether a candidate really built the software project they submit.

SkillTrace AI reads the candidate's code repository, asks questions that only the real author could answer, and checks every answer against the actual code. It then gives an **Authenticity Score**, a **Knowledge Score**, a verdict and an evidence-backed report.

**One-line pitch:** A GitHub link proves someone has the code, not that they understand it. SkillTrace AI asks questions only the author can answer, and checks every answer against the code.

**Who uses it**

| Role | What they do |
|---|---|
| Evaluator (faculty member or recruiter) | Creates assessments, views repository insights, reads results and reports, makes the final decision |
| Candidate (student or job applicant) | Takes the timed interview about their own project |
| Admin | Manages users and settings, views system health |

**This is a final-year B.Tech major project.** It will be demonstrated live to a review panel, so it must run on one laptop, start with one command, work without internet, and never crash in front of reviewers.

---

## 2. Rules you must follow while building

1. **Build one phase at a time** (Section 15). Never start the next phase until the user says so.
2. **Keep the app runnable after every phase.** No broken imports, no half-built screens in the navigation.
3. **No placeholder code.** No `TODO`, `pass`, fake data or "implement later" in delivered files. Seeded demo data is allowed only behind `DEMO_MODE` (Section 13).
4. **Follow the stack in Section 3 exactly.** If you think a change is needed, explain why and ask first.
5. **Validate every LLM output** with a Pydantic model. Retry once on invalid JSON, then fall back safely.
6. **Offline first.** All models run locally. The internet is needed only to clone from GitHub and to call the GitHub API, and both must have offline fallbacks.
7. **Cross-platform.** Must run on Windows 11, macOS and Linux. Give commands for Windows PowerShell and for bash.
8. **Pin every dependency version** (`requirements.txt` with `==`, `package-lock.json` committed).
9. **Secrets live in `.env`**, never in code. Provide `.env.example`.
10. **Python:** type hints everywhere, small functions, short docstrings. **TypeScript:** strict mode, no `any`.
11. **Errors:** the user never sees a stack trace. Every error message says what went wrong and what to do next.
12. **Accessibility:** keyboard navigation, visible focus rings, colour contrast of at least 4.5:1, and full `prefers-reduced-motion` support.
13. **At the end of every phase, reply in this format:**
    - What I built (bullets)
    - Files created or changed
    - Commands to run (PowerShell and bash)
    - How to check it works (step-by-step clicks)
    - Known limitations
    - Suggested git commit message

---

## 3. Tech stack (fixed)

| Layer | Choice |
|---|---|
| Frontend | React + TypeScript + Vite |
| Styling | Tailwind CSS with the design tokens from Section 12 defined as CSS variables |
| Motion | **Motion** (formerly Framer Motion), imported from `motion/react` |
| UI primitives | Radix UI (dialog, tabs, tooltip, dropdown). shadcn/ui is fine as a starting point but must be restyled to Section 12 |
| Data fetching | TanStack Query (polling, caching) and Axios |
| Routing | React Router |
| Charts | Recharts for standard charts; hand-written SVG for the commit timeline and trace lines |
| Code display | Shiki with a custom light theme that matches Section 12 |
| Icons, toasts | lucide-react, sonner |
| Backend | Python 3.11, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2 + Alembic |
| Background jobs | FastAPI BackgroundTasks plus a `status` and `progress` column in the database. No Celery or Redis |
| Database | PostgreSQL 16 (Docker Compose) |
| Vector store | ChromaDB (persistent, embedded) plus a `rank_bm25` keyword index |
| Code parsing | `tree-sitter` with `tree-sitter-language-pack` (Python, JavaScript, TypeScript, Java); line windows for other files |
| Code embeddings | `microsoft/codebert-base` via Hugging Face `transformers`, mean pooling, L2-normalised |
| Answer similarity | `sentence-transformers/all-MiniLM-L6-v2` |
| LLM | **Ollama** running locally (`qwen2.5-coder:7b` by default, `llama3.2:3b` for 8 GB RAM laptops, or a newer equivalent). Optional cloud provider behind the same interface |
| Git analysis | GitPython, PyDriller, GitHub REST API |
| Originality | `datasketch` (MinHash LSH) |
| PDF reports | ReportLab |
| Auth | JWT (access token 60 min) with `passlib[bcrypt]`; roles: `candidate`, `evaluator`, `admin` |
| Testing | pytest + FastAPI TestClient (backend), Vitest (frontend units), Playwright (end-to-end) |
| Packaging | Docker Compose for PostgreSQL; `Makefile` plus `scripts/*.ps1` equivalents for Windows |

---

## 4. Folder structure

```
skilltrace-ai/
├── PROMPT.md
├── README.md
├── docker-compose.yml
├── Makefile                      # make demo | make reset | make test | make restart
├── scripts/
│   ├── demo.ps1  reset.ps1  test.ps1        # Windows equivalents
│   ├── seed_demo.py              # demo users + finished assessments
│   ├── warm_cache.py             # pre-runs demo repositories, fills LLM cache
│   └── health_check.py
├── backend/
│   ├── requirements.txt
│   ├── alembic/
│   ├── app/
│   │   ├── main.py               # app factory, routers, CORS, /health
│   │   ├── core/                 # config.py (settings), security.py (JWT), logging.py
│   │   ├── db/                   # session.py, models.py
│   │   ├── schemas/              # Pydantic request/response + LLM output models
│   │   ├── api/                  # auth.py repos.py assessments.py answers.py reports.py admin.py
│   │   ├── services/
│   │   │   ├── ingestion.py      # M1
│   │   │   ├── chunker.py        # M2
│   │   │   ├── embeddings.py     # M2
│   │   │   ├── retrieval.py      # M2 hybrid search
│   │   │   ├── insights.py       # M3
│   │   │   ├── originality.py    # M3
│   │   │   ├── questions.py      # M4
│   │   │   ├── evaluation.py     # M5
│   │   │   ├── scoring.py        # M6
│   │   │   ├── report_pdf.py     # M6
│   │   │   ├── audit.py          # M6
│   │   │   └── llm.py            # provider switch + cache + timeouts
│   │   └── prompts/              # question_gen.txt, judge.txt, followup.txt
│   └── tests/
├── frontend/
│   ├── package.json
│   └── src/
│       ├── styles/tokens.css     # Section 12 tokens
│       ├── motion/               # durations, easings, shared variants
│       ├── components/           # TraceLine, CheckTrace, EvidencePane, ScoreNumeral, ...
│       ├── pages/                # one folder per screen in Section 12.7
│       ├── api/                  # typed client + TanStack Query hooks
│       └── lib/
├── data/
│   ├── demo_repos/               # 3 pre-tested repositories as local copies
│   ├── chroma/                   # vector store (gitignored)
│   └── repos/                    # cloned repositories (gitignored)
└── experiments/                  # RQ1–RQ4 scripts and result CSVs (Phase 4)
```

---

## 5. The pipeline (end to end)

```
 GitHub URL or .zip
        │
        ▼
 [1] INGEST ─────── clone or unzip → filter → file manifest → save commit SHA
        │
        ├───────────────────────────────┐
        ▼                               ▼
 [2] KNOWLEDGE BASE               [3] REPOSITORY INSIGHTS
     tree-sitter chunks               tech stack, commit forensics,
     CodeBERT vectors → ChromaDB      authorship (git blame), fork check,
     BM25 keyword index               originality vs. other submissions,
     import graph                     style consistency → scores C, O, S
        │                               │
        ▼                               │
 [4] QUESTION GENERATION (RAG)          │
     rank seed chunks → retrieve        │
     context → LLM JSON → validate      │
     → 8 evidence-linked questions      │
        │                               │
        ▼                               │
 [5] TIMED INTERVIEW                    │
     answers + telemetry (time,         │
     pastes, tab switches),             │
     adaptive follow-up                 │
        │                               │
        ▼                               │
 [6] EVALUATION: three checks           │
     V_repo  found in the code          │
     V_sem   means the same             │
     V_impl  matches how it works       │
     accept = all three pass            │
        │                               │
        ▼                               ▼
 [7] SCORING AND REPORT ◄───────────────┘
     Knowledge K, Authenticity A, verdict
     → results screen, PDF report, audit log
```

Every stage writes its progress (0–100) and a human-readable stage name to the database, so the UI can show live progress.

---

## 6. Features

Priority: **P0** = must work by Review 2, **P1** = must work by Review 3, **P2** = final review, **Stretch** = only if time allows.

### 6.1 Core features

| # | Feature | Priority | Done when |
|---|---|---|---|
| F1 | Sign in with roles (JWT) | P0 | Evaluator, candidate and admin each land on their own home screen |
| F2 | Submit a repository by GitHub URL or .zip upload | P0 | Both paths ingest; invalid or private links show a clear error |
| F3 | Live ingestion progress | P0 | Stage name, percentage and counters (files, functions, commits) update every 2 s |
| F4 | Technology stack detection and file tree | P0 | Insights page shows languages by share of lines and detected frameworks |
| F5 | Hybrid code search | P0 | Typing "where is the password hashed" returns the right function in the top 5 for a demo repo |
| F6 | RAG question generation | P0 | 8 questions, each naming a real file or function and linked to evidence chunks |
| F7 | Timed interview | P1 | One question at a time, per-question timer, progress, autosave of drafts |
| F8 | Three-check answer evaluation | P1 | Each answer shows pass or fail for V_repo, V_sem and V_impl with reasons |
| F9 | Knowledge Score and Authenticity Score | P1 | Both 0–100, computed exactly as in Section 9 |
| F10 | Verdict | P1 | "Verified", "Needs review" or "Not verified", with the evaluator able to override and add a note |
| F11 | Commit history and coding pattern analysis | P1 | Commit timeline, bulk-upload flag, authorship split, style consistency |
| F12 | Strengths and weaknesses | P1 | Grouped by module and question type, in plain sentences |
| F13 | PDF evaluation report | P1 | Download contains scores, verdict, insights, and every question with answer, checks and evidence code |

### 6.2 Advanced features (what makes this project stand out)

| # | Feature | Priority | Done when |
|---|---|---|---|
| A1 | Evidence tracing | P1 | Clicking an answer draws a trace line to the exact highlighted code lines it was judged against |
| A2 | Cross-submission originality check | P1 | New repository is compared with every stored repository; closest match and overlap shown side by side |
| A3 | Fork and bulk-upload detection | P1 | GitHub fork flag and "one commit added over 70% of the code" flag appear on the insights page |
| A4 | Per-member questions for team projects | P1 | With a GitHub username given, questions are drawn mostly from code that person authored (git blame) |
| A5 | Adaptive follow-up questions | P1 | A vague answer triggers one follow-up; strong answers raise the difficulty |
| A6 | Integrity telemetry | P1 | Time per answer, paste count and tab switches are logged and shown in the report, never auto-failing anyone |
| A7 | Offline local-AI mode | P0 | With Wi-Fi off, the full flow works on the demo repositories |
| A8 | Audit trail and reproducibility | P1 | Each assessment stores commit SHA, model names, prompt hashes, retrieved chunk IDs and all scores |
| A9 | Demo mode | P0 | `DEMO_MODE=true` returns cached LLM responses instantly and identically (Section 13) |
| A10 | Evaluator batch view | P2 | Compare all candidates, sort by score, export CSV |
| A11 | Voice answers | Stretch | Candidate speaks; `faster-whisper` transcribes locally |
| A12 | AI-generated code indicator | Stretch | Heuristic signals shown as "Indicator, not proof" |

---

## 7. Module specifications

### M1 Ingestion (`services/ingestion.py`)

- Accept a public GitHub URL (`https://github.com/{owner}/{repo}`) or a `.zip` upload.
- Clone the **full history** with GitPython into `data/repos/{repo_id}`. Store the HEAD commit SHA.
- For a `.zip`, extract safely (block path traversal), and set `has_git_history = false`.
- If cloning fails and the URL matches a folder in `data/demo_repos/`, use the local copy (offline fallback).
- Ignore: `.git`, `node_modules`, `venv`, `.venv`, `env`, `dist`, `build`, `target`, `__pycache__`, `.next`, lock files, `*.min.js`, images, fonts, binaries, and files over 1 MB. Respect `.gitignore` (use `pathspec`).
- Limits in config: `MAX_FILES=2000`, `MAX_REPO_MB=100`. Over the limit: stop with "This repository is larger than the demo limit of 2,000 files."
- Save a manifest row per file: path, language, line count, sha256.
- Progress stages: `Cloning` → `Reading files` → `Chunking` → `Embedding` → `Analysing history` → `Ready`.

### M2 Knowledge base (`chunker.py`, `embeddings.py`, `retrieval.py`)

- **Chunking:** tree-sitter extracts functions, methods and classes for Python, JavaScript, TypeScript and Java. Other code: 60-line windows, 10-line overlap. Markdown: split by heading. Skip chunks under 3 lines.
- **Chunk metadata:** `chunk_id, repo_id, file_path, start_line, end_line, symbol_name, chunk_type (function|class|window|doc), language, imports`.
- **Embeddings:** CodeBERT, input = `file_path + "\n" + code`, truncated to 512 tokens, mean pooling over the last hidden state, L2-normalised. Batch size 16. Cache the model in memory once at startup.
- **Storage:** one ChromaDB collection per repository (`repo_{id}`), with metadata. The same `chunk_id` is the primary key in PostgreSQL.
- **Keyword index:** BM25 over identifier-split tokens (`camelCase` and `snake_case` split into words). Persist with pickle per repository.
- **Hybrid search:** take the top 20 from each, merge with Reciprocal Rank Fusion (`k = 60`), return the top `k` (default 5).
- **Import graph:** parse imports to build a file graph; file importance = 0.5 × normalised in-degree + 0.3 × normalised size + 0.2 × candidate authorship share.

### M3 Repository insights (`insights.py`, `originality.py`)

- **Tech stack:** parse `requirements.txt`, `pyproject.toml`, `package.json`, `pom.xml`, `build.gradle`; map known packages to frameworks (Flask, Django, FastAPI, React, Express, Spring Boot and so on). Language share by lines.
- **Commit forensics (PyDriller):** commit count, active days, first and last commit dates, lines added per commit, commit message quality (share of messages longer than 3 words that are not "update" or "first commit"). `bulk_upload = largest single commit adds more than 70% of all lines`.
- **Authorship:** `git blame` per file gives each author's share of lines. Match the candidate by GitHub username or email.
- **Fork check:** GitHub REST `GET /repos/{owner}/{repo}` gives `fork`, `parent.full_name` and `created_at`. Cache the response; if offline, mark it "not checked".
- **Originality:** MinHash (128 permutations) over token 5-grams per file, stored in a `datasketch` LSH index across all repositories, plus chunk-embedding cosine similarity. Output the closest repository, its similarity percentage and the matching chunk pairs.
- **Style consistency:** per file, naming style mix (camelCase vs snake_case), comment density and average function length. S = 100 minus scaled variance across files. Always labelled as an indicator.
- **Sub-scores (0–100):**
  - `C` (commit and authorship) = 0.5 × candidate's share of lines (0–100) + 0.3 × min(active_days / 14, 1) × 100 + 0.2 × (0 if bulk_upload else 100). For a solo project with no username match, use the share of the top author.
  - `O` (originality) = 100 − highest similarity percentage to any other repository (or to the fork parent)
  - `S` (style consistency) as above

### M4 Question generation (`questions.py`)

1. Rank chunks by file importance (M2). Skip config, tests, migrations, generated files and chunks under 5 lines. If a candidate GitHub username is given, prefer chunks they authored (A4).
2. Pick 8 seed chunks spread across at least 3 files.
3. For each seed, retrieve 3–5 related chunks (callers, callees, same file) as context.
4. Ask the LLM for one question per seed using `prompts/question_gen.txt` (below). Temperature 0. JSON only.
5. **Validate:** the question must mention at least one real identifier or file path from the evidence, and the reference answer must not contradict the evidence. If it fails, regenerate up to 2 times, then use the next seed.
6. **Mix of 8:** 2 architecture or flow, 2 function-level, 1 design reason, 1 change ("what would you change to add X"), 1 debugging, 1 tech stack or configuration.
7. The candidate sees the file and function name, **never the code**.

`prompts/question_gen.txt`:

```
You are a technical interviewer verifying that a candidate built this project.
Use ONLY the code context below. Do not use outside knowledge about the project.

CONTEXT:
{chunks, each as: [chunk {id}] {file_path} lines {start}-{end}\n{code}}

Write ONE {question_type} question at {difficulty} difficulty that only the
person who wrote this code can answer well. Mention the relevant file or
function name. Do not quote code in the question. Keep it under 45 words.

Return JSON only:
{
  "question": "string",
  "type": "architecture|function|design|change|debugging|stack",
  "difficulty": "easy|medium|hard",
  "key_identifiers": ["string"],
  "reference_answer": "string, 2-4 sentences, grounded in the context",
  "evidence_chunk_ids": ["string"]
}
```

**Adaptive follow-up (A5):** if an answer scores below 50 or has fewer than 15 words, generate one follow-up with `prompts/followup.txt` (for example "You mentioned validation. Which file performs it, and what happens when it fails?"). A follow-up counts as part of the same question. After 2 strong answers in a row, the next question's difficulty goes up one level.

### M5 Evaluation (`evaluation.py`)

For each answer `a` with question evidence `E` and reference answer `r`:

| Check | User-facing name | How | Pass when |
|---|---|---|---|
| V_repo | Found in the code | Hybrid-search the answer text; also scan the answer for key identifiers and file names | Top 5 results overlap `E`, **or** the answer names at least 1 key identifier |
| V_sem | Means the same | Cosine similarity of MiniLM embeddings of `a` and `r` | Similarity ≥ `0.55` |
| V_impl | Matches how it works | LLM judge with `prompts/judge.txt` sees only `E`, the question and `a` | correctness ≥ 6 **and** no contradictions |

`accept(a) = V_repo AND V_sem AND V_impl`

`prompts/judge.txt`:

```
You grade a candidate's answer ONLY against the code evidence below.
Ignore grammar, spelling and English fluency. Judge technical meaning only.
A claim that the evidence does not support is "unsupported".

EVIDENCE:
{chunks with file paths and line numbers}

QUESTION: {question}
ANSWER: {answer}

Return JSON only:
{
  "correctness": 0-10,
  "specificity": 0-10,
  "supported_claims": [{"claim": "string", "evidence": "file:start-end"}],
  "contradictions": [{"claim": "string", "evidence": "file:start-end", "why": "string"}],
  "missing_points": ["string"],
  "explanation": "string, max 2 sentences, plain language"
}
```

The `supported_claims[].evidence` line ranges drive the evidence-tracing animation (A1), so they must be real ranges inside `E`. Discard any range outside `E`.

### M6 Scoring, report and audit (`scoring.py`, `report_pdf.py`, `audit.py`)

See Section 9 for formulas. The PDF uses the same colours and typeface as the UI (Section 12) and contains: cover with verdict and both scores, repository insights summary, per-question pages (question, answer, three checks, judge explanation, evidence code with line numbers and highlighted lines), integrity telemetry, audit details (commit SHA, model versions, timestamps).

The audit log records every step: `ingest_started`, `ingest_done`, `questions_generated`, `answer_submitted`, `answer_evaluated`, `scored`, `report_downloaded`, `verdict_overridden`.

### M7 Frontend
See Section 12.

---

## 8. LLM layer (`services/llm.py`)

- One interface: `generate_json(prompt: str, schema: type[BaseModel], *, temperature=0.0) -> BaseModel`.
- Providers: `ollama` (default, uses the Ollama JSON format option) and `openai_compatible` (optional, any OpenAI-style endpoint). Chosen by `LLM_PROVIDER` in `.env`.
- **Cache:** key = sha256(model + prompt). Stored in the `llm_cache` table. Always read the cache first when `DEMO_MODE=true`; otherwise use it when the same prompt repeats.
- **Timeout** 60 s, **1 retry**, then raise a typed `LLMUnavailable` error that callers turn into a friendly message or a cached fallback.
- Log model name, prompt hash, latency and token counts to the audit log.

---

## 9. Scoring

For each question `i`:
- `I_i` = 1 if the answer names a key identifier, else 0
- `cos_i` = MiniLM cosine similarity between answer and reference answer (0–1)
- `J_i` = judge correctness (0–10)
- `w_i` = 1 for easy, 1.5 for medium, 2 for hard

```
s_i            = 100 × (0.2 × I_i + 0.3 × cos_i + 0.5 × J_i / 10)
Knowledge K    = Σ(w_i × s_i) / Σ(w_i)
Authenticity A = 0.5 × K + 0.2 × C + 0.2 × O + 0.1 × S        (with git history)
Authenticity A = 0.6 × K + 0.3 × O + 0.1 × S                  (zip upload, no history)

Verdict: A ≥ 75 → "Verified"   |   50 ≤ A < 75 → "Needs review"   |   A < 50 → "Not verified"
```

All weights and thresholds live in `core/config.py` so they can be tuned without code changes. The evaluator can override the verdict with a required note; both the original and the override are kept.

---

## 10. Database schema (PostgreSQL)

| Table | Columns |
|---|---|
| `users` | id (uuid), name, email (unique), password_hash, role, github_username, created_at |
| `repositories` | id, owner_id, source_type (`github`/`zip`), url, commit_sha, has_git_history, primary_language, file_count, loc, status, stage, progress, error_message, created_at, ingested_at |
| `repo_files` | id, repo_id, path, language, loc, sha256 |
| `code_chunks` | id, repo_id, file_path, start_line, end_line, symbol_name, chunk_type, language, content_hash |
| `repo_insights` | repo_id (pk), tech_stack (jsonb), commit_stats (jsonb), authorship (jsonb), fork_info (jsonb), originality (jsonb), style (jsonb), score_c, score_o, score_s |
| `assessments` | id, repo_id, candidate_id, evaluator_id, candidate_github, status (`created`/`in_progress`/`completed`), started_at, finished_at, knowledge_score, authenticity_score, verdict, verdict_override, override_note |
| `questions` | id, assessment_id, position, parent_question_id (for follow-ups), text, type, difficulty, key_identifiers (jsonb), reference_answer, evidence_chunk_ids (jsonb), time_limit_s |
| `answers` | id, question_id, text, time_taken_s, paste_count, tab_switches, v_repo, v_sem, v_impl, sem_score, judge (jsonb), score, accepted, created_at |
| `audit_log` | id, assessment_id, event, payload (jsonb), model_name, prompt_hash, latency_ms, created_at |
| `llm_cache` | prompt_hash (pk), model, response (jsonb), created_at |

---

## 11. API contract

All routes are under `/api`, return JSON, and require a JWT except `/auth/*` and `/health`.

| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | `/auth/register` | public | `{name, email, password, role}` → user |
| POST | `/auth/login` | public | `{email, password}` → `{access_token, user}` |
| GET | `/auth/me` | any | Current user |
| POST | `/repos` | evaluator | JSON `{url}` or multipart `.zip` → `{repo_id, status}`; starts ingestion |
| GET | `/repos/{id}` | evaluator | Status, stage, progress, counters, error |
| GET | `/repos/{id}/insights` | evaluator | Stack, file tree, commit timeline, authorship, fork, originality, style |
| GET | `/repos/{id}/search?q=&k=5` | evaluator | Hybrid search results with file, lines, score, code |
| GET | `/repos/{id}/chunks/{chunk_id}` | evaluator | Code of one chunk with line numbers |
| GET | `/repos/{id}/originality` | evaluator | Closest repository and matching chunk pairs |
| POST | `/assessments` | evaluator | `{repo_id, candidate_email, candidate_github?}` → assessment |
| GET | `/assessments` | evaluator, candidate | List (evaluators see theirs; candidates see assigned ones) |
| POST | `/assessments/{id}/start` | candidate | Generates questions, returns the first |
| GET | `/assessments/{id}/next` | candidate | Next question (adaptive) or `{done: true}` |
| POST | `/answers` | candidate | `{question_id, text, time_taken_s, paste_count, tab_switches}` → `{next}` |
| POST | `/assessments/{id}/finish` | candidate | Runs evaluation and scoring in the background |
| GET | `/assessments/{id}/result` | evaluator | Scores, verdict, per-question checks, judge output, evidence ranges |
| POST | `/assessments/{id}/override` | evaluator | `{verdict, note}` |
| GET | `/assessments/{id}/report.pdf` | evaluator | PDF download |
| GET | `/admin/users` | admin | User list |
| GET | `/health` | public | `{db, chroma, codebert, minilm, llm, disk}` each `ok`/`down` with details |

---

## 12. Motion UI design concept: "The Evidence Desk"

### 12.1 Idea

SkillTrace AI is a verification tool, so its interface should feel like a careful reviewer's desk, not a flashy dashboard. The one memorable thing is the **trace**: a single ink line that visibly connects a question, the candidate's answer and the exact lines of code that prove or disprove it. Everything else stays quiet so the trace and the evidence stand out.

Three principles:
1. **Evidence first.** Every number on screen can be clicked back to the code it came from.
2. **Motion shows relationships and changes, nothing else.** If an animation doesn't show what connects to what or what just changed, remove it.
3. **Calm for the candidate, clear for the evaluator.** The interview is quiet and focused; the results are dense and precise.

### 12.2 Colour tokens (`styles/tokens.css`)

| Token | Hex | Use |
|---|---|---|
| `--paper` | `#F2F4F3` | App background (cool grey paper) |
| `--sheet` | `#FFFFFF` | Panes, the interview sheet, code background |
| `--graphite` | `#1E2933` | Main text, the trace line, primary buttons |
| `--pencil` | `#66737F` | Secondary text, line numbers |
| `--rule` | `#D5DBDF` | Dividers, borders, grid lines |
| `--marker` | `#F6D44C` | Evidence highlight behind code lines (used at 35% opacity) |
| `--verified` | `#1E7F68` | Passed checks, "Verified" |
| `--redpen` | `#C2412F` | Failed checks, flags, "Not verified", timer's last 20 seconds |
| `--review` | `#B7791F` | "Needs review" |

Light theme is the default because it projects clearly in review halls. Provide a dark "lightbox" theme as an option: background `#141B21`, sheet `#1B242C`, text `#E6EBEE`, marker `#E9C53A` at 30%, verified `#3FB896`, red pen `#E0604E`.

Colour carries meaning only: teal means passed, red pen means failed or flagged, marker yellow means "this is the evidence". No decorative gradients and no coloured shadows.

### 12.3 Typography

- **Schibsted Grotesk** (Google Fonts) for all interface text. It was drawn for a news publisher, which suits an investigative tool, and it has clear figures for scores.
- **JetBrains Mono** only for real code and file paths. Never use it for labels or decoration.
- Scale (ratio 1.25): 13 / 15 (body) / 19 / 24 / 30 / 38 / 48 / 64 px. Body line height 1.55; headings 1.15.
- Score numerals: 64 px, weight 700, tabular figures, letter-spacing −0.02em.
- Sentence case everywhere. No all-caps labels, no tiny labels stacked above headings.

### 12.4 Shape and layout

- Radius by hierarchy: app window and sheets 12 px; panes inside a sheet 0 px, separated by 1 px `--rule` dividers; chips and buttons fully rounded.
- One shadow only, for floating things (menus, dialogs): `0 8px 24px rgba(30, 41, 51, 0.12)`. Panes have no shadow.
- No grid of identical cards. Lists are tables or ruled rows.
- Content is left-aligned. The only centred screen is the candidate interview, a single 680 px column.
- Spacing scale: 4, 8, 12, 16, 24, 32, 48, 64.

```
Evaluator results: the Evidence Desk (desktop ≥ 1200 px)
┌──────────────────────────────────────────────────────────────────────┐
│ SkillTrace AI    Assessments   Repositories         Evaluator ▾      │
├──────────────────────────────────────────────────────────────────────┤
│ Verified         Knowledge 82      Authenticity 79     Download PDF  │
├───────────────────────────────┬──────────────────────────────────────┤
│ Q3 How does login check the   │ backend/app/auth.py                  │
│    password?                  │  14  def verify_password(plain, h):  │
│                               │  15 ██return bcrypt.checkpw(... ████ │
│ "It hashes the input with     │  16                                  │
│  bcrypt and compares it in ───┼──► 21 ██if not user or not verify_██ │
│  verify_password..."          │  22 ██    raise HTTPException(401)██ │
│                               │                                      │
│ ● Found in the code           │                                      │
│ ● Means the same              │                                      │
│ ● Matches how it works        │                                      │
├───────────────────────────────┴──────────────────────────────────────┤
│ Q1 ✓   Q2 ✓   Q3 ✓   Q4 ✗   Q5 ✓   Q6 ✓   Q7 ✗   Q8 ✓                │
└──────────────────────────────────────────────────────────────────────┘
  ██ = marker highlight     ───► = the trace line drawn on click

Candidate interview (single column, centred)
┌──────────────────────────────────────────────────────────────────────┐
│ ▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬░░░░░░░░░░░░░░░░░░░░ │ ← timer line
│                         Question 3 of 8                              │
│        How does login check the password? Refer to auth.py.          │
│                     [ backend/app/auth.py ]                          │
│        ┌────────────────────────────────────────────────┐            │
│        │ Your answer                                    │            │
│        └────────────────────────────────────────────────┘            │
│                                          [ Submit answer ]           │
└──────────────────────────────────────────────────────────────────────┘
```

On tablets and phones the Evidence Desk stacks: answer on top, evidence below, and the trace becomes a short vertical line with a "Jump to evidence" scroll.

### 12.5 Motion system (`src/motion/`)

| Token | Value | Use |
|---|---|---|
| `dur.micro` | 120 ms | Hover, focus, toggles |
| `dur.base` | 220 ms | Panels, question changes, chips |
| `dur.emphasis` | 420 ms | Verdict stamp, score count-up start |
| `dur.trace` | 700 ms | Drawing a trace line |
| `ease.standard` | `cubic-bezier(0.2, 0, 0, 1)` | Things entering or moving |
| `ease.exit` | `cubic-bezier(0.3, 0, 1, 1)` | Things leaving |
| `spring.layout` | stiffness 380, damping 32 | Layout changes (list reorder, file tree growth) |
| `stagger` | 60 ms, at most 6 items | Sequences only |

Rules:
- Animate only `transform`, `opacity` and SVG `pathLength`. Target 60 fps.
- One orchestrated moment per screen. No fade-up on every section, no hover lift on every row.
- Motion that answers a user action (opening, submitting, confirming) is always allowed.
- **Reduced motion:** with `prefers-reduced-motion: reduce`, replace every movement with a 120 ms opacity fade, show final numbers without counting, and draw trace lines instantly.
- Never block input during an animation. Every animation can be interrupted.

### 12.6 Signature motion moments

1. **Sign-in hero: the trace in action.** A real six-line code snippet sits beside the sign-in form. On load, a marker highlight sweeps across lines 3 to 4 (scaleX 0 → 1 from the left, 300 ms), then a graphite trace line draws (700 ms) to a sentence: "Answer matches auth.py, lines 3–4." Plays once, then rests. Headline: **"Prove you built it."** Subline: "SkillTrace AI asks questions only a project's author can answer, then checks every answer against the code."
2. **Ingestion: reading the repository.** A horizontal stage line (Cloning, Reading files, Chunking, Embedding, Analysing history) fills as stages complete; the current stage label breathes (opacity 0.6 ↔ 1, 1.6 s). Counters tick up as real numbers arrive from polling. Files appear in the file tree with `spring.layout`.
3. **Commit timeline: the seismograph.** When history loads, the commit timeline draws left to right as a single line (pathLength, 900 ms), with commit sizes as vertical ticks. A bulk-upload commit appears as one tall red-pen spike with a label.
4. **Interview: calm transitions.** The timer is a thin line draining along the top edge; it turns red pen for the last 20 seconds, with no pulsing or sound. On "Submit answer", the answer box shrinks into a small "Answer submitted" chip (220 ms, shared layout) and the next question slides up 16 px while fading in.
5. **Verdict reveal (the main moment, played once per assessment).** On the first opening of a result: for each question in the bottom strip, the three check dots fill in sequence along a short trace (Found in the code → Means the same → Matches how it works, 180 ms apart): teal fill for pass, a red-pen ✗ for fail. Then Knowledge and Authenticity count up (600 ms, ease-out), and the verdict word settles in like a stamp (scale 1.04 → 1, opacity 0 → 1, 420 ms). Total under 3 seconds; a "Skip" click jumps to the final state.
6. **Evidence tracing.** Clicking an answer (or any supported claim inside it) scrolls the code pane to the cited lines, sweeps the marker highlight across them, and draws an SVG trace from the claim to the first highlighted line (700 ms). Clicking a contradiction draws the trace in red pen. Hovering a line range in the judge's explanation previews the same lines with a soft highlight.
7. **Originality compare.** Two file columns side by side; matching chunk pairs connect with thin ribbons that draw in one after another (stagger 60 ms, at most 6, then "and 14 more").

Build these as reusable components: `TraceLine` (SVG path between two DOM elements; recalculates on resize and scroll), `MarkerHighlight`, `CheckTrace` (three dots on a line), `ScoreNumeral` (count-up with reduced-motion support), `VerdictStamp`, `StageLine`, `CommitSeismograph`, `TimerLine`, `EvidencePane` (Shiki code, line numbers, highlight ranges, scroll-to-range).

### 12.7 Screens

| # | Screen | Role | Key content |
|---|---|---|---|
| 1 | Sign in | all | Trace hero (moment 1), email and password, role-aware redirect |
| 2 | Assessments | evaluator | Ruled table: candidate, repository, status, Knowledge, Authenticity, verdict, date. Empty state: "No assessments yet. Add a repository to create your first one." Button: "New assessment" |
| 3 | New assessment | evaluator | Repository link or .zip, candidate email, optional GitHub username, demo repository picker. Button: "Create assessment" |
| 4 | Repository | evaluator | Ingestion progress (moment 2), then tabs: Overview (stack, counters), Files (tree + search), History (seismograph, authorship), Originality (moment 7) |
| 5 | My interviews | candidate | Assigned interviews with "Start interview" |
| 6 | Interview | candidate | Lobby with rules (time per question, what is logged), questions (moment 4), finish screen: "Interview submitted. Your evaluator will see the results." |
| 7 | Result | evaluator | The Evidence Desk (moments 5 and 6), strengths and weaknesses, telemetry, audit details, verdict override, "Download PDF" |
| 8 | Batch view | evaluator | Sortable comparison of all candidates, CSV export (P2) |
| 9 | System health | admin | Green or red per service with the exact fix ("Ollama is not running. Start it with: ollama serve") |

### 12.8 Interface copy rules

- Buttons say exactly what happens: "Create assessment", "Start interview", "Submit answer", "Download PDF". The resulting toast uses the same verb: "Assessment created", "Answer submitted".
- Errors say what happened and how to fix it: "Couldn't clone this repository. Check that the link is public, then try again." Never "Oops" or "Something went wrong".
- The three checks always use their plain names (Found in the code, Means the same, Matches how it works), with the technical names V_repo, V_sem and V_impl in a tooltip.
- Telemetry is described neutrally: "2 pastes, 1 tab switch". Never "cheating detected".

---

## 13. Demo mode and reliability

- `DEMO_MODE=true` in `.env`: all LLM calls read `llm_cache` first; demo repositories ingest from `data/demo_repos/`; temperature 0 everywhere.
- `make reset` (or `scripts/reset.ps1`): drop and recreate the database, run migrations, then `seed_demo.py` creates:
  - `evaluator@demo.local` / `Demo@123`, `candidate@demo.local` / `Demo@123`, `admin@demo.local` / `Demo@123`
  - two finished assessments on the same demo repository: one genuine (Verified) and one impostor (Not verified)
- `make demo`: starts PostgreSQL, checks Ollama, starts backend and frontend, opens the browser at the sign-in page.
- `scripts/warm_cache.py`: ingests every demo repository and generates and evaluates its questions once, so every demo run is instant.
- `/health` page must be fully green before a demo.
- All long operations run in the background and report progress; no request waits longer than 2 seconds.

---

## 14. Testing requirements

| Level | Tool | Must cover |
|---|---|---|
| Unit | pytest | chunker boundaries per language, ignore rules, RRF merge, scoring formulas, V_repo identifier match, LLM JSON validation and retry |
| API | pytest + TestClient | every endpoint, role checks, bad input returns 4xx with a clear message |
| No-model pipeline | pytest with a fake LLM provider | full flow from ingestion to report without Ollama |
| Frontend | Vitest | `ScoreNumeral`, `TraceLine` geometry, reduced-motion behaviour |
| End to end | Playwright | evaluator creates assessment → candidate answers 8 questions → evaluator opens result → PDF downloads |
| Edge cases | pytest | empty repository, over-limit repository, private or invalid URL, zip without git, repository with no README |

`make test` runs everything except Playwright; `make e2e` runs Playwright.

---

## 15. Build phases

### Phase 0: Foundations
- Monorepo structure from Section 4; Docker Compose for PostgreSQL; Alembic migrations for all tables in Section 10.
- FastAPI app with `/health`, JWT auth, roles, seed users.
- React app with design tokens, fonts, motion tokens, app shell, sign-in screen with the trace hero (moment 1), role-based routing.
- `Makefile` and PowerShell scripts: `demo`, `reset`, `test`.
- **Done when:** `make demo` starts everything; all three demo users can sign in and land on their own home screen; `/health` shows the database as `ok`.

### Phase 1: Ingestion, knowledge base, insights, first questions (Review 2)
- M1, M2, M3 (tech stack and file tree only), M4, LLM layer with cache and `DEMO_MODE`.
- Screens 2, 3 and 4 (Overview and Files tabs, with live code search); ingestion progress (moment 2).
- An evaluator-only "Preview questions" panel on the repository screen showing the 8 generated questions with their evidence.
- **Done when:** a demo repository ingests with live progress; search returns the right function; 8 valid questions appear, each linked to real code; everything works with Wi-Fi off.

### Phase 2: Interview and evaluation
- Screens 5 and 6 with timer, telemetry, draft autosave and adaptive follow-ups (moment 4).
- M5 three checks; Knowledge Score.
- Screen 7 first version: Evidence Desk with evidence tracing (moment 6) and the three checks per answer.
- **Done when:** a candidate completes an interview in one browser window while the evaluator sees per-question checks and traced evidence in another.

### Phase 3: Authenticity, report and audit (Review 3)
- M3 complete: commit forensics, seismograph (moment 3), authorship, fork check, originality (moment 7), style; per-member questions (A4).
- Authenticity Score, verdict, override, strengths and weaknesses, verdict reveal (moment 5).
- PDF report, audit log, `seed_demo.py` with genuine and impostor assessments, `warm_cache.py`.
- **Done when:** the full flow runs end to end; the copied demo repository shows the bulk-upload flag and a high originality match; the PDF downloads correctly.

### Phase 4: Experiments and batch view
- `experiments/` scripts for RQ1 (retrieval: Recall@5 and MRR for BM25, CodeBERT, MiniLM and hybrid), RQ2 (question specificity, RAG vs. README-only), RQ3 (genuine vs. impostor: accuracy, precision, recall, F1, ROC-AUC, plus each check switched off in turn), RQ4 (time per stage against repository size). Each writes a CSV and a PNG chart.
- Screen 8 batch view with CSV export.
- **Done when:** each script runs with one command and reproduces its CSV and chart.

### Phase 5: Hardening and polish (final review)
- Full test suite and Playwright E2E green; reduced-motion audit; keyboard and contrast audit; every error and empty state written per Section 12.8.
- Performance: ingestion of a 5,000-line repository in under 60 seconds on a 16 GB laptop; no screen jank (60 fps animations).
- README (setup on Windows and macOS, demo steps) and a short user manual.
- **Done when:** a fresh laptop can go from `git clone` to a working demo by following the README alone.

---

## 16. Phase kickoff lines (paste one at a time)

- **Phase 0:** "Read PROMPT.md completely. Confirm you understand it in 10 bullet points, then build Phase 0 only."
- **Phase 1:** "Phase 0 works. Build Phase 1 from PROMPT.md. Start with M1 and M2, show me how to test search, then do M3 basics and M4."
- **Phase 2:** "Phase 1 works. Build Phase 2 from PROMPT.md, including the evidence-tracing animation (Section 12.6, moment 6)."
- **Phase 3:** "Phase 2 works. Build Phase 3 from PROMPT.md, including the verdict reveal (moment 5) and the seeded genuine and impostor demo assessments."
- **Phase 4:** "Phase 3 works. Build Phase 4 from PROMPT.md: the four experiment scripts and the batch view."
- **Phase 5:** "Phase 4 works. Do Phase 5 from PROMPT.md: tests, accessibility, reduced motion, error states, README and user manual."
- **When something breaks:** "This failed: [paste the full error]. Find the cause, fix it without changing unrelated code, and tell me how to verify the fix."
