"""Demo data and demo actor access boundaries for pre-authentication APIs."""

from collections.abc import Callable

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import User


def require_demo_mode() -> None:
    if not get_settings().demo_mode:
        raise HTTPException(
            status_code=403,
            detail={"code": "demo_mode_disabled", "message": "Institutional data APIs are disabled until authentication is configured."},
        )


def demo_actor_dependency(*allowed_roles: str) -> Callable:
    """Build a dependency for the explicitly non-production demo actor header."""

    def get_demo_actor(
        request: Request,
        x_demo_actor_id: int = Header(..., alias="X-Demo-Actor-Id", gt=0),
        db: Session = Depends(get_db),
    ) -> User:
        settings = get_settings()
        if not settings.demo_mode:
            raise HTTPException(
                status_code=403,
                detail={"code": "demo_mode_disabled", "message": "Demo mutations are disabled because demo mode is off."},
            )
        if settings.app_env.lower() in {"production", "prod"}:
            raise HTTPException(
                status_code=403,
                detail={"code": "demo_mutations_disabled", "message": "Demo actor mutations are disabled in production."},
            )
        if request.url.hostname not in {"localhost", "127.0.0.1", "::1", "testserver"}:
            raise HTTPException(
                status_code=403,
                detail={"code": "demo_mutations_local_only", "message": "Demo actor mutations are available only from a local development host."},
            )

        actor = db.scalar(
            select(User).where(
                User.id == x_demo_actor_id,
                User.is_demo.is_(True),
                User.is_active.is_(True),
            )
        )
        if actor is None:
            raise HTTPException(
                status_code=403,
                detail={"code": "invalid_demo_actor", "message": "The selected demo actor does not exist or is inactive."},
            )
        if allowed_roles and actor.role not in allowed_roles:
            raise HTTPException(
                status_code=403,
                detail={"code": "demo_actor_role_not_permitted", "message": "This demo actor role cannot perform the requested operation."},
            )
        return actor

    return get_demo_actor
