"""Settings read from the environment."""
import os


def load_settings() -> dict:
    """Collect configuration from environment variables, with safe defaults for local use."""
    return {
        "database_path": os.environ.get("LENDWELL_DB", "lendwell.sqlite3"),
        "mail_host": os.environ.get("LENDWELL_MAIL_HOST", "localhost"),
        "signing_key": os.environ.get("LENDWELL_SIGNING_KEY", "dev-only-key").encode(),
        "debug": os.environ.get("LENDWELL_DEBUG", "0") == "1",
    }
