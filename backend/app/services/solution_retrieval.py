"""Lightweight, deterministic retrieval over verified institutional repairs."""
from __future__ import annotations

from app.services.lab_scope import demo_scope, restrict_query

import re
import unicodedata
from datetime import timedelta
from difflib import SequenceMatcher

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import Computer, Diagnostic, Fault, KnowledgeBaseEntry, Laboratory, Repair
from app.models.base import utc_now
from app.schemas.solutions import SolutionSearchRequest
from app.services.knowledge import eligible_demo_knowledge_query
from app.services.serializers import knowledge_read

MAX_CANDIDATES = 500
STALE_AFTER = timedelta(hours=24)
APP_ALIASES = {
    "mysql": ("my sql", "mysql server", "mysql workbench", "mysqld"),
    "jupyter": ("jupyter notebook", "notebook jupyter"),
    "java": ("jdk", "java development kit", "javac", "java compiler"),
    "numpy": ("numpy", "num py"),
    "pandas": ("pandas",),
    "scikit-learn": ("scikit learn", "sklearn", "scikit-learn"),
    "node.js": ("nodejs", "node js", "node.js"),
    "path": ("environment variable", "environment path", "system path"),
    "python": ("python3", "python 3"),
    "network": ("internet", "connectivity", "network connection"),
}
STOP_WORDS = {
    "a", "an", "the", "is", "are", "was", "were", "to", "for", "of", "in", "on", "with", "and", "or",
    "my", "it", "this", "that", "please", "problem", "issue", "error", "computer", "pc", "previous", "solution",
    "lo", "ki", "emaina", "undha", "unda", "cheppu", "open", "avvatledu",
}
SYMPTOM_PHRASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("authentication", ("authentication failure", "login rejected", "login failed", "access denied", "password rejected")),
    ("service", ("service stopped", "service not running", "service unavailable", "service stopped", "service restart")),
    ("connection", ("connection refused", "connection failed", "cannot connect", "connection error", "database connection")),
    ("launch", ("not opening", "does not open", "fails to open", "failed to open", "fails to launch", "not launch", "closes unexpectedly", "terminal closes", "open avvatledu")),
    ("missing_package", ("package missing", "module not found", "import error", "cannot import", "not installed", "missing package")),
    ("command_path", ("command not recognized", "command not found", "not recognized", "path configuration", "path issue", "javac unavailable")),
    ("network", ("network problem", "network interrupted", "cannot reach", "connectivity problem", "network connection")),
    ("disk", ("disk space", "low space", "insufficient space", "storage full")),
    ("compile", ("did not compile", "compile failed", "compiler error", "program did not compile")),
    ("import", ("cannot import", "import unavailable", "import error", "module not found")),
)
RELATED_CONCEPTS = {frozenset(("launch", "service")), frozenset(("launch", "connection"))}
INCOMPATIBLE_CONCEPTS = {
    frozenset(("authentication", "service")),
    frozenset(("authentication", "launch")),
    frozenset(("authentication", "connection")),
    frozenset(("network", "authentication")),
    frozenset(("disk", "authentication")),
}
CHECKS_BY_APPLICATION = {
    "mysql": ("mysql_installed", "mysql_service_running", "mysql_connection", "mysql_query_execution"),
    "java": ("java_installed", "java_compiler_available", "java_program_execution"),
    "python": ("python_installed", "python_program_execution"),
    "jupyter": ("jupyter_installed", "python_installed"),
    "numpy": ("numpy_installed", "python_installed"),
    "pandas": ("pandas_installed", "python_installed"),
    "scikit-learn": ("sklearn_installed", "python_installed"),
    "node.js": ("nodejs_installed",),
    "network": ("network_connected",),
}


def normalize_text(value: str | None) -> str:
    text = unicodedata.normalize("NFKC", value or "").casefold()
    for canonical, aliases in APP_ALIASES.items():
        for alias in sorted(aliases, key=len, reverse=True):
            text = re.sub(rf"(?<!\w){re.escape(alias)}(?!\w)", canonical.replace(".", " "), text)
    text = re.sub(r"\b(?:environment\s+variable|system\s+path)\b", "path", text)
    return re.sub(r"\s+", " ", text).strip()


def canonical_application(value: str | None) -> str | None:
    normalized = normalize_text(value)
    for canonical in APP_ALIASES:
        if canonical.replace(".", " ") in normalized:
            return canonical
    return normalized if normalized else None


def tokenize(value: str | None) -> set[str]:
    return {token for token in re.findall(r"[^\W_]+", normalize_text(value), flags=re.UNICODE) if len(token) > 2 and token not in STOP_WORDS}


def symptom_concepts(value: str | None) -> set[str]:
    normalized = normalize_text(value)
    return {name for name, phrases in SYMPTOM_PHRASES if any(normalize_text(phrase) in normalized for phrase in phrases)}


def _latest_diagnostics(session: Session, computer: Computer, application: str | None) -> tuple[dict[str, Diagnostic], list[str]]:
    checks = CHECKS_BY_APPLICATION.get(canonical_application(application) or "", ())
    if not checks:
        return {}, ["No application-specific diagnostic checks are defined for this query."]
    rows = session.scalars(
        select(Diagnostic)
        .where(Diagnostic.computer_id == computer.id, Diagnostic.is_demo.is_(demo_scope(session)), Diagnostic.check_name.in_(checks))
        .order_by(Diagnostic.check_name, Diagnostic.checked_at.desc(), Diagnostic.id.desc())
    ).all()
    latest: dict[str, Diagnostic] = {}
    for row in rows:
        latest.setdefault(row.check_name, row)
    missing = []
    now = utc_now()
    for check in checks:
        row = latest.get(check)
        if row is None:
            missing.append(f"{check.replace('_', ' ')} has not been checked.")
        elif row.result in {"unknown", "unsupported"}:
            missing.append(f"{check.replace('_', ' ')} is {row.result}; it is not evidence of compatibility.")
        elif now - row.checked_at > STALE_AFTER:
            missing.append(f"{check.replace('_', ' ')} is stale and needs a current check.")
    return latest, missing


def _diagnostic_compatibility(session: Session, computer: Computer | None, application: str | None, concepts: set[str], entry: KnowledgeBaseEntry) -> dict:
    missing = []
    if computer is None:
        return {"status": "insufficient_evidence", "supporting_evidence": [], "conflicting_evidence": [], "missing_information": ["No current computer was selected; check its diagnostics before applying a historical repair."]}

    latest, missing = _latest_diagnostics(session, computer, application)
    repair_text = normalize_text(f"{entry.problem_title} {entry.symptoms} {entry.solution}")
    relevant: list[str] = []
    if application and canonical_application(application) == "mysql":
        if "service" in concepts or "launch" in concepts or "service" in repair_text:
            relevant.append("mysql_service_running")
        if "connection" in concepts or "connection" in repair_text:
            relevant.append("mysql_connection")
        if "authentication" in concepts:
            relevant.append("mysql_connection")
    elif application and canonical_application(application) == "java":
        relevant.extend(["java_compiler_available"] if "command_path" in concepts or "path" in repair_text else ["java_installed"])
    elif application:
        relevant.extend(CHECKS_BY_APPLICATION.get(canonical_application(application) or "", ())[:1])

    support = []
    conflict = []
    for check in dict.fromkeys(relevant):
        row = latest.get(check)
        if row is None or row.result in {"unknown", "unsupported"} or utc_now() - row.checked_at > STALE_AFTER:
            continue
        evidence = {"check_name": check, "result": row.result, "details": row.details, "checked_at": row.checked_at.isoformat(), "data_source": row.data_source, "is_demo": row.is_demo}
        repair_is_about_check = check == "mysql_service_running" and any(term in repair_text for term in ("service", "restart"))
        repair_is_about_check |= check == "mysql_connection" and any(term in repair_text for term in ("connection", "connect"))
        repair_is_about_check |= check == "java_compiler_available" and any(term in repair_text for term in ("path", "compiler", "jdk"))
        if row.result == "failed" and repair_is_about_check:
            support.append(evidence)
        elif row.result == "passed" and repair_is_about_check:
            conflict.append(evidence)
    status = "supporting_evidence" if support else "conflicting_evidence" if conflict else "insufficient_evidence"
    if status == "conflicting_evidence":
        missing.append("A related check currently passes; confirm the historical cause still applies before using this repair.")
    if not relevant:
        missing.append("No diagnostic check directly establishes that this historical repair applies.")
    return {"status": status, "supporting_evidence": support, "conflicting_evidence": conflict, "missing_information": missing}


def _location(source: Computer, current: Computer | None) -> str:
    if current is None:
        return "unspecified"
    if source.id == current.id:
        return "same_computer"
    if source.lab_id == current.lab_id:
        return "same_laboratory"
    return "another_laboratory"


def _score_candidate(entry: KnowledgeBaseEntry, *, query: str, application: str | None, current: Computer | None) -> tuple[float, dict] | None:
    fault = entry.repair.fault
    source = fault.computer
    candidate_app = canonical_application(entry.application or fault.application)
    requested_app = canonical_application(application)
    app_match = bool(requested_app and candidate_app == requested_app)
    if requested_app and candidate_app and not app_match:
        return None

    query_concepts = symptom_concepts(query)
    historical = f"{entry.problem_title} {entry.symptoms} {fault.description} {fault.reported_symptoms} {entry.keywords or ''}"
    candidate_concepts = symptom_concepts(historical)
    incompatible = any(pair.issubset(query_concepts | candidate_concepts) and pair & query_concepts and pair & candidate_concepts for pair in INCOMPATIBLE_CONCEPTS)
    if incompatible:
        return None

    shared_concepts = query_concepts & candidate_concepts
    related_concepts = {tuple(sorted(pair)) for pair in RELATED_CONCEPTS if pair.issubset(query_concepts | candidate_concepts) and pair & query_concepts and pair & candidate_concepts}
    query_tokens = tokenize(query)
    history_tokens = tokenize(historical + " " + entry.solution + " " + (entry.keywords or ""))
    overlap = len(query_tokens & history_tokens) / max(1, len(query_tokens))
    fuzzy = SequenceMatcher(None, normalize_text(query), normalize_text(f"{entry.problem_title} {entry.symptoms}")).ratio() if query.strip() else 0.0
    score = (4.0 if app_match else 0.0) + min(4.0, 3.0 * len(shared_concepts)) + min(2.0, 2.0 * len(related_concepts))
    score += min(2.0, overlap * 2.0) + min(1.0, fuzzy * 0.75)
    location = _location(source, current)
    if location == "same_computer":
        score += 2.0
    elif location == "same_laboratory":
        score += 0.4
    if entry.repair.verified_at:
        age_days = max(0.0, (utc_now() - entry.repair.verified_at).total_seconds() / 86400)
        score += max(0.0, 0.5 * (1.0 - age_days / 365.0))
    if score < 2.5:
        return None
    category = "strong_match" if score >= 7.0 else "related_issue" if score >= 4.0 else "limited_match"
    reasons = []
    if app_match:
        reasons.append(f"matched the {requested_app} application")
    if shared_concepts:
        reasons.append("matched similar symptoms: " + ", ".join(sorted(shared_concepts)))
    if related_concepts:
        reasons.append("matched a related symptom pattern")
    if location == "same_computer":
        reasons.append("found relevant verified history on this computer")
    elif location == "same_laboratory":
        reasons.append("found verified history from another computer in this laboratory")
    elif location == "another_laboratory":
        reasons.append("found verified history from another laboratory")
    return score, {"category": category, "location": location, "reasons": reasons}


def search_solutions(session: Session, request: SolutionSearchRequest) -> dict:
    """Rank eligible demo repairs without writes or external provider calls."""
    current = None
    if request.computer_id is not None:
        current = session.scalar(select(Computer).options(joinedload(Computer.lab)).where(Computer.id == request.computer_id, Computer.is_demo.is_(demo_scope(session))))
        if current is None:
            raise HTTPException(status_code=404, detail={"code": "computer_not_found", "message": "The selected demonstration computer was not found."})
        if request.laboratory_id is not None and current.lab_id != request.laboratory_id:
            raise HTTPException(status_code=400, detail={"code": "computer_lab_mismatch", "message": "The selected computer does not belong to the supplied laboratory."})
    elif request.laboratory_id is not None:
        lab = session.get(Laboratory, request.laboratory_id)
        if lab is None or lab.is_demo != demo_scope(session):
            raise HTTPException(status_code=404, detail={"code": "laboratory_not_found", "message": "The selected demonstration laboratory was not found."})

    if request.fault_id is not None:
        fault = session.scalar(select(Fault).options(joinedload(Fault.computer)).where(Fault.id == request.fault_id, Fault.is_demo.is_(demo_scope(session))))
        if fault is None:
            raise HTTPException(status_code=404, detail={"code": "fault_not_found", "message": "The selected demonstration fault was not found."})
        if current is not None and fault.computer_id != current.id:
            raise HTTPException(status_code=400, detail={"code": "fault_computer_mismatch", "message": "The selected fault does not belong to the selected computer."})
        if request.laboratory_id is not None and fault.computer.lab_id != request.laboratory_id:
            raise HTTPException(status_code=400, detail={"code": "fault_lab_mismatch", "message": "The selected fault does not belong to the supplied laboratory."})
        if current is None:
            current = fault.computer
            session.refresh(current, attribute_names=["lab"])

    query = " ".join(part for part in (request.query, request.application, request.reported_symptoms) if part)
    app_value = request.application or next((name for name in APP_ALIASES if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", normalize_text(query))), None)
    if request.computer_id:
        app_value = app_value or next((value for value in APP_ALIASES if value in normalize_text(query)), None)
    base = eligible_demo_knowledge_query(demo_scope(session))
    if request.laboratory_id is not None:
        base = base.where(Computer.lab_id == request.laboratory_id)
    entries = session.scalars(
        base.options(
            joinedload(KnowledgeBaseEntry.repair).joinedload(Repair.fault).joinedload(Fault.computer).joinedload(Computer.lab),
            joinedload(KnowledgeBaseEntry.repair).joinedload(Repair.verified_by),
        ).order_by(KnowledgeBaseEntry.id).limit(MAX_CANDIDATES)
    ).unique().all()
    ranked = []
    for entry in entries:
        result = _score_candidate(entry, query=query, application=app_value, current=current)
        if result is not None:
            ranked.append((result[0], entry, result[1]))
    ranked.sort(key=lambda item: (-item[0], -item[1].repair.verified_at.timestamp(), item[1].id))

    items = []
    query_concepts = symptom_concepts(query)
    for _score, entry, info in ranked[: request.limit]:
        raw = knowledge_read(entry).model_dump(mode="python")
        raw.pop("keywords", None)
        source = entry.repair.fault.computer
        compatibility = _diagnostic_compatibility(session, current, app_value or entry.application, query_concepts, entry)
        limitations = []
        if compatibility["status"] == "conflicting_evidence":
            limitations.append("Current diagnostic evidence conflicts with an assumption behind this historical repair; inspect the current system before applying it.")
        elif compatibility["status"] == "insufficient_evidence":
            limitations.append("Current diagnostics do not confirm that this historical cause applies. Treat it as a troubleshooting reference only.")
        if info["location"] == "another_laboratory":
            limitations.append("This record is from another laboratory; check local configuration and policy before applying it.")
        raw.update({
            "source_computer_id": source.id,
            "source_location": info["location"],
            "match_category": info["category"],
            "match_explanation": "; ".join(info["reasons"]) + ".",
            "diagnostic_compatibility": compatibility,
            "applicability_limitations": limitations,
        })
        items.append(raw)
    return {
        "query": query,
        "items": items,
        "total": len(ranked),
        "limit": request.limit,
        "no_results_message": None if items else "No sufficiently relevant verified repair was found. Check the computer diagnostics or escalate the issue to a lab assistant.",
        "demo_data": demo_scope(session),
    }
