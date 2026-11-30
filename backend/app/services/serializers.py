"""Explicit response mapping for fields derived across ORM relationships."""

from app.models import Fault, KnowledgeBaseEntry, Repair
from app.schemas.computer import ComputerBrief
from app.schemas.fault import FaultRead
from app.schemas.knowledge import KnowledgeRead
from app.schemas.laboratory import LaboratoryBrief
from app.schemas.repair import RepairRead
from app.schemas.user import UserRead


def repair_read(repair: Repair) -> RepairRead:
    payload = RepairRead.model_validate(repair).model_dump()
    payload["knowledge_entry_id"] = repair.knowledge_entry.id if repair.knowledge_entry else None
    return RepairRead.model_validate(payload)


def fault_read(fault: Fault) -> FaultRead:
    return FaultRead(
        id=fault.id,
        computer_id=fault.computer_id,
        reported_by_id=fault.reported_by_id,
        application=fault.application,
        title=fault.title,
        description=fault.description,
        reported_symptoms=fault.reported_symptoms,
        severity=fault.severity,
        status=fault.status,
        input_method=fault.input_method,
        transcription=fault.transcription,
        is_demo=fault.is_demo,
        reported_at=fault.reported_at,
        updated_at=fault.updated_at,
        resolved_at=fault.resolved_at,
        computer=ComputerBrief.model_validate(fault.computer),
        laboratory=LaboratoryBrief.model_validate(fault.computer.lab),
        reported_by=UserRead.model_validate(fault.reported_by),
    )


def knowledge_read(entry: KnowledgeBaseEntry) -> KnowledgeRead:
    repair = entry.repair
    fault = repair.fault
    computer = fault.computer
    return KnowledgeRead(
        id=entry.id,
        application=entry.application,
        problem_title=entry.problem_title,
        symptoms=entry.symptoms,
        solution=entry.solution,
        keywords=entry.keywords,
        associated_repair_id=repair.id,
        associated_fault_id=fault.id,
        source_computer_id=computer.id,
        source_pc_code=computer.pc_code,
        source_lab=LaboratoryBrief.model_validate(computer.lab),
        verification_details=repair.verification_details,
        verified_by=UserRead.model_validate(repair.verified_by),
        verified_at=repair.verified_at,
        is_demo=entry.is_demo,
    )
