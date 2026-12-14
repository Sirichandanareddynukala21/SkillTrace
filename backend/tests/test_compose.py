"""The Compose file: services, health checks, persistence and container-to-container URLs."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
SERVICES = COMPOSE["services"]


def test_services_have_health_checks() -> None:
    assert set(SERVICES) == {"db", "chroma", "ollama", "backend", "frontend"}
    assert all("healthcheck" in SERVICES[name] for name in ("db", "chroma", "ollama", "backend"))
    assert SERVICES["backend"]["depends_on"] == {
        "db": {"condition": "service_healthy"}, "chroma": {"condition": "service_healthy"}}
    assert SERVICES["frontend"]["depends_on"] == {"backend": {"condition": "service_healthy"}}


def test_data_lives_in_named_volumes() -> None:
    assert {"pgdata", "chroma_data", "ollama_data", "app_data"} <= set(COMPOSE["volumes"])
    assert "pgdata:/var/lib/postgresql/data" in SERVICES["db"]["volumes"]
    assert "chroma_data:/data" in SERVICES["chroma"]["volumes"]
    assert "ollama_data:/root/.ollama" in SERVICES["ollama"]["volumes"]
    # Uploaded resumes default to /srv/data/uploads, inside this volume.
    assert any(v.startswith("app_data:/srv/data") for v in SERVICES["backend"]["volumes"])


def test_containers_talk_by_service_name_not_localhost() -> None:
    backend = SERVICES["backend"]["environment"]
    assert "@db:5432/" in backend["DATABASE_URL"] and backend["CHROMA_URL"] == "http://chroma:8000"
    assert backend["OLLAMA_BASE_URL"] == "${DOCKER_OLLAMA_BASE_URL:-http://ollama:11434/v1}"  # overridable
    assert SERVICES["frontend"]["environment"]["BACKEND_URL"] == "http://backend:8010"
    assert not any("localhost" in str(v) or "127.0.0.1" in str(v) for v in backend.values())


def test_ports_and_no_secrets_in_images() -> None:
    assert SERVICES["db"]["ports"] == ["${POSTGRES_PORT:-5433}:5432"]
    assert SERVICES["backend"]["ports"] == ["${BACKEND_PORT:-8010}:8010"]
    assert SERVICES["frontend"]["ports"] == ["5173:5173"]
    assert SERVICES["ollama"]["profiles"] == ["ollama"]  # optional: the host's Ollama can be used instead
    ignored = (ROOT / ".dockerignore").read_text().split()
    assert "env_file" not in SERVICES["frontend"]  # RESEND_API_KEY and the other secrets reach the backend only
    assert ".env" in ignored  # never copied into an image; passed at run time through env_file
    for dockerfile in ("backend/Dockerfile", "frontend/Dockerfile"):
        text = (ROOT / dockerfile).read_text()
        assert "API_KEY" not in text and "JWT_SECRET" not in text
