from datetime import datetime

from app.schemas.common import APIModel
from app.schemas.computer import ComputerStatus
from app.schemas.laboratory import LaboratoryBrief


class DashboardFault(APIModel):
    id: int
    title: str
    application: str | None
    status: str
    reported_at: datetime
    pc_code: str
    lab: LaboratoryBrief


class DashboardRepair(APIModel):
    id: int
    fault_id: int
    verification_status: str
    created_at: datetime
    repair_description: str
    pc_code: str
    lab: LaboratoryBrief


class DashboardRead(APIModel):
    total_laboratories: int
    total_computers: int
    healthy_computers: int
    computers_requiring_attention: int
    critical_computers: int
    offline_computers: int
    unchecked_computers: int
    open_faults: int
    in_progress_faults: int
    escalated_faults: int
    resolved_faults: int
    verified_repairs: int
    knowledge_base_entries: int
    recent_faults: list[DashboardFault]
    recent_repair_activity: list[DashboardRepair]
    is_demo: bool
    data_scope: str
