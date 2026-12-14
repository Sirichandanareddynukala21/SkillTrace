# Build context: the repository root (so scripts/ is available).
FROM python:3.11-slim

ENV PIP_NO_CACHE_DIR=1 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    HF_HOME=/srv/data/hf
# git: cloning repositories. curl: the container health check.
RUN apt-get update && apt-get install -y --no-install-recommends git curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv/backend
COPY backend/requirements.txt .
# CPU-only PyTorch first: the default x86 wheel bundles several GB of GPU libraries we cannot use.
RUN pip install torch==2.14.1 --index-url https://download.pytorch.org/whl/cpu \
    && pip install -r requirements.txt

COPY backend/ .
COPY scripts/ /srv/scripts/

EXPOSE 8010
# Migrate, make sure the demo users exist, then serve.
CMD ["sh", "-c", "alembic upgrade head && python ../scripts/seed_demo.py && exec uvicorn app.main:app --host 0.0.0.0 --port 8010"]
