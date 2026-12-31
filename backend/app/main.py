"""FastAPI application entry point."""

from contextlib import asynccontextmanager
import asyncio
from collections.abc import AsyncIterator
import logging
from ipaddress import ip_address, AddressValueError
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi import Request
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.database import engine, initialize_database
from app.routes.health import router as health_router
from app.routes.staff import router as staff_router
from app.routes.complaints import router as complaints_router
from app.routes.common_faults import router as common_faults_router
from app.routes.dependencies import guard_existing_api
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
from app.schemas.voice import safe_voice_validation_details
from app.routes.solutions import router as solutions_router
from app.routes.monitoring import router as monitoring_router
from app.routes.readiness import router as readiness_router
from app.routes.analytics import router as analytics_router
from app.services.cloud_deployment import trusted_cloud_transport, verify_cloud_database
from app.services.signed_gateway import SignedGatewayMiddleware, claim_gateway_nonce
from app.services.hosted_connectivity import (
    probe_hosted_connectivity as probe_cloud_connectivity, format_connectivity_report,
)
from app.services import lab_scope  # Register request-scoped ORM access filters.
from app.services.common_faults import mark_startup
from app.services.preview_auth import basic_credentials_match
from app.services.public_demo import PUBLIC_QUERY_MAX_BYTES, PublicQueryRateLimiter, public_demo_route_allowed

def make_lifespan(database_engine: Engine, *, demo_mode: bool):
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        _app.state.hosted_cloud_ready = False
        current = get_settings()
        if current.is_hosted_cloud:
            if current.cloud_render_unverified_plan_diagnostic and (
                current.cloud_hosted_enabled or current.cloud_agent_enabled or current.cloud_student_enabled
            ):
                raise RuntimeError("Unverified Render plan diagnostic cannot activate hosted access.")
            if current.cloud_hosted_enabled and current.cloud_render_free_ingress:
                raise RuntimeError("Render Free active ingress is unverified; hosted activation is blocked.")
            if current.cloud_render_direct_pilot:
                if not current.direct_pilot_matches():
                    raise RuntimeError("Invalid direct pilot deployment.")
                try:
                    verify_cloud_database(database_engine, direct_pilot=True)
                except Exception:
                    raise RuntimeError("Pilot database readiness failed.") from None
                _app.state.hosted_cloud_ready = current.pilot_window_open()
            elif current.cloud_hosted_enabled:
                try:
                    verify_cloud_database(database_engine)
                except Exception:
                    raise RuntimeError("Hosted Cloud Mode readiness check failed; see deployment guide.") from None
                _app.state.hosted_cloud_ready = True
            elif current.cloud_connectivity_diagnostic:
                # Single read-only startup check; no route, readiness change,
                # migration, seed, or raw connection details. Opt-in only.
                report = await asyncio.to_thread(
                    probe_cloud_connectivity, database_engine,
                    expected_database=current.cloud_connectivity_expected_database,
                    expected_role=current.cloud_connectivity_expected_role,
                )
                logging.getLogger("uvicorn.error").info(
                    "LabNexus Phase 8B connectivity: %s",
                    format_connectivity_report(report),
                )
        else:
            initialize_database(database_engine, demo_mode=demo_mode)
        mark_startup()
        yield

    return lifespan


settings = get_settings()
if settings.is_cloud_runtime:
    logging.getLogger("uvicorn.access").disabled = True
public_query_limiter = PublicQueryRateLimiter()
app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Campus laboratory health and exam readiness foundation API.",
    lifespan=make_lifespan(engine, demo_mode=settings.demo_mode),
    docs_url=None if settings.public_demo_enabled or settings.is_cloud_runtime else "/docs",
    redoc_url=None if settings.public_demo_enabled or settings.is_cloud_runtime else "/redoc",
    openapi_url=None if settings.public_demo_enabled or settings.is_cloud_runtime else "/openapi.json",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=settings.is_cloud_runtime,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"] if settings.is_cloud_runtime else ["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Content-Type", "X-CSRF-Token", "X-LabNexus-Student-Access", lab_scope.WORKSPACE_HEADER] if settings.is_cloud_runtime else ["Content-Type", "Authorization"],
)


@app.middleware("http")
async def protect_preview(request: Request, call_next):
    """Require server-side Basic Auth for every preview route except the health probe."""
    if settings.public_demo_enabled and request.url.path in {"/docs", "/redoc", "/openapi.json"}:
        return JSONResponse(status_code=404, content={"error": {"code": "not_found", "message": "The requested resource was not found."}}, headers={"Cache-Control": "no-store"})
    if settings.public_demo_enabled and request.url.path.startswith("/api/"):
        if not public_demo_route_allowed(request.method, request.url.path):
            status = 403 if request.method != "GET" else 404
            code = "public_demo_read_only" if status == 403 else "public_demo_route_unavailable"
            message = "This public demonstration is read-only; database changes are disabled." if status == 403 else "The requested API route is not available in the public demonstration."
            return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}}, headers={"Cache-Control": "no-store"})
        if request.method == "POST":
            content_length = request.headers.get("content-length")
            if content_length is not None:
                try:
                    body_bytes = int(content_length)
                except ValueError:
                    return JSONResponse(status_code=400, content={"error": {"code": "invalid_content_length", "message": "The request size is invalid."}})
                if body_bytes < 0 or body_bytes > PUBLIC_QUERY_MAX_BYTES:
                    return JSONResponse(status_code=413, content={"error": {"code": "public_query_too_large", "message": "Public demonstration queries must be 16 KB or smaller."}})
            client = request.client.host if request.client else "unknown"
            allowed, retry_after = public_query_limiter.check(client, request.url.path)
            if not allowed:
                return JSONResponse(
                    status_code=429,
                    content={"error": {"code": "public_query_rate_limited", "message": "Too many demonstration queries. Please wait briefly and try again."}},
                    headers={"Retry-After": str(retry_after), "Cache-Control": "no-store"},
                )
    if settings.preview_auth_enabled and not (request.method == "GET" and request.url.path == "/api/health"):
        password = settings.preview_auth_password.get_secret_value()
        if not basic_credentials_match(
            request.headers.get("authorization"),
            settings.preview_auth_username,
            password,
        ):
            return JSONResponse(
                status_code=401,
                content={"error": {"code": "preview_auth_required", "message": "Authentication is required for the LabNexus preview."}},
                headers={
                    "WWW-Authenticate": 'Basic realm="LabNexus preview", charset="UTF-8"',
                    "Cache-Control": "no-store",
                },
            )
    return await call_next(request)


@app.middleware("http")
async def protect_lan_monitoring_boundary(request: Request, call_next):
    """When the backend listens on a LAN interface, expose only HTTPS agent APIs remotely."""
    current = get_settings()
    if not current.monitoring_lan_enabled or current.app_env.lower() == "test":
        return await call_next(request)
    peer_text = request.client.host if request.client else ""
    try:
        peer = ip_address(peer_text)
    except (AddressValueError, ValueError):
        peer = None
    local_request = bool(peer and peer.is_loopback)
    if peer and current.monitoring_lan_address:
        try:
            local_request = local_request or peer == ip_address(current.monitoring_lan_address)
        except (AddressValueError, ValueError):
            pass
    if not local_request and not current.monitoring_lan_enabled and peer and peer.is_private:
        # Only a same-machine reverse proxy may assert a loopback browser source.
        forwarded = request.headers.get("x-real-ip", "")
        try:
            local_request = ip_address(forwarded).is_loopback
        except (AddressValueError, ValueError):
            pass
    if not local_request:
        allowed_agent_paths = {"/api/agent/enroll", "/api/agent/heartbeat", "/api/agent/diagnostics",
                               "/api/agent/icons/check", "/api/agent/icons"}
        if request.method != "POST" or request.url.path not in allowed_agent_paths or request.url.scheme != "https":
            return JSONResponse(
                status_code=403,
                content={"error": {"code": "lan_access_restricted", "message": "Remote network access is limited to authenticated monitoring-agent traffic over HTTPS."}},
                headers={"Cache-Control": "no-store"},
            )
    return await call_next(request)


@app.middleware("http")
async def protect_cloud_boundary(request: Request, call_next):
    current = get_settings()
    if not current.is_cloud_runtime:
        return await call_next(request)

    def rejected(code, message):
        return JSONResponse(status_code=code, content={"error": {"code": "cloud_boundary", "message": message}})

    # Do not let Uvicorn normalize untrusted forwarding headers. This
    # boundary is the sole authority for hosted ingress.
    trusted = trusted_cloud_transport(request, current)
    if trusted:
        request.state.cloud_transport_verified = True
    origins = request.headers.getlist("origin")
    unsafe = request.method not in {"GET", "HEAD", "OPTIONS"}
    path = request.scope["path"]
    agent = path.startswith("/api/agent/")
    agent_paths = {"/api/agent/enroll", "/api/agent/heartbeat", "/api/agent/diagnostics", "/api/agent/report",
                   "/api/agent/icons/check", "/api/agent/icons"}
    enrollment_change = (request.method == "POST" and
                         (path == "/api/monitoring/devices" or path.endswith(("/setup", "/revoke", "/rotate"))))
    body_limit = {"/api/agent/report": 1024 * 1024, "/api/agent/diagnostics": 1024 * 1024, "/api/agent/icons": 720000}.get(path, 65536)
    if current.is_hosted_cloud and (
        not current.cloud_hosted_enabled or current.cloud_render_unverified_plan_diagnostic
        or (current.cloud_render_direct_pilot and not current.pilot_window_open())
        or not getattr(request.app.state, "hosted_cloud_ready", False)
    ):
        response = rejected(503, "Hosted Cloud Mode is inactive.")
    elif not trusted:
        response = rejected(403, "Cloud transport is not trusted.")
    elif not lab_scope.workspace_allowed(request):
        response = rejected(403, "Workspace unavailable for this operation.")
    elif agent and (not current.cloud_agent_enabled or path not in agent_paths or request.method != "POST"):
        response = rejected(403, "Cloud agent operations are disabled.")
    elif agent and (origins or request.headers.get("cookie") or request.url.query
                    or any(key.startswith("sec-fetch-") for key in request.headers)
                    or len(request.headers.getlist("authorization")) > 1
                    or request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json"):
        response = rejected(403, "Agent requests require direct non-browser JSON transport.")
    elif not agent and ((origins and origins != [current.app_public_base_url.rstrip("/")]) or (unsafe and not origins)):
        response = rejected(403, "A trusted HTTPS origin is required.")
    elif request.headers.get("sec-fetch-site", "same-origin") not in {"same-origin", "none"}:
        response = rejected(403, "Cross-site request rejected.")
    elif unsafe and path == "/api/monitoring/session":
        response = rejected(403, "Shared operator sessions are disabled in Cloud Mode.")
    elif enrollment_change and path.startswith("/api/monitoring/") and not current.cloud_agent_enabled:
        response = rejected(403, "Cloud device enrollment is disabled.")
    elif unsafe and (request.headers.get("transfer-encoding") or request.headers.get("content-encoding")
                     or len(request.headers.getlist("content-length")) > 1
                     or not request.headers.get("content-length", "0").isdigit()
                     or len(request.headers.get("content-length", "0")) > 8
                     or int(request.headers.get("content-length", "0")) > body_limit):
        response = rejected(413, "Request body is too large or has an unsupported framing.")
    else:
        # Bound actual bytes too; Content-Length is not proof of body size.
        try:
            chunks = []
            size = 0
            if unsafe:
                async with asyncio.timeout(15):
                    async for chunk in request.stream():
                        size += len(chunk)
                        if size > body_limit:
                            break
                        chunks.append(chunk)
            if size > body_limit:
                response = rejected(413, "Request body is too large.")
            else:
                if unsafe:
                    request._body = b"".join(chunks)
                response = await call_next(request)
        except TimeoutError:
            response = rejected(408, "Request timed out.")
        except Exception:
            logging.getLogger("labnexus.api").warning("Cloud request failed")
            response = rejected(500, "The request could not be completed.")
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Pragma"] = "no-cache"
    response.headers["Vary"] = "Cookie, Origin, Authorization"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


# Must run before all route, CORS and Cloud Mode middleware. The setting reader
# is evaluated per request, and only the authenticated envelope reaches them.
app.add_middleware(SignedGatewayMiddleware, settings_reader=lambda: get_settings(),
                   nonce_claim=lambda issued, nonce: claim_gateway_nonce(engine, issued, nonce))

app.include_router(health_router)
app.include_router(staff_router)
app.include_router(complaints_router)
app.include_router(common_faults_router, dependencies=[Depends(guard_existing_api)])
app.include_router(users_router, dependencies=[Depends(guard_existing_api)])
app.include_router(dashboard_router, dependencies=[Depends(guard_existing_api)])
app.include_router(laboratories_router, dependencies=[Depends(guard_existing_api)])
app.include_router(computers_router, dependencies=[Depends(guard_existing_api)])
app.include_router(faults_router, dependencies=[Depends(guard_existing_api)])
app.include_router(repairs_router, dependencies=[Depends(guard_existing_api)])
app.include_router(knowledge_router, dependencies=[Depends(guard_existing_api)])
app.include_router(diagnostics_router, dependencies=[Depends(guard_existing_api)])
app.include_router(examinations_router, dependencies=[Depends(guard_existing_api)])
app.include_router(voice_router, dependencies=[Depends(guard_existing_api)])
app.include_router(solutions_router, dependencies=[Depends(guard_existing_api)])
app.include_router(monitoring_router, dependencies=[Depends(guard_existing_api)])
app.include_router(readiness_router, dependencies=[Depends(guard_existing_api)])
app.include_router(analytics_router, dependencies=[Depends(guard_existing_api)])


def _api_error(status_code: int, code: str, message: str, details: list[dict] | None = None) -> JSONResponse:
    error: dict = {"code": code, "message": message}
    if details:
        error["details"] = details
    headers = {"Cache-Control": "private, no-store", "Pragma": "no-cache"} if get_settings().is_cloud_runtime else None
    return JSONResponse(status_code=status_code, content={"error": error}, headers=headers)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, exc: RequestValidationError):
    if get_settings().is_cloud_runtime:
        return _api_error(422, "validation_error", "The request contains invalid fields.")
    if _request.url.path == "/api/voice/interpret":
        details = safe_voice_validation_details(exc.errors())
        first = details[0]
        field = ".".join(first["location"])
        return _api_error(422, "validation_error", f"Voice request: {field}: {first['message']}", details)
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
    if get_settings().is_cloud_runtime:
        logging.getLogger("labnexus.api").warning("Cloud database operation failed")
    else:
        logging.getLogger("labnexus.api").exception("Database operation failed", exc_info=exc)
    return _api_error(503, "database_unavailable", "The database operation could not be completed.")


@app.exception_handler(Exception)
async def unexpected_error_handler(_request: Request, exc: Exception):
    if get_settings().is_cloud_runtime:
        logging.getLogger("labnexus.api").warning("Cloud request failed")
    else:
        logging.getLogger("labnexus.api").exception("Unexpected API error", exc_info=exc)
    return _api_error(500, "internal_error", "The request could not be completed.")


@app.get("/{frontend_path:path}", include_in_schema=False)
def serve_preview_frontend(frontend_path: str):
    """Serve built frontend files and React Router deep links in hosted previews."""
    if not (settings.preview_auth_enabled or settings.public_demo_enabled or settings.is_cloud_runtime):
        return _api_error(404, "not_found", "The requested resource was not found.")
    if frontend_path == "api" or frontend_path.startswith("api/"):
        return _api_error(404, "not_found", "The requested API route was not found.")

    root = Path(settings.frontend_dist_dir).resolve()
    index = root / "index.html"
    if not index.is_file():
        return _api_error(503, "preview_assets_unavailable", "The preview frontend is unavailable.")

    candidate = (root / frontend_path).resolve() if frontend_path else index
    if not candidate.is_relative_to(root):
        return _api_error(404, "not_found", "The requested resource was not found.")
    if candidate.is_file():
        return FileResponse(candidate)
    if Path(frontend_path).suffix:
        return _api_error(404, "not_found", "The requested resource was not found.")
    return FileResponse(index)
