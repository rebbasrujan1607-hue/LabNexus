"""Shared demo-scoped resource lookup helpers."""
from app.services.lab_scope import demo_scope, restrict_query

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Computer, Fault, Laboratory, Repair


def get_demo_lab_or_404(session: Session, lab_id: int) -> Laboratory:
    lab = session.scalar(select(Laboratory).where(Laboratory.id == lab_id, Laboratory.is_demo.is_(demo_scope(session))))
    if lab is None:
        raise HTTPException(status_code=404, detail={"code": "laboratory_not_found", "message": "Laboratory not found."})
    return lab


def get_demo_computer_or_404(session: Session, computer_id: int) -> Computer:
    computer = session.scalar(select(Computer).where(Computer.id == computer_id, Computer.is_demo.is_(demo_scope(session))))
    if computer is None:
        raise HTTPException(status_code=404, detail={"code": "computer_not_found", "message": "Computer not found."})
    return computer


def get_demo_fault_or_404(session: Session, fault_id: int) -> Fault:
    fault = session.scalar(select(Fault).where(Fault.id == fault_id, Fault.is_demo.is_(demo_scope(session))))
    if fault is None:
        raise HTTPException(status_code=404, detail={"code": "fault_not_found", "message": "Fault not found."})
    return fault


def get_demo_repair_or_404(session: Session, repair_id: int) -> Repair:
    repair = session.scalar(select(Repair).where(Repair.id == repair_id, Repair.is_demo.is_(demo_scope(session))))
    if repair is None:
        raise HTTPException(status_code=404, detail={"code": "repair_not_found", "message": "Repair not found."})
    return repair
