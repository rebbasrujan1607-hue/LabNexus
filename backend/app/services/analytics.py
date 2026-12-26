"""Database-derived demo analytics with explicit period and denominator rules."""
from app.services.lab_scope import demo_scope, restrict_query

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from statistics import median

from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import Session, joinedload

from app.models import Computer, Fault, KnowledgeBaseEntry, Laboratory, Repair
from app.models.base import utc_now
from app.services.solution_retrieval import symptom_concepts


def analytics_report(db: Session, *, lab_id: int | None, period: str, start_date: date | None, end_date: date | None) -> dict:
    now = utc_now()
    if start_date and end_date and start_date > end_date:
        from fastapi import HTTPException
        raise HTTPException(status_code=422, detail={"code": "invalid_date_range", "message": "start_date must not be after end_date."})
    if start_date is None and period != "all":
        start_date = now.date() - timedelta(days=int(period.removesuffix("d")) - 1)
    if end_date is None and period != "all":
        end_date = now.date()
    start_dt = datetime.combine(start_date, time.min, tzinfo=timezone.utc) if start_date else None
    end_dt = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=timezone.utc) if end_date else None

    lab_scope = [Laboratory.is_demo.is_(demo_scope(db))]
    if lab_id is not None:
        lab_scope.append(Laboratory.id == lab_id)
    lab_rows = db.execute(select(Laboratory.id, Laboratory.name).where(*lab_scope).order_by(Laboratory.name)).all()
    lab_ids = [row.id for row in lab_rows]
    assigned = db.info.get("staff_lab_ids")
    if assigned is not None:
        lab_ids = [item for item in lab_ids if item in assigned]
    if lab_id is not None and not lab_ids:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail={"code": "laboratory_not_found", "message": "Demonstration laboratory not found."})

    fault_scope = [Fault.is_demo.is_(demo_scope(db)), Computer.is_demo.is_(demo_scope(db)), Computer.lab_id.in_(lab_ids)]
    if start_dt:
        fault_scope.append(Fault.reported_at >= start_dt)
    if end_dt:
        fault_scope.append(Fault.reported_at < end_dt)
    faults_query = select(Fault).join(Computer).where(*fault_scope)
    faults = db.scalars(faults_query.options(joinedload(Fault.computer).joinedload(Computer.lab)).order_by(Fault.reported_at, Fault.id)).all()

    status_counts = {key: 0 for key in ("open", "in_progress", "escalated", "resolved")}
    severity_counts = defaultdict(int)
    app_groups = defaultdict(lambda: {"total": 0, "open": 0, "in_progress": 0, "escalated": 0, "resolved": 0})
    lab_groups = defaultdict(lambda: {"faults": 0, "unresolved_faults": 0})
    computer_groups = defaultdict(lambda: {"faults": 0, "unresolved_faults": 0, "pc_code": "", "lab_name": ""})
    resolution_seconds = []
    for fault in faults:
        status_counts[fault.status] = status_counts.get(fault.status, 0) + 1
        severity_counts[fault.severity] += 1
        app = fault.application or "Unspecified"
        app_groups[app]["total"] += 1
        app_groups[app][fault.status] += 1
        lab_groups[fault.computer.lab.name]["faults"] += 1
        computer_id = fault.computer_id
        comp = computer_groups[computer_id]
        comp["pc_code"], comp["lab_name"] = fault.computer.pc_code, fault.computer.lab.name
        comp["faults"] += 1
        if fault.status != "resolved":
            lab_groups[fault.computer.lab.name]["unresolved_faults"] += 1
            comp["unresolved_faults"] += 1
        if fault.status == "resolved" and fault.resolved_at and fault.resolved_at >= fault.reported_at:
            resolution_seconds.append((fault.resolved_at - fault.reported_at).total_seconds())

    lab_computer_rows = db.execute(
        select(Laboratory.name, Computer.status, func.count(Computer.id))
        .select_from(Computer)
        .join(Laboratory, Computer.lab_id == Laboratory.id)
        .where(Computer.is_demo.is_(demo_scope(db)), Laboratory.is_demo.is_(demo_scope(db)), Laboratory.id.in_(lab_ids))
        .group_by(Laboratory.name, Computer.status)
    ).all()
    computer_status_by_lab = defaultdict(lambda: defaultdict(int))
    for name, status, count in lab_computer_rows:
        computer_status_by_lab[name][status] = count

    all_fault_scope = [Fault.is_demo.is_(demo_scope(db)), Computer.is_demo.is_(demo_scope(db)), Computer.lab_id.in_(lab_ids)]
    unresolved_rows = db.execute(
        select(Computer.pc_code, Laboratory.name, func.count(Fault.id))
        .select_from(Fault)
        .join(Computer, Fault.computer_id == Computer.id).join(Laboratory, Computer.lab_id == Laboratory.id)
        .where(*all_fault_scope, Fault.status.in_(("open", "in_progress", "escalated")))
        .group_by(Computer.id, Computer.pc_code, Laboratory.name)
        .order_by(func.count(Fault.id).desc(), Computer.pc_code).limit(10)
    ).all()

    repair_scope = [Repair.is_demo.is_(demo_scope(db)), Fault.is_demo.is_(demo_scope(db)), Computer.is_demo.is_(demo_scope(db)), Computer.lab_id.in_(lab_ids)]
    if start_dt:
        repair_scope.append(Repair.created_at >= start_dt)
    if end_dt:
        repair_scope.append(Repair.created_at < end_dt)
    repair_rows = db.execute(
        select(Repair.verification_status, func.count(Repair.id))
        .join(Fault, Repair.fault_id == Fault.id).join(Computer, Fault.computer_id == Computer.id)
        .where(*repair_scope).group_by(Repair.verification_status)
    ).all()
    repair_counts = {key: 0 for key in ("verified", "failed", "unverified")}
    for result, count in repair_rows:
        repair_counts[result] = count
    total_repairs = sum(repair_counts.values())
    verification_rate = round(repair_counts["verified"] * 100 / total_repairs, 1) if total_repairs else 0.0
    verified_scope = [Repair.is_demo.is_(demo_scope(db)), Fault.is_demo.is_(demo_scope(db)), Computer.is_demo.is_(demo_scope(db)), Computer.lab_id.in_(lab_ids), Repair.verification_status == "verified", Repair.verified_at.is_not(None)]
    if start_dt:
        verified_scope.append(Repair.verified_at >= start_dt)
    if end_dt:
        verified_scope.append(Repair.verified_at < end_dt)
    verified_during = db.scalar(select(func.count()).select_from(Repair).join(Fault).join(Computer).where(*verified_scope)) or 0

    kb_scope = [KnowledgeBaseEntry.is_demo.is_(demo_scope(db)), KnowledgeBaseEntry.is_active.is_(True), Repair.is_demo.is_(demo_scope(db)), Repair.verification_status == "verified", Repair.verification_details.is_not(None), Fault.is_demo.is_(demo_scope(db)), Computer.is_demo.is_(demo_scope(db)), Computer.lab_id.in_(lab_ids)]
    kb_total = db.scalar(select(func.count()).select_from(KnowledgeBaseEntry).join(Repair).join(Fault).join(Computer).where(*kb_scope)) or 0
    kb_recent_scope = [*kb_scope]
    if start_dt:
        kb_recent_scope.append(KnowledgeBaseEntry.created_at >= start_dt)
    if end_dt:
        kb_recent_scope.append(KnowledgeBaseEntry.created_at < end_dt)
    kb_created = db.scalar(select(func.count()).select_from(KnowledgeBaseEntry).join(Repair).join(Fault).join(Computer).where(*kb_recent_scope)) or 0
    kb_apps = db.execute(
        select(KnowledgeBaseEntry.application, func.count(KnowledgeBaseEntry.id))
        .join(Repair).join(Fault).join(Computer).where(*kb_recent_scope)
        .group_by(KnowledgeBaseEntry.application).order_by(func.count(KnowledgeBaseEntry.id).desc()).limit(10)
    ).all()

    recurrences = _recurrence_signals(faults)
    # The API returns a bounded trend window. Aggregation occurs on complete database rows, never on a paginated frontend slice.
    trend_start = now.date() - timedelta(days=29)

    def utc_date(column):
        # PostgreSQL DATE(timestamptz) otherwise depends on session timezone.
        return func.date(func.timezone(literal_column("'UTC'"), column)) if db.get_bind().dialect.name == "postgresql" else func.date(column)

    trend_faults = db.execute(
        select(utc_date(Fault.reported_at), func.count(Fault.id))
        .join(Computer, Fault.computer_id == Computer.id)
        .where(Fault.is_demo.is_(demo_scope(db)), Computer.is_demo.is_(demo_scope(db)), Computer.lab_id.in_(lab_ids), Fault.reported_at >= datetime.combine(trend_start, time.min, tzinfo=timezone.utc))
        .group_by(utc_date(Fault.reported_at))
    )
    trend_repairs = db.execute(
        select(utc_date(Repair.verified_at), func.count(Repair.id))
        .join(Fault, Repair.fault_id == Fault.id).join(Computer, Fault.computer_id == Computer.id)
        .where(Repair.is_demo.is_(demo_scope(db)), Fault.is_demo.is_(demo_scope(db)), Computer.is_demo.is_(demo_scope(db)), Computer.lab_id.in_(lab_ids), Repair.verification_status == "verified", Repair.verified_at >= datetime.combine(trend_start, time.min, tzinfo=timezone.utc))
        .group_by(utc_date(Repair.verified_at))
    )
    trend_kb = db.execute(
        select(utc_date(KnowledgeBaseEntry.created_at), func.count(KnowledgeBaseEntry.id))
        .join(Repair).join(Fault).join(Computer)
        .where(*kb_scope, KnowledgeBaseEntry.created_at >= datetime.combine(trend_start, time.min, tzinfo=timezone.utc))
        .group_by(utc_date(KnowledgeBaseEntry.created_at))
    )
    series = defaultdict(lambda: {"faults_reported": 0, "repairs_verified": 0, "knowledge_entries_created": 0})
    for day, count in trend_faults: series[str(day)]["faults_reported"] = count
    for day, count in trend_repairs: series[str(day)]["repairs_verified"] = count
    for day, count in trend_kb: series[str(day)]["knowledge_entries_created"] = count

    return {
        "data_scope": "demo" if demo_scope(db) else "institutional", "is_demo": demo_scope(db), "period": period,
        "date_range": {"start_date": start_date.isoformat() if start_date else None, "end_date": end_date.isoformat() if end_date else None, "timezone": "UTC"},
        "generated_at": now,
        "faults": {
            "total_reported_in_period": len(faults), "status_distribution": status_counts,
            "severity_distribution": dict(severity_counts),
            "applications": [{"application": app, **values} for app, values in sorted(app_groups.items(), key=lambda row: (-row[1]["total"], row[0]))[:10]],
            "laboratories": [{"laboratory": row.name, "faults": lab_groups[row.name]["faults"], "unresolved_faults": lab_groups[row.name]["unresolved_faults"], "computer_status_distribution": dict(computer_status_by_lab[row.name])} for row in lab_rows],
            "most_affected_computers": [{"computer": value["pc_code"], "laboratory": value["lab_name"], "faults": value["faults"]} for value in sorted(computer_groups.values(), key=lambda row: (-row["faults"], row["pc_code"]))[:10]],
            "most_unresolved_computers": [{"computer": pc, "laboratory": lab, "unresolved_faults": count} for pc, lab, count in unresolved_rows],
            "potential_recurrences": recurrences[:20],
        },
        "repairs": {"attempts_created_in_period": total_repairs, "status_distribution": repair_counts, "verified_during_period": verified_during, "verification_rate_percent": verification_rate, "verification_rate_denominator": "repair attempts created in the selected period; current verification state", "average_resolution_seconds": round(sum(resolution_seconds) / len(resolution_seconds), 1) if resolution_seconds else None, "median_resolution_seconds": median(resolution_seconds) if resolution_seconds else None, "valid_resolved_records": len(resolution_seconds)},
        "knowledge": {"eligible_verified_entries": kb_total, "created_in_period": kb_created, "applications": [{"application": app or "Unspecified", "entries": count} for app, count in kb_apps]},
        "trends_last_30_days": [{"date": day, **series[day]} for day in sorted(series)],
        "recurrence_limitations": "Potential related reports are grouped using the existing application and symptom-concept normalization. This does not confirm a shared root cause.",
    }


def _recurrence_signals(faults: list[Fault]) -> list[dict]:
    groups = defaultdict(list)
    for fault in faults:
        concepts = symptom_concepts(" ".join((fault.application or "", fault.title, fault.reported_symptoms)))
        if concepts:
            key = ((fault.application or "").casefold(), tuple(sorted(concepts)))
            groups[key].append(fault)
    signals = []
    for (application, concepts), rows in groups.items():
        computers = {row.computer_id for row in rows}
        if len(rows) < 2:
            continue
        unresolved = [row for row in rows if row.status != "resolved"]
        resolved = [row for row in rows if row.status == "resolved"]
        same_computer = len(computers) == 1
        if same_computer and len(unresolved) > 1:
            kind = "possible_unresolved_duplicate"
        elif same_computer and resolved and unresolved and max(row.reported_at for row in unresolved) > max(row.reported_at for row in resolved):
            kind = "resolved_issue_reported_again"
        else:
            kind = "related_reports"
        signals.append({"application": application or None, "symptom_concepts": list(concepts), "report_count": len(rows), "computer_count": len(computers), "unresolved_count": len(unresolved), "kind": kind, "computer_codes": sorted({row.computer.pc_code for row in rows}), "interpretation": "Potentially related reports; identical root cause has not been established."})
    return sorted(signals, key=lambda row: (-row["report_count"], row["application"] or ""))
