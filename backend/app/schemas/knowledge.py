from datetime import datetime

from app.schemas.common import APIModel, PageResponse
from app.schemas.laboratory import LaboratoryBrief
from app.schemas.user import UserRead


class KnowledgeRead(APIModel):
    id: int
    application: str | None
    problem_title: str
    symptoms: str
    solution: str
    keywords: str | None
    associated_repair_id: int
    associated_fault_id: int
    source_computer_id: int
    source_pc_code: str
    source_lab: LaboratoryBrief
    verification_details: str
    verified_by: UserRead
    verified_at: datetime
    is_demo: bool


class KnowledgePage(PageResponse[KnowledgeRead]):
    pass
