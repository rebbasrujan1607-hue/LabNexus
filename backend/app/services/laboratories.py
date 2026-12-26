"""Laboratory read queries and computer status aggregates."""
from app.services.lab_scope import demo_scope, restrict_query

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Computer, Laboratory
from app.schemas.laboratory import LaboratoryRead, StatusCounts


def laboratory_page(session: Session, *, search: str | None, limit: int, offset: int):
    query = restrict_query(session, select(Laboratory).where(Laboratory.is_demo.is_(demo_scope(session))), Laboratory)
    if search:
        needle = f"%{search.strip()}%"
        query = query.where(
            Laboratory.name.ilike(needle)
            | Laboratory.lab_code.ilike(needle)
            | Laboratory.location.ilike(needle)
        )
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.scalars(query.order_by(Laboratory.name, Laboratory.id).limit(limit).offset(offset)).all()
    lab_ids = [lab.id for lab in rows]
    status_rows = session.execute(
        select(Computer.lab_id, Computer.status, func.count())
        .where(Computer.is_demo.is_(demo_scope(session)), Computer.lab_id.in_(lab_ids))
        .group_by(Computer.lab_id, Computer.status)
    ).all() if lab_ids else []
    counts: dict[int, dict[str, int]] = {lab_id: {} for lab_id in lab_ids}
    for lab_id, status, count in status_rows:
        counts[lab_id][status] = count

    items = []
    for lab in rows:
        statuses = counts[lab.id]
        items.append(
            LaboratoryRead(
                id=lab.id,
                lab_code=lab.lab_code,
                name=lab.name,
                location=lab.location,
                description=lab.description,
                computer_count=sum(statuses.values()),
                computer_status_counts=StatusCounts(**statuses),
                is_demo=demo_scope(session),
            )
        )
    return items, total


def laboratory_read(session: Session, lab: Laboratory) -> LaboratoryRead:
    status_rows = session.execute(
        select(Computer.status, func.count())
        .where(Computer.is_demo.is_(demo_scope(session)), Computer.lab_id == lab.id)
        .group_by(Computer.status)
    ).all()
    statuses = dict(status_rows)
    return LaboratoryRead(
        id=lab.id,
        lab_code=lab.lab_code,
        name=lab.name,
        location=lab.location,
        description=lab.description,
        computer_count=sum(statuses.values()),
        computer_status_counts=StatusCounts(**statuses),
        is_demo=demo_scope(session),
    )
