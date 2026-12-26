from app.services.lab_scope import demo_scope, restrict_query
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.routes.dependencies import require_demo_mode
from app.schemas.common import PageResponse
from app.schemas.user import UserRead

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("", response_model=PageResponse[UserRead], summary="List demo actors")
def list_users(
    role: Literal["admin", "faculty", "lab_assistant"] | None = None,
    active: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    query = select(User).where(User.is_demo.is_(demo_scope(db)))
    if role is not None:
        query = query.where(User.role == role)
    if active is not None:
        query = query.where(User.is_active.is_(active))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    users = db.scalars(query.order_by(User.name, User.id).limit(limit).offset(offset)).all()
    return {"items": users, "total": total, "limit": limit, "offset": offset}
