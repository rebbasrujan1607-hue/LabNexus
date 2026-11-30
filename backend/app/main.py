"""FastAPI application entry point."""

from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
import logging

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi import Request
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.database import engine, initialize_database
from app.routes.health import router as health_router
from app.routes.users import router as users_router
from app.routes.dashboard import router as dashboard_router
from app.routes.laboratories import router as laboratories_router
from app.routes.computers import router as computers_router
from app.routes.faults import router as faults_router
from app.routes.repairs import router as repairs_router
from app.routes.knowledge import router as knowledge_router
from app.routes.diagnostics import router as diagnostics_router
from app.routes.examinations import router as examinations_router
from app.routes.voice import router as voice_router
from app.routes.solutions import router as solutions_router
from app.routes.monitoring import router as monitoring_router
from app.routes.readiness import router as readiness_router
from app.routes.analytics import router as analytics_router

def make_lifespan(database_engine: Engine, *, demo_mode: bool):
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        initialize_database(database_engine, demo_mode=demo_mode)
        yield

    return lifespan


settings = get_settings()
app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Campus laboratory health and exam readiness foundation API.",
    lifespan=make_lifespan(engine, demo_mode=settings.demo_mode),
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)
app.include_router(health_router)
app.include_router(users_router)
app.include_router(dashboard_router)
app.include_router(laboratories_router)
app.include_router(computers_router)
app.include_router(faults_router)
app.include_router(repairs_router)
app.include_router(knowledge_router)
app.include_router(diagnostics_router)
app.include_router(examinations_router)
app.include_router(voice_router)
app.include_router(solutions_router)
app.include_router(monitoring_router)
app.include_router(readiness_router)
app.include_router(analytics_router)


def _api_error(status_code: int, code: str, message: str, details: list[dict] | None = None) -> JSONResponse:
    error: dict = {"code": code, "message": message}
    if details:
        error["details"] = details
    return JSONResponse(status_code=status_code, content={"error": error})


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, exc: RequestValidationError):
    safe_errors = [
        {"location": [str(part) for part in error.get("loc", ())], "message": error.get("msg", "Invalid value."), "type": error.get("type", "value_error")}
        for error in exc.errors()
    ]
    return _api_error(422, "validation_error", "The request contains invalid fields.", safe_errors)


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(_request: Request, exc: StarletteHTTPException):
    if isinstance(exc.detail, dict):
        code = str(exc.detail.get("code", "request_error"))
        message = str(exc.detail.get("message", "The request could not be completed."))
    else:
        code = {400: "bad_request", 403: "forbidden", 404: "not_found", 409: "conflict"}.get(exc.status_code, "request_error")
        message = str(exc.detail)
    response = _api_error(exc.status_code, code, message)
    if exc.headers:
        response.headers.update(exc.headers)
    return response


@app.exception_handler(IntegrityError)
async def integrity_error_handler(_request: Request, _exc: IntegrityError):
    return _api_error(409, "database_conflict", "The operation conflicts with an existing record or data integrity rule.")


@app.exception_handler(SQLAlchemyError)
async def database_error_handler(_request: Request, exc: SQLAlchemyError):
    logging.getLogger("labnexus.api").exception("Database operation failed", exc_info=exc)
    return _api_error(503, "database_unavailable", "The database operation could not be completed.")


@app.exception_handler(Exception)
async def unexpected_error_handler(_request: Request, exc: Exception):
    logging.getLogger("labnexus.api").exception("Unexpected API error", exc_info=exc)
    return _api_error(500, "internal_error", "The request could not be completed.")
