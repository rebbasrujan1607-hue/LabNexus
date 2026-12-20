"""Conservative local matching. Unknown symptoms are never fuzzy matched."""
import re
import unicodedata
from threading import Lock
from time import monotonic

from fastapi import HTTPException
from sqlalchemy import select, text

from app.models import Complaint, Computer, Laboratory

# Match only an identified component AND an explicit symptom. Ordered specific first.
COMPONENTS = {
    "mysql": r"\bmysql\b", "python": r"\bpython\b", "java": r"\bjava\b",
    "jupyter": r"\bjupyter\b", "vscode": r"\b(?:vs code|vscode|visual studio code)\b",
    "monitor": r"\b(?:monitor|display|screen)\b", "keyboard": r"\bkeyboard\b",
    "mouse": r"\bmouse\b",
}
SYMPTOMS = {
    "auth": r"\b(?:password|authentication|login|log in|sign in)\b",
    "connection": r"\b(?:connection|connect|connecting|connectivity)\b",
    "install": r"\b(?:not installed|uninstalled|missing|installation)\b",
    "flicker": r"\b(?:flicker(?:s|ing)?|flashing|flashes)\b",
    "power": r"\b(?:not (?:switch(?:ing)?|turn(?:ing)?) on|won t (?:switch|turn) on|no power)\b",
    "launch": r"\b(?:not (?:opening|launching|starting|open|launch|start)|(?:unable|cannot|can t) (?:to )?(?:open|launch|start)|won t (?:open|launch|start)|fails? to (?:open|launch|start))\b",
}


def normalize(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.sub(r"[^\w\s]", " ", value).split())


def signature(value: str):
    components = [key for key, pattern in COMPONENTS.items() if re.search(pattern, value)]
    symptoms = [key for key, pattern in SYMPTOMS.items() if re.search(pattern, value)]
    # Multiple components or symptoms are ambiguous. Exact matching still applies.
    return (components[0], symptoms[0]) if len(components) == len(symptoms) == 1 else None


def equivalent(a: str, b: str) -> bool:
    if a == b:
        return True
    sig = signature(a)
    return sig is not None and sig == signature(b)


def submit(db, payload):
    # SQLite serializes writers before the duplicate read, including across workers.
    if db.bind.dialect.name != "sqlite":
        raise HTTPException(503, "Complaint submission requires the configured SQLite transaction boundary.")
    db.execute(text("BEGIN IMMEDIATE"))
    computer = db.scalar(select(Computer).join(Laboratory).where(
        Computer.id == payload.computer_id, Computer.lab_id == payload.lab_id,
        Computer.deleted_at.is_(None)))
    if computer is None:
        raise HTTPException(422, "Select a computer registered in the selected laboratory.")
    normalized = normalize(payload.description)
    if not normalized:
        raise HTTPException(422, "Enter a problem description.")
    pending = db.scalars(select(Complaint).where(
        Complaint.lab_id == payload.lab_id, Complaint.computer_id == payload.computer_id,
        Complaint.category == payload.category, Complaint.status == "pending"))
    if any(equivalent(normalized, row.normalized) for row in pending):
        raise HTTPException(409, {"code": "duplicate_complaint", "message": "This complaint already exists."})
    row = Complaint(lab_id=payload.lab_id, computer_id=payload.computer_id, category=payload.category,
                    description=payload.description, normalized=normalized)
    db.add(row)
    db.flush()
    return row


def serialize(row, lab_name, pc_code):
    return {"id": row.id, "lab_id": row.lab_id, "lab_name": lab_name, "computer_id": row.computer_id,
            "pc_code": pc_code, "category": row.category, "description": row.description,
            "status": row.status, "reported_at": row.reported_at, "resolved_at": row.resolved_at}
