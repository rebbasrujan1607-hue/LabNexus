from app.schemas.common import APIModel, PageResponse


class StatusCounts(APIModel):
    healthy: int = 0
    attention: int = 0
    critical: int = 0
    offline: int = 0
    unchecked: int = 0


class LaboratoryRead(APIModel):
    id: int
    lab_code: str
    name: str
    location: str
    description: str | None
    computer_count: int
    computer_status_counts: StatusCounts
    is_demo: bool


class LaboratoryPage(PageResponse[LaboratoryRead]):
    pass


class LaboratoryBrief(APIModel):
    id: int
    lab_code: str
    name: str
