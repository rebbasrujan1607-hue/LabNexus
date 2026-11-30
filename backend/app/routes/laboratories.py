from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.routes.dependencies import require_demo_mode
from app.schemas.laboratory import LaboratoryPage, LaboratoryRead
from app.services.laboratories import laboratory_page, laboratory_read
from app.services.resources import get_demo_lab_or_404

router = APIRouter(prefix="/api/labs", tags=["laboratories"])


@router.get("", response_model=LaboratoryPage, summary="List demo laboratories")
def list_labs(
    search: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    items, total = laboratory_page(db, search=search, limit=limit, offset=offset)
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get("/{lab_id}", response_model=LaboratoryRead, summary="Get one demo laboratory")
def get_lab(lab_id: Annotated[int, Path(gt=0)], _demo: None = Depends(require_demo_mode), db: Session = Depends(get_db)):
    lab = get_demo_lab_or_404(db, lab_id)
    return laboratory_read(db, lab)
