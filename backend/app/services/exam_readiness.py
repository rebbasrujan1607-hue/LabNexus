"""Deterministic examination readiness assessment over stored diagnostic evidence."""

from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.models import Computer, Diagnostic, ExaminationProfile, Laboratory
from app.models.base import utc_now

STATUS_ORDER = ("ready", "not_ready", "attention", "offline", "unchecked")


def assess_laboratory(
    db: Session,
    profile: ExaminationProfile,
    lab: Laboratory,
    *,
    computer_ids: list[int] | None = None,
    now=None,
) -> dict:
    now = now or utc_now()
    computers_query = select(Computer).where(Computer.lab_id == lab.id, Computer.is_demo.is_(lab.is_demo)).order_by(Computer.pc_code, Computer.id)
    if computer_ids is not None:
        computers_query = computers_query.where(Computer.id.in_(computer_ids))
    computers = db.scalars(computers_query).all()
    if computer_ids is not None and len(computers) != len(set(computer_ids)):
        raise HTTPException(status_code=404, detail={"code": "computer_not_found", "message": "One or more selected computers are not in this laboratory."})

    requirements = profile.required_checks
    check_names = [item["check_name"] for item in requirements]
    diagnostics = db.scalars(
        select(Diagnostic)
        .where(Diagnostic.is_demo.is_(lab.is_demo), Diagnostic.computer_id.in_([c.id for c in computers]), Diagnostic.check_name.in_(check_names))
        .order_by(Diagnostic.computer_id, Diagnostic.check_name, Diagnostic.checked_at.desc(), Diagnostic.id.desc())
    ).all() if computers else []
    latest = {}
    for diagnostic in diagnostics:
        latest.setdefault((diagnostic.computer_id, diagnostic.check_name), diagnostic)

    settings = get_settings()
    fresh_for = settings.demo_readiness_stale_seconds if lab.is_demo else settings.monitoring_diagnostic_stale_seconds
    cutoff = now - timedelta(seconds=fresh_for)
    output = []
    failure_distribution = {name: {state: 0 for state in ("failed", "warning", "unknown", "unsupported", "missing", "stale")} for name in check_names}
    counts = {status: 0 for status in STATUS_ORDER}

    for computer in computers:
        check_results = []
        reasons = []
        for requirement in requirements:
            name = requirement["check_name"]
            expected = requirement["expected_result"]
            row = latest.get((computer.id, name))
            if row is None:
                state, actual, source, checked, explanation = "missing", None, None, None, "No diagnostic record exists for this required check."
            elif row.checked_at < cutoff:
                state, actual, source, checked, explanation = "stale", row.result, row.data_source, row.checked_at, "The latest diagnostic is older than the assessment freshness window."
            elif row.result == "unknown":
                state, actual, source, checked, explanation = "unknown", row.result, row.data_source, row.checked_at, "The check result is unknown and cannot establish readiness."
            elif row.result == "unsupported":
                state, actual, source, checked, explanation = "unsupported", row.result, row.data_source, row.checked_at, "This check is unsupported and cannot establish readiness."
            elif row.result == "warning":
                state, actual, source, checked, explanation = "warning", row.result, row.data_source, row.checked_at, "The required check returned a warning; unconditional readiness is not confirmed."
            elif row.result == "failed" or row.result != expected:
                state, actual, source, checked, explanation = "failed", row.result, row.data_source, row.checked_at, f"Actual result '{row.result}' does not meet the expected result '{expected}'."
            else:
                state, actual, source, checked, explanation = "passed", row.result, row.data_source, row.checked_at, "Latest fresh diagnostic matches the expected result."
            check_results.append({"check_name": name, "expected_result": expected, "actual_result": actual, "state": state, "data_source": source, "checked_at": checked, "explanation": explanation})
            if state in failure_distribution[name]:
                failure_distribution[name][state] += 1
            if state != "passed":
                reasons.append(f"{name.replace('_', ' ')}: {explanation}")

        heartbeat_cutoff = now - timedelta(seconds=fresh_for if lab.is_demo else settings.monitoring_heartbeat_timeout_seconds)
        is_offline = (not lab.is_demo and (not computer.monitoring_enabled or computer.last_seen_at is None)) or computer.status == "offline" or (computer.last_seen_at is not None and computer.last_seen_at < heartbeat_cutoff)
        states = {item["state"] for item in check_results}
        if is_offline:
            status = "offline"
            reasons.insert(0, "The recorded heartbeat is absent or older than the assessment freshness window.")
        elif "failed" in states:
            status = "not_ready"
        elif "warning" in states:
            status = "attention"
        elif states.intersection({"missing", "stale", "unknown", "unsupported"}):
            status = "unchecked"
        else:
            status = "ready"
        counts[status] += 1
        passed = sum(item["state"] == "passed" for item in check_results)
        main_issue = next((reason for reason in reasons if reason), "All required checks have current passing results.")
        output.append({
            "computer_id": computer.id, "pc_code": computer.pc_code, "health_status": computer.status,
            "readiness_status": status, "checks_passed": passed, "checks_required": len(check_results),
            "main_issue": main_issue, "reasons": reasons or ["All required checks have current passing results."],
            "checks": check_results, "is_demo": lab.is_demo,
        })

    total = len(output)
    ready = counts["ready"]
    percentage = round(ready * 100 / total, 1) if total else 0.0
    return {
        "profile": {"id": profile.id, "name": profile.name, "subject": profile.subject, "required_checks": requirements},
        "laboratory": {"id": lab.id, "lab_code": lab.lab_code, "name": lab.name},
        "assessment_at": now,
        "data_scope": "demo_sample" if lab.is_demo else "institutional",
        "is_demo": lab.is_demo,
        "summary": {
            "total_computers": total, "ready_computers": counts["ready"], "not_ready_computers": counts["not_ready"],
            "attention_computers": counts["attention"], "offline_computers": counts["offline"],
            "unchecked_computers": counts["unchecked"], "not_confirmed_ready": total - ready,
            "readiness_percentage": percentage, "check_failures": failure_distribution,
        },
        "computers": output,
    }
