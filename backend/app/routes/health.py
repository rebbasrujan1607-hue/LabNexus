"""Health endpoint."""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.database import check_database_connection

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def get_health():
    settings = get_settings()
    if not check_database_connection():
        return JSONResponse(
            status_code=503,
            content={
                "status": "degraded",
                "application": settings.app_name,
                "version": settings.app_version,
                "database": "unavailable",
            },
        )
    return {
        "status": "healthy",
        "application": settings.app_name,
        "version": settings.app_version,
        "database": "connected",
        **({"runtime_mode": "cloud", "cloud_agent_enabled": settings.cloud_agent_enabled} if settings.is_cloud_runtime else {}),
    }
