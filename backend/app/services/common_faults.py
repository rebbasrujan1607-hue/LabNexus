"""Read-only, conservative common symptom groups. Groups do not assert a cause."""
from collections import defaultdict
from datetime import timedelta
import hashlib
from itertools import groupby
import re
import time

from sqlalchemy import select

from app.config import get_settings
from app.models import AgentCredential, Complaint, Computer, Diagnostic, DiagnosticState, Fault, Laboratory, ResourceSample
from app.models.base import utc_now
from app.services.troubleshooting_scenarios import BY_ID, classify, detect_application

_STARTED = time.monotonic()


def mark_startup():
    global _STARTED
    _STARTED = time.monotonic()


_CATEGORY = {
    "MySQL": "database", "PostgreSQL": "database", "MongoDB": "database", "SQLite": "database",
    "Python": "software", "Java": "software", "C": "software", "C++": "software",
    "Jupyter": "software", "NumPy": "software", "Pandas": "software", "Git": "software",
    "VS Code": "software", "AutoCAD": "software", "Node.js": "software",
    "Keyboard": "hardware", "Mouse": "hardware", "Display": "hardware",
    "USB": "hardware", "Audio": "hardware", "Storage": "resource",
    "Network": "connectivity", "Wi-Fi": "connectivity", "Ethernet": "connectivity",
    "DNS": "connectivity", "IP configuration": "connectivity",
}
_DIAGNOSTIC = {
    "mysql_service_running": ("mysql_service", "MySQL service issue", "database"),
    "mysql_connection": ("mysql_connection", "MySQL connection issue", "database"),
    "cpu_usage": ("resource_cpu", "High CPU utilization", "resource"),
    "ram_usage": ("resource_ram", "High RAM utilization", "resource"),
    "disk_space": ("storage_low", "Critically low available storage", "resource"),
    "network_connected": ("network_probe", "Configured connectivity probe failed", "connectivity"),
}
_TITLES = {
    "mysql_service": "MySQL service issue", "mysql_client": "MySQL client startup issue",
    "mysql_connection": "MySQL connection issue", "mysql_auth": "MySQL authentication issue",
}


def symptom_signature(value, reported_category=None):
    """Only specific, recognized failing operations may be grouped."""
    from app.services.voice_problem_language import resource_concern
    if resource_concern(value):
        for pattern, key, title in ((r"\bcpu\b", "resource_cpu", "High CPU utilization"),
                                    (r"\b(?:ram|memory)\b", "resource_ram", "High RAM utilization")):
            if re.search(pattern, value, re.I):
                return key, title, "resource"
    # Normalize a common spoken form without treating a client launch as a
    # service failure. The shared taxonomy still decides the specific symptom.
    normalized = re.sub(r"\b(?:will not|won't|does not|doesn't)\s+(open|launch|start|run)\b",
                        r"cannot \1", value.replace("’", "'"), flags=re.I)
    normalized = re.sub(r"\bservice\s+(?:cannot|is unable to)\s+start\b",
                        "service not starting", normalized, flags=re.I)
    app = detect_application(normalized)
    scenario = classify(app, normalized) if app else None
    if scenario in BY_ID:
        spec = BY_ID[scenario]
        if scenario == "mysql_client" and not re.search(
                r"\b(?:client|workbench|open(?:ing)?|launch(?:ing)?)\b", normalized, re.I):
            return None, "Unclassified report", "unclassified"
        if scenario in {"cpu_usage", "ram_usage"}:
            return None, "Unclassified report", "unclassified"
        operation = scenario.split("_", 1)[-1].replace("_", " ")
        return scenario, _TITLES.get(scenario, spec.app + ": " + operation), _CATEGORY.get(spec.app, "software")
    return None, "Unclassified report", "unclassified"


def sustained_condition(samples, field, threshold, now, settings):
    """Return onset of a sustained condition, retaining it until sustained recovery.
    Gaps and missing values break continuity. No future or stale samples count.
    """
    gap = timedelta(seconds=settings.common_fault_sample_gap_seconds)
    samples = list(samples)
    if not samples or now - samples[-1][0] > gap or samples[-1][0] > now:
        return None
    high_start = normal_start = active = previous = None
    high_count = normal_count = 0
    for when, value in samples:
        if when > now:
            continue
        if previous is not None and when <= previous:
            continue
        if previous is not None and when - previous > gap:
            high_start = normal_start = active = None
            high_count = normal_count = 0
        previous = when
        if value is None or not 0 <= value <= 100:
            high_start = normal_start = active = None
            high_count = normal_count = 0
        elif value >= threshold:
            normal_start = None
            normal_count = 0
            if high_start is None:
                high_start = when
            high_count += 1
            if high_count >= 3 and (when - high_start).total_seconds() >= settings.common_fault_sustain_seconds:
                active = active or high_start
        else:
            high_start = None
            high_count = 0
            if normal_start is None:
                normal_start = when
            normal_count += 1
            if normal_count >= 3 and (when - normal_start).total_seconds() >= settings.common_fault_recovery_seconds:
                active = None
    return active


def group_id(lab_id, demo, signature):
    return hashlib.sha256(f"{lab_id}:{int(demo)}:{signature}".encode()).hexdigest()[:20]


def diagnostic_condition(rows, check, now, settings):
    """A direct failure stays active until sustained valid normal checks.
    Missing, unsupported, stale or discontinuous evidence cannot confirm recovery.
    """
    rows = list(rows)
    if not rows or (now - rows[-1].checked_at).total_seconds() > settings.monitoring_diagnostic_stale_seconds:
        return None
    active = normal_start = previous = high_start = None
    normal_count = high_count = 0
    for row in rows:
        when = row.checked_at
        if previous is not None and when <= previous:
            continue
        if previous is not None and (when - previous).total_seconds() > settings.common_fault_sample_gap_seconds:
            active = normal_start = high_start = None
            normal_count = high_count = 0
        previous = when
        outcome = None
        if check == "disk_space" and row.result in {"passed", "warning", "failed"}:
            free = (row.metric_data or {}).get("free_bytes")
            if (row.metric_data or {}).get("scope") == "root_volume" and isinstance(free, (float, int)) and free >= 0:
                outcome = free < settings.common_fault_storage_free_gib * 1024**3
        elif row.result == "failed":
            outcome = True
        elif row.result == "passed":
            outcome = False
        if outcome is None:
            active = normal_start = high_start = None
            normal_count = high_count = 0
        elif outcome:
            if high_start is None:
                high_start = when
            high_count += 1
            if check != "disk_space" or (high_count >= 3 and
                    (when - high_start).total_seconds() >= settings.common_fault_sustain_seconds):
                active = active or row
            normal_start = None
            normal_count = 0
        else:
            high_start = None
            high_count = 0
            if normal_start is None:
                normal_start = when
            normal_count += 1
            if normal_count >= 3 and (when - normal_start).total_seconds() >= settings.common_fault_recovery_seconds:
                active = None
    return active


def diagnostic_state_condition(state, check, now, settings):
    """Evaluate Cloud Mode's compact current state without losing sustained duration."""
    if (now - state.last_observed_at).total_seconds() > settings.monitoring_diagnostic_stale_seconds:
        return None
    if check == "disk_space":
        metric = state.metric_data or {}
        free = metric.get("free_bytes")
        if metric.get("scope") != "root_volume" or not isinstance(free, (int, float)) or free < 0:
            return None
        low = free < settings.common_fault_storage_free_gib * 1024**3
        if (low and state.observation_count >= 3 and
                (state.last_observed_at - state.state_started_at).total_seconds() >= settings.common_fault_sustain_seconds):
            return state
        return None
    return state if state.result == "failed" else None


def sustained_state_condition(state, threshold, now, settings):
    if (state is None or state.measured_value is None
            or now - state.last_observed_at > timedelta(seconds=settings.monitoring_diagnostic_stale_seconds)
            or state.measured_value < threshold or state.observation_count < 3):
        return None
    if (state.last_observed_at - state.state_started_at).total_seconds() < settings.common_fault_sustain_seconds:
        return None
    return state.state_started_at


def common_fault_view(db, lab_ids, *, monitoring_access=False, now=None, lab_id=None, search="", category=None,
                      record_scope="all"):
    settings = get_settings()
    now = now or utc_now()
    query = select(Computer, Laboratory).join(Laboratory, Laboratory.id == Computer.lab_id).where(
        Computer.deleted_at.is_(None), Computer.is_demo == Laboratory.is_demo)
    if lab_ids is not None:
        query = query.where(Computer.lab_id.in_(lab_ids))
    if lab_id is not None:
        query = query.where(Computer.lab_id == lab_id)
    if record_scope != "all":
        query = query.where(Computer.is_demo.is_(record_scope == "sample"))
    devices = {c.id: (c, lab) for c, lab in db.execute(query)}
    ids = set(devices)
    evidence = defaultdict(list)

    def add(cid, key, title, cat, source, ref, when, description, status):
        if cid in ids:
            evidence[cid].append(dict(signature=key, title=title, category=cat, source=source,
                                      reference=ref, occurred_at=when, description=description, status=status))

    if ids:
        for row in db.scalars(select(Complaint).where(Complaint.computer_id.in_(ids), Complaint.status == "pending")):
            if row.lab_id != devices[row.computer_id][0].lab_id:
                continue
            key, title, cat = symptom_signature(row.description, row.category)
            add(row.computer_id, key, title, cat, "student complaint", row.id, row.reported_at, row.description, row.status)
        for row in db.scalars(select(Fault).where(Fault.computer_id.in_(ids), Fault.status != "resolved",
                                                  Fault.input_method != "monitoring_agent")):
            if row.is_demo != devices[row.computer_id][0].is_demo:
                continue
            key, title, cat = symptom_signature(row.title + " " + row.reported_symptoms)
            add(row.computer_id, key, title, cat, "fault report", row.id, row.reported_at,
                row.title + "\n" + row.description, row.status)

    enrolled_ids = set(db.scalars(select(AgentCredential.computer_id).where(
        AgentCredential.computer_id.in_(ids), AgentCredential.is_active.is_(True)))) if monitoring_access else set()
    real_ids = {cid for cid, (c, _) in devices.items()
                if not c.is_demo and c.monitoring_enabled and cid in enrolled_ids}
    if monitoring_access and real_ids:
        horizon = max(settings.monitoring_diagnostic_stale_seconds,
                      settings.common_fault_sustain_seconds + settings.common_fault_recovery_seconds
                      + 2 * settings.common_fault_sample_gap_seconds)
        if settings.is_cloud_runtime:
            states = db.scalars(select(DiagnosticState).where(
                DiagnosticState.computer_id.in_(real_ids), DiagnosticState.data_source == "agent",
                DiagnosticState.is_demo.is_(False), DiagnosticState.check_name.in_(
                    ["disk_space", "mysql_service_running", "mysql_connection", "network_connected"]),
                DiagnosticState.last_observed_at >= now - timedelta(seconds=horizon),
                DiagnosticState.last_observed_at <= now,
            ).order_by(DiagnosticState.computer_id, DiagnosticState.check_name))
            for row in states:
                check = row.check_name
                if diagnostic_state_condition(row, check, now, settings) is not None:
                    key, title, cat = _DIAGNOSTIC[check]
                    add(row.computer_id, key, title, cat, "monitoring", row.id, row.last_observed_at,
                        "Authenticated agent evidence; sustained normal checks are needed to clear this condition. Cause is unknown.", row.result)
            resource_states = db.scalars(select(DiagnosticState).where(
                DiagnosticState.computer_id.in_(real_ids), DiagnosticState.data_source == "agent",
                DiagnosticState.is_demo.is_(False), DiagnosticState.check_name.in_(["cpu_usage", "ram_usage"]),
            ))
            for state in resource_states:
                key, title = (("resource_cpu", "High CPU utilization") if state.check_name == "cpu_usage"
                              else ("resource_ram", "High RAM utilization"))
                threshold = settings.common_fault_cpu_percent if state.check_name == "cpu_usage" else settings.common_fault_ram_percent
                onset = sustained_state_condition(state, threshold, now, settings)
                if onset:
                    add(state.computer_id, key, title, "resource", "monitoring", state.id, onset,
                        "Repeated authenticated resource observations exceeded the configured threshold.", "active")
        else:
            checks = db.scalars(select(Diagnostic).where(
                Diagnostic.computer_id.in_(real_ids), Diagnostic.data_source == "agent",
                Diagnostic.is_demo.is_(False), Diagnostic.check_name.in_(
                    ["disk_space", "mysql_service_running", "mysql_connection", "network_connected"]),
                Diagnostic.checked_at >= now - timedelta(seconds=horizon), Diagnostic.checked_at <= now,
                Diagnostic.received_at <= now).order_by(Diagnostic.computer_id, Diagnostic.check_name,
                                                        Diagnostic.checked_at, Diagnostic.id))
            for (_, check), rows in groupby(checks, key=lambda row: (row.computer_id, row.check_name)):
                row = diagnostic_condition(rows, check, now, settings)
                if row is not None:
                    key, title, cat = _DIAGNOSTIC[check]
                    add(row.computer_id, key, title, cat, "monitoring", row.id, row.checked_at,
                        "Authenticated agent evidence; sustained normal checks are needed to clear this condition. Cause is unknown.", row.result)
            # Local Mode keeps its existing bounded, high-resolution samples.
            samples = db.execute(select(ResourceSample.computer_id, ResourceSample.checked_at,
                                        ResourceSample.cpu_percent, ResourceSample.ram_percent).where(
                    ResourceSample.computer_id.in_(real_ids), ResourceSample.checked_at >= now - timedelta(hours=24),
                    ResourceSample.checked_at <= now).order_by(ResourceSample.computer_id, ResourceSample.checked_at)
                    .execution_options(yield_per=1000))
            for cid, rows in groupby(samples, key=lambda row: row.computer_id):
                rows = list(rows)
                for field, threshold, key, title in (
                    ("cpu_percent", settings.common_fault_cpu_percent, "resource_cpu", "High CPU utilization"),
                    ("ram_percent", settings.common_fault_ram_percent, "resource_ram", "High RAM utilization")):
                    onset = sustained_condition([(r.checked_at, getattr(r, field)) for r in rows], field, threshold, now, settings)
                    if onset:
                        add(cid, key, title, "resource", "monitoring", None, onset,
                            "Repeated authenticated resource samples exceeded the configured threshold.", "active")
        # A missed heartbeat is a connectivity condition, never proof of device failure.
        if settings.monitoring_lan_enabled and time.monotonic() - _STARTED >= settings.common_fault_startup_grace_seconds:
            for cid in real_ids:
                c = devices[cid][0]
                if c.last_seen_at and now - timedelta(hours=24) <= c.last_seen_at < now - timedelta(seconds=settings.monitoring_heartbeat_timeout_seconds):
                    add(cid, "heartbeat_overdue", "Heartbeat overdue", "connectivity", "monitoring", None,
                        c.last_seen_at, "Central reachability may affect this observation; the cause is unknown.", "overdue")

    groups = {}
    for cid, rows in evidence.items():
        computer, lab = devices[cid]
        for row in rows:
            key = row["signature"] or f"unclassified:{cid}:{row['source']}:{row['reference']}"
            gid = group_id(lab.id, computer.is_demo, key)
            group = groups.setdefault(gid, dict(id=gid, title=row["title"], category=row["category"],
                lab_id=lab.id, lab_name=lab.name, is_demo=computer.is_demo, signature=row["signature"],
                first_occurrence=row["occurred_at"], last_occurrence=row["occurred_at"], computers={}))
            group["first_occurrence"] = min(group["first_occurrence"], row["occurred_at"])
            group["last_occurrence"] = max(group["last_occurrence"], row["occurred_at"])
            connection = "sample" if computer.is_demo else "unavailable"
            if not computer.is_demo and monitoring_access:
                if not computer.monitoring_enabled:
                    connection = "disabled"
                elif cid not in enrolled_ids:
                    connection = "no active credential"
                elif computer.last_seen_at is None:
                    connection = "awaiting heartbeat"
                else:
                    age = (now - computer.last_seen_at).total_seconds()
                    connection = "online" if 0 <= age <= settings.monitoring_heartbeat_timeout_seconds else "offline"
            item = group["computers"].setdefault(cid, dict(id=cid, code=computer.pc_code,
                connection=connection, evidence=[]))
            item["evidence"].append({k: v for k, v in row.items() if k not in {"signature", "title", "category"}})
    result = []
    for group in groups.values():
        group["computers"] = sorted(group["computers"].values(), key=lambda c: c["code"].casefold())
        group["sources"] = sorted({e["source"] for c in group["computers"] for e in c["evidence"]})
        group["computer_count"] = len(group["computers"])
        group["state"] = "common" if group["computer_count"] >= 2 and group["signature"] else "individual"
        result.append(group)
    summary = dict(total_computers=len(devices), affected_computers=len(evidence),
                   common_groups=sum(g["state"] == "common" for g in result))
    needle = search.strip().casefold()
    if needle:
        result = [g for g in result if needle in " ".join([g["title"], g["lab_name"],
                  *(c["code"] for c in g["computers"]),
                  *(e["description"] for c in g["computers"] for e in c["evidence"])]).casefold()]
    if category:
        result = [g for g in result if g["category"] == category]
    return dict(summary=summary, sample_computers=sum(c.is_demo for c, _ in devices.values()),
                groups=sorted(result, key=lambda g: (g["state"] != "common", -g["computer_count"], g["title"])),
                monitoring_access=monitoring_access)
