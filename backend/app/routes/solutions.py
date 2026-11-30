"""Read-only intelligent solution search API."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.routes.dependencies import require_demo_mode
from app.schemas.solutions import SolutionSearchRequest, SolutionSearchResponse
from app.services.solution_retrieval import search_solutions

router = APIRouter(prefix="/api/solutions", tags=["solutions"])


@router.post("/search", response_model=SolutionSearchResponse, summary="Search verified historical repairs")
def search_verified_solutions(
    payload: SolutionSearchRequest,
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    """Return relevant verified demonstration repairs with provenance and explanations."""
    return search_solutions(db, payload)
