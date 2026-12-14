# SkillTrace AI
#   Docker stack:  make up | down | logs | ps | docker-reset | ollama-pull | docker-health
#   Host mode:     make demo | reset | test | restart | health
#   AI checks:     make llm-check | rag-demo URL=... Q="..."
# Windows: use scripts/demo.ps1, scripts/reset.ps1, scripts/test.ps1
-include .env
BACKEND_PORT ?= 8010
FRONTEND_PORT ?= 5173
BIN := backend/.venv/bin

.PHONY: setup db migrate seed demo reset test restart health up down logs ps docker-reset ollama-pull \
	docker-health llm-check docker-llm-check rag-demo compose-check reindex docker-reindex benchmark phase2-demo
LLM_FALLBACK_MODEL ?= llama3.2

.env:
	cp .env.example .env

backend/.venv: backend/requirements.txt
	test -x $(BIN)/python || uv venv --seed --python 3.11 backend/.venv || python3.11 -m venv backend/.venv
	$(BIN)/python -m pip install -q -r backend/requirements.txt
	touch backend/.venv

frontend/node_modules: frontend/package-lock.json
	cd frontend && npm ci
	touch frontend/node_modules

setup: .env backend/.venv frontend/node_modules

db: .env
	docker compose up -d --wait db

migrate: setup db
	cd backend && .venv/bin/alembic upgrade head

seed: migrate
	$(BIN)/python scripts/seed_demo.py

# Starts everything and opens the sign-in page. Ctrl+C stops both servers.
demo: seed
	@trap 'kill 0' INT TERM; \
	(cd backend && .venv/bin/uvicorn app.main:app --port $(BACKEND_PORT)) & \
	(cd frontend && npm run dev -- --open /signin) & \
	wait

# Drops and recreates the database, then migrates and seeds.
reset: setup db
	docker compose exec -T db psql -U skilltrace -d postgres \
		-c "DROP DATABASE IF EXISTS skilltrace WITH (FORCE)" -c "CREATE DATABASE skilltrace"
	$(MAKE) seed

test: setup
	cd backend && .venv/bin/python -m pytest -q
	cd frontend && npm test

restart:
	-lsof -ti tcp:$(BACKEND_PORT) -ti tcp:5173 | xargs kill
	$(MAKE) demo

health:
	BACKEND_PORT=$(BACKEND_PORT) $(BIN)/python scripts/health_check.py

# ---- Docker stack: everything in containers ----

# Build and start every service, and wait until each is healthy.
up: .env
	docker compose up -d --build --wait
	@echo "Open http://localhost:$(FRONTEND_PORT)/signin   (first time only: make ollama-pull)"

down:
	docker compose down

logs:
	docker compose logs -f --tail=100

ps:
	docker compose ps

# Stops the stack and deletes its data: database, vector index, pulled models, model cache.
docker-reset:
	docker compose down -v

# Downloads the fallback model into the ollama_data volume. Needed once.
ollama-pull:
	docker compose exec ollama ollama pull $(LLM_FALLBACK_MODEL)

docker-health:
	docker compose exec backend python ../scripts/health_check.py

compose-check:
	docker compose config -q && echo "Compose file is valid"

# ---- AI checks (real provider calls) ----

llm-check: setup
	$(BIN)/python scripts/llm_check.py

docker-llm-check:
	docker compose exec backend python ../scripts/llm_check.py

# Re-embed repositories whose vectors are missing or were built by another embedding model.
reindex: setup
	$(BIN)/python scripts/reindex.py

docker-reindex:
	docker compose exec backend python ../scripts/reindex.py

# Retrieval benchmark: BM25, CodeBERT and MiniLM, alone and fused. Downloads both models once.
benchmark: setup
	$(BIN)/python experiments/rq1_retrieval/run.py

# make rag-demo URL=https://github.com/owner/project Q="How does login work?"
rag-demo:
	BACKEND_PORT=$(BACKEND_PORT) python3 scripts/rag_demo.py "$(URL)" "$(Q)"

# The whole Phase 2 workflow over the real API: assessment, questions, interview, evaluation, Evidence Desk.
# make phase2-demo            (newest ready repository)   or   make phase2-demo URL=https://github.com/owner/project
phase2-demo:
	BACKEND_PORT=$(BACKEND_PORT) python3 scripts/phase2_demo.py "$(URL)"
