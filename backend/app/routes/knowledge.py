from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import KnowledgeBaseEntry, Computer
from app.services.lab_scope import demo_scope, restrict_query
from app.routes.dependencies import require_demo_mode
from app.schemas.knowledge import KnowledgePage, KnowledgeRead
from app.services.resources import get_demo_lab_or_404
from app.services.serializers import knowledge_read
from app.services.knowledge import eligible_demo_knowledge_query

router = APIRouter(prefix="/api/knowledge-base", tags=["knowledge base"])


@router.get("", response_model=KnowledgePage, summary="List verified demo repair knowledge")
def list_knowledge(
    application: Annotated[str | None, Query(max_length=120)] = None,
    search: Annotated[str | None, Query(max_length=180)] = None,
    lab_id: Annotated[int | None, Query(gt=0)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    if lab_id is not None:
        get_demo_lab_or_404(db, lab_id)
    query = eligible_demo_knowledge_query(demo_scope(db))
    if application:
        query = query.where(KnowledgeBaseEntry.application.ilike(f"%{application.strip()}%"))
    if lab_id is not None:
        query = query.where(Computer.lab_id == lab_id)
    if search:
        needle = f"%{search.strip()}%"
        query = query.where(
            or_(
                KnowledgeBaseEntry.problem_title.ilike(needle),
                KnowledgeBaseEntry.symptoms.ilike(needle),
                KnowledgeBaseEntry.solution.ilike(needle),
                KnowledgeBaseEntry.keywords.ilike(needle),
            )
        )
    query = restrict_query(db, query, KnowledgeBaseEntry)
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    rows = db.scalars(query.order_by(KnowledgeBaseEntry.created_at.desc(), KnowledgeBaseEntry.id.desc()).limit(limit).offset(offset)).unique().all()
    return {"items": [knowledge_read(item) for item in rows], "total": total, "limit": limit, "offset": offset}


@router.get("/{solution_id}", response_model=KnowledgeRead, summary="Get one verified demo solution")
def get_knowledge(
    solution_id: Annotated[int, Path(gt=0)],
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    entry = db.scalar(eligible_demo_knowledge_query(demo_scope(db)).where(KnowledgeBaseEntry.id == solution_id))
    if entry is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail={"code": "knowledge_entry_not_found", "message": "Verified knowledge entry not found."})
    return knowledge_read(entry)
