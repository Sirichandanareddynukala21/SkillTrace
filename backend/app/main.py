"""FastAPI app: routers and error handlers."""
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

from app.api import admin, assessments, auth, health, interviews, repos, resumes
from app.core.errors import AppError
from app.core.logging import log, log_event, setup_logging


def create_app() -> FastAPI:
    """Build the application."""
    setup_logging()
    app = FastAPI(title="SkillTrace AI")
    for router in (health.router, auth.router, admin.router, repos.router, assessments.router, interviews.router,
                   resumes.router):
        app.include_router(router, prefix="/api")

    @app.exception_handler(RequestValidationError)
    async def invalid_input(_: Request, exc: RequestValidationError) -> JSONResponse:
        messages = [str(e["msg"]).removeprefix("Value error, ") for e in exc.errors()]
        return JSONResponse({"detail": " ".join(dict.fromkeys(messages)), "code": "invalid_input"}, status_code=422)

    @app.exception_handler(AppError)
    async def expected(_: Request, exc: AppError) -> JSONResponse:
        log_event("request_failed", logging.WARNING, code=exc.code, **exc.diagnostics)
        return JSONResponse({"detail": exc.detail, "code": exc.code}, status_code=exc.status)

    @app.exception_handler(OperationalError)
    async def database_down(_: Request, exc: OperationalError) -> JSONResponse:
        log.error("database_error", exc_info=exc)
        return JSONResponse({"detail": f"{health.DB_DOWN}, then try again.", "code": "database_down"}, status_code=503)

    @app.exception_handler(Exception)
    async def unexpected(_: Request, exc: Exception) -> JSONResponse:
        log.error("unhandled_error", exc_info=exc)
        detail = "The server hit an unexpected problem. Try again; if it repeats, check the backend log."
        return JSONResponse({"detail": detail, "code": "unexpected"}, status_code=500)

    return app


app = create_app()
