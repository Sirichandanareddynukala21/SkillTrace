"""Structured JSON logs. Secrets are redacted; source code and answers are never logged by default."""
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

from app.core.config import get_settings

log = logging.getLogger("skilltrace")
_BEARER = re.compile(r"(Bearer\s+)[\w.\-~+/=]+", re.IGNORECASE)
_URL_PASSWORD = re.compile(r"(://[^:/\s]+:)[^@\s]+@")


def redact(text: str) -> str:
    """Remove configured secrets, bearer tokens and URL passwords from a log line."""
    settings = get_settings()
    for secret in (settings.gemini_api_key, settings.jwt_secret, settings.resend_api_key):
        if secret:
            text = text.replace(secret, "[redacted]")
    return _URL_PASSWORD.sub(r"\1[redacted]@", _BEARER.sub(r"\1[redacted]", text))


class JsonFormatter(logging.Formatter):
    """One JSON object per line."""

    def format(self, record: logging.LogRecord) -> str:
        data: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "event": record.getMessage(),
            **getattr(record, "fields", {}),
        }
        if record.exc_info:
            data["error"] = self.formatException(record.exc_info)
        return redact(json.dumps(data, default=str))


def setup_logging() -> None:
    """Attach the JSON handler once."""
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        log.addHandler(handler)
        log.setLevel(logging.INFO)
        log.propagate = False


def log_event(event: str, level: int = logging.INFO, **fields: Any) -> None:
    """Log an event with structured fields."""
    log.log(level, event, extra={"fields": fields})


def diag(**fields: Any) -> dict[str, Any]:
    """Fields that may contain private content; included only when LOG_DIAGNOSTICS=true."""
    return fields if get_settings().log_diagnostics else {}
