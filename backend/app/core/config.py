"""Application settings, loaded from the repo-root .env file."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Values come from environment variables, then from .env."""

    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: str
    jwt_secret: str
    access_token_minutes: int = 60
    demo_mode: bool = True

    # Ingestion
    allowed_git_hosts: str = "github.com"
    allow_local_repos: bool = False
    local_repo_root: Path = ROOT / "data" / "demo_repos"
    max_files: int = 2000
    max_repo_mb: int = 100
    max_file_kb: int = 1024
    ingest_timeout_s: int = 600

    # Embeddings and vector store
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    # Names the recipe that turns text into a vector (pooling, normalisation, input format).
    # An index built with a different model or version is stale and must be re-embedded.
    embedding_version: str = "mean-l2-v1"
    embedding_batch_size: int = 16
    embedding_max_tokens: int = 256  # all-MiniLM-L6-v2 was trained on inputs up to 256 tokens
    chroma_url: str = ""  # empty = embedded store under data/chroma

    # LLM: primary first, fallback only when the primary is unavailable
    llm_primary_provider: str = "gemini"
    llm_primary_model: str = "gemini-flash-lite-latest"
    llm_fallback_provider: str = "ollama"  # empty = no fallback
    llm_fallback_model: str = "llama3.2"
    llm_local_only: bool = False  # true = skip Gemini, use Ollama directly
    llm_max_retries: int = 1
    gemini_api_key: str = ""
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    gemini_timeout_s: float = 45
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_timeout_s: float = 180

    # Uploaded resumes. Kept outside the source tree; a Docker volume in Compose.
    upload_root: Path = ROOT / "data" / "uploads"
    max_upload_mb: int = 5

    # Invitation email (Resend). Without a key and a sender, assigning still works and reports "not sent".
    resend_api_key: str = ""
    email_from: str = ""  # e.g. "SkillTrace <interviews@your-domain.com>", on a domain verified in Resend
    app_base_url: str = "http://localhost:5173"  # where candidates open the app; used for links in emails

    # true = also log prompts, queries and provider error bodies (developer machines only)
    log_diagnostics: bool = False


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings object."""
    return Settings()
