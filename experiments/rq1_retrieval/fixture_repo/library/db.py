"""Database connection."""
import sqlite3
import time

from library.config import load_settings

RETRY_DELAYS_SECONDS = (1, 2, 4, 8)


def connect() -> sqlite3.Connection:
    """Open the database named in the settings, waiting longer after each failed attempt."""
    settings = load_settings()
    last_error: Exception | None = None
    for delay in RETRY_DELAYS_SECONDS:
        try:
            return sqlite3.connect(settings["database_path"], timeout=5)
        except sqlite3.OperationalError as error:
            last_error = error
            time.sleep(delay)
    raise RuntimeError("The database did not become available") from last_error


def run_migrations(connection: sqlite3.Connection, statements: list[str]) -> None:
    """Apply each schema change once, inside a single transaction."""
    with connection:
        for statement in statements:
            connection.execute(statement)
