"""One error type for everything the API reports to the user."""
from typing import Any


class AppError(Exception):
    """An expected failure. `detail` is shown to the user; `diagnostics` only reaches the log."""

    status = 400
    code = "error"

    def __init__(self, detail: str, *, diagnostics: dict[str, Any] | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        self.diagnostics = diagnostics or {}
