"""Verified, provenance-preserving knowledge entry operations."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.models import Computer, Fault, KnowledgeBaseEntry, Laboratory, Repair, User


def eligible_demo_knowledge_query(is_demo: bool = True):
    """Return active, fully verified sample knowledge with source provenance."""
    return (
        select(KnowledgeBaseEntry)
        .join(KnowledgeBaseEntry.repair)
        .join(Repair.fault)
        .join(Fault.computer)
        .options(
            joinedload(KnowledgeBaseEntry.repair)
            .joinedload(Repair.fault)
            .joinedload(Fault.computer)
            .joinedload(Computer.lab),
            joinedload(KnowledgeBaseEntry.repair).joinedload(Repair.verified_by),
            joinedload(KnowledgeBaseEntry.repair).joinedload(Repair.performed_by),
        )
        .where(
            KnowledgeBaseEntry.is_demo.is_(is_demo),
            KnowledgeBaseEntry.is_active.is_(True),
            Repair.is_demo.is_(is_demo),
            Repair.verification_status == "verified",
            Repair.verification_details.is_not(None),
            func.length(func.trim(Repair.verification_details)) > 0,
            Repair.verified_by_id.is_not(None),
            Repair.verified_at.is_not(None),
            Repair.verified_by.has(User.is_demo.is_(is_demo)),
            Repair.performed_by.has(User.is_demo.is_(is_demo)),
            Fault.is_demo.is_(is_demo),
            Computer.is_demo.is_(is_demo),
            Computer.lab.has(Laboratory.is_demo.is_(is_demo)),
        )
    )


def create_knowledge_entry(
    session: Session,
    *,
    repair_id: int,
    problem_title: str,
    symptoms: str,
    solution: str,
    application: str | None = None,
    keywords: str | None = None,
) -> KnowledgeBaseEntry:
    """Create a knowledge entry only from a verified repair.

    Demo repairs are allowed only as explicitly demo-labelled entries; callers
    retrieving institutional knowledge should use ``trusted_knowledge_query``.
    """
    repair = session.get(Repair, repair_id)
    if repair is None:
        raise ValueError("Knowledge entries require an existing repair")
    if repair.verification_status != "verified":
        raise ValueError("Only verified repairs can be added to the knowledge base")
    if not repair.verification_details or not repair.verified_by_id or not repair.verified_at:
        raise ValueError("Verified repairs must include verification evidence and a verifying user")

    entry = KnowledgeBaseEntry(
        repair=repair,
        repair_id=repair.id,
        application=application,
        problem_title=problem_title,
        symptoms=symptoms,
        solution=solution,
        keywords=keywords,
        is_demo=repair.is_demo,
    )
    session.add(entry)
    session.flush()
    return entry


def trusted_knowledge_query():
    """Return a query restricted to active, verified, non-demo solutions."""
    return (
        select(KnowledgeBaseEntry)
        .join(KnowledgeBaseEntry.repair)
        .where(
            KnowledgeBaseEntry.is_active.is_(True),
            KnowledgeBaseEntry.is_demo.is_(False),
            Repair.is_demo.is_(False),
            Repair.verification_status == "verified",
        )
    )
