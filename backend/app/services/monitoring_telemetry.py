"""Store optional agent snapshots and a bounded history without changing diagnostic audit records."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import math

from sqlalchemy import delete, insert, select, text, update
from sqlalchemy.exc import IntegrityError

from app.models import (AgentMonitoringCapability, Diagnostic, DiagnosticState, MonitoringSnapshot,
                        ResourceSample, ResourceSampleBucket)
from app.services.monitoring_icons import owned_hashes

HISTORY_AGE = timedelta(hours=24)
HISTORY_LIMIT = 1440
DISPLAY_LIMIT = 120
_METRIC_UNSET = object()
_RESOURCE_METRICS = ("cpu", "ram", "storage", "battery")


def _resource_bucket_upsert_statement():
    columns = ["computer_id", "bucket_start", "latest_observed_at", "sample_count"]
    for metric in _RESOURCE_METRICS:
        columns.extend((f"{metric}_percent", f"{metric}_min", f"{metric}_max",
                        f"{metric}_average", f"{metric}_count"))
    values = ", ".join(f":{column}" for column in columns)
    updates = [
        "sample_count = resource_sample_buckets.sample_count + EXCLUDED.sample_count",
        "latest_observed_at = GREATEST(resource_sample_buckets.latest_observed_at, EXCLUDED.latest_observed_at)",
    ]
    for metric in _RESOURCE_METRICS:
        current = f"resource_sample_buckets.{metric}_percent"
        incoming = f"EXCLUDED.{metric}_percent"
        updates.append(
            f"{metric}_percent = CASE WHEN {incoming} IS NOT NULL "
            "AND EXCLUDED.latest_observed_at >= resource_sample_buckets.latest_observed_at "
            f"THEN {incoming} ELSE {current} END"
        )
        for bound, aggregate in (("min", "LEAST"), ("max", "GREATEST")):
            current = f"resource_sample_buckets.{metric}_{bound}"
            incoming = f"EXCLUDED.{metric}_{bound}"
            updates.append(
                f"{metric}_{bound} = CASE WHEN {incoming} IS NULL THEN {current} "
                f"WHEN {current} IS NULL THEN {incoming} ELSE {aggregate}({current}, {incoming}) END"
            )
        current_count = f"resource_sample_buckets.{metric}_count"
        incoming_count = f"EXCLUDED.{metric}_count"
        current_average = f"resource_sample_buckets.{metric}_average"
        incoming_average = f"EXCLUDED.{metric}_average"
        updates.append(
            f"{metric}_average = CASE WHEN {incoming_count} = 0 THEN {current_average} "
            f"WHEN {current_count} = 0 THEN {incoming_average} "
            f"ELSE ({current_average} * {current_count} + {incoming_average} * {incoming_count}) "
            f"/ ({current_count} + {incoming_count}) END"
        )
        updates.append(f"{metric}_count = {current_count} + {incoming_count}")
    statement = (
        "INSERT INTO resource_sample_buckets (" + ", ".join(columns) + ") VALUES (" + values + ") "
        "ON CONFLICT (computer_id, bucket_start) DO UPDATE SET " + ", ".join(updates)
    )
    return text(statement)


_RESOURCE_BUCKET_UPSERT = _resource_bucket_upsert_statement()


def _icon_identity(group, item):
    if group == "software":
        return tuple(item.get(key) for key in ("name", "category", "source", "environment", "process_key"))
    return (item.get("name"),)


def inventory_digest(items):
    """Canonical digest shared by the agent and server (optional nulls omitted)."""
    canonical = [{k: v for k, v in item.items() if v is not None} for item in items]
    return sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def telemetry_digest(payload):
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def snapshot_data(snapshot):
    return ({**snapshot.payload, "software": snapshot.software_payload}
            if snapshot.software_digest is not None else dict(snapshot.payload))


def _metric_dict(item):
    return item.metric_data.model_dump(exclude_none=True) if item.metric_data else None


def _state_signature_values(check_name, category, result, measured_value, metric, details, settings):
    """Ignore ordinary resource fluctuation while retaining severity and fault-band transitions."""
    metric = metric or {}
    if check_name in {"cpu_usage", "ram_usage"}:
        threshold = settings.common_fault_cpu_percent if check_name == "cpu_usage" else settings.common_fault_ram_percent
        return (category, result, metric.get("warning_threshold"),
                measured_value is not None and measured_value >= threshold)
    if check_name == "disk_space":
        free = metric.get("free_bytes")
        low = (metric.get("scope") == "root_volume" and isinstance(free, (int, float))
               and free < settings.common_fault_storage_free_gib * 1024**3)
        return (category, result, metric.get("scope"), low)
    return (category, result, measured_value, metric, details)


def _state_signature(item, settings, metric=_METRIC_UNSET):
    if metric is _METRIC_UNSET:
        metric_value = item.metric_data
        metric = metric_value if isinstance(metric_value, dict) else (_metric_dict(item) or {})
    return _state_signature_values(item.check_name, item.check_category, item.result,
                                   item.measured_value, metric, item.details, settings)


def _stored_state_signature(state, settings):
    return _state_signature_values(state["check_name"], state["check_category"], state["result"],
                                   state["measured_value"], state["metric_data"], state["details"], settings)


def store_cloud_diagnostics(db, computer_id, observations, now, settings):
    """Update current state on every report and append only meaningful event rows."""
    checkpoint = timedelta(hours=settings.cloud_diagnostic_checkpoint_hours)
    continuity = timedelta(seconds=settings.common_fault_sample_gap_seconds)
    # Load every current check once: the caller can use this same result to
    # classify device status after applying a partial diagnostic report.
    columns = (
        DiagnosticState.id, DiagnosticState.check_name, DiagnosticState.check_category,
        DiagnosticState.result, DiagnosticState.measured_value, DiagnosticState.metric_data,
        DiagnosticState.details, DiagnosticState.data_source, DiagnosticState.is_demo,
        DiagnosticState.checked_at, DiagnosticState.received_at, DiagnosticState.first_observed_at,
        DiagnosticState.state_started_at, DiagnosticState.last_observed_at,
        DiagnosticState.last_received_at, DiagnosticState.observation_count, DiagnosticState.last_event_at,
    )
    states = {row["check_name"]: dict(row) for row in db.execute(
        select(*columns).where(DiagnosticState.computer_id == computer_id)
    ).mappings()}
    accepted = 0
    new_states, updates, events = [], [], []
    for item in observations:
        checked_at = item.checked_at
        metric = _metric_dict(item)
        state = states.get(item.check_name)
        signature = _state_signature(item, settings, metric)
        previous_signature = _stored_state_signature(state, settings) if state else None
        gap = bool(state and checked_at > state["last_observed_at"]
                   and checked_at - state["last_observed_at"] > continuity)
        changed = state is None or signature != previous_signature
        checkpoint_due = bool(state and checked_at > state["last_observed_at"]
                              and now - state["last_event_at"] >= checkpoint)
        append_event = state is None or changed or gap or checkpoint_due
        if append_event:
            events.append({
                "computer_id": computer_id, "check_name": item.check_name,
                "check_category": item.check_category, "result": item.result,
                "measured_value": item.measured_value, "metric_data": metric,
                "details": item.details, "data_source": "agent", "is_demo": False,
                "checked_at": checked_at, "received_at": now,
            })
            accepted += 1
        if state is not None and checked_at <= state["last_observed_at"]:
            # Delayed observations remain in event history when meaningful, but
            # cannot move current state or freshness backwards.
            continue
        observation_count = 1 if state is None or changed or gap else state["observation_count"] + 1
        state_started_at = checked_at if state is None or changed or gap else state["state_started_at"]
        values = {
            "check_category": item.check_category, "result": item.result,
            "measured_value": item.measured_value, "metric_data": metric, "details": item.details,
            "checked_at": checked_at, "received_at": now, "last_observed_at": checked_at,
            "last_received_at": now, "state_started_at": state_started_at,
            "observation_count": observation_count,
        }
        if state is None:
            state = {
                "computer_id": computer_id, "check_name": item.check_name,
                "data_source": "agent", "is_demo": False, "first_observed_at": checked_at,
                "last_event_at": now, **values,
            }
            new_states.append(state)
            states[item.check_name] = state
        else:
            if append_event:
                values["last_event_at"] = now
            values["id"] = state["id"]
            updates.append(values)
            state.update(values)
    if new_states:
        db.execute(insert(DiagnosticState), new_states)
    if updates:
        db.execute(update(DiagnosticState).execution_options(synchronize_session=False), updates)
    if events:
        db.execute(insert(Diagnostic), events)
    return accepted, list(states.values())


def _resource_bucket_values(batch):
    checks = {item.check_name: item for item in batch.diagnostics}
    values = {name: None for name in _RESOURCE_METRICS}
    for name in ("cpu", "ram"):
        item = checks.get(name + "_usage")
        if item and item.result in {"passed", "warning", "failed"} and item.measured_value is not None and 0 <= item.measured_value <= 100:
            values[name] = item.measured_value
    disk = checks.get("disk_space")
    if disk and disk.result in {"passed", "warning", "failed"}:
        metric = _metric_dict(disk) or {}
        utilization = metric.get("utilization_percent", disk.measured_value)
        if isinstance(utilization, (float, int)) and 0 <= utilization <= 100:
            values["storage"] = float(utilization)
    battery = batch.telemetry.battery if batch.telemetry else None
    if battery and battery.state == "available":
        values["battery"] = battery.percent
    return values


def store_resource_bucket(db, computer_id, batch, bucket_seconds):
    values = _resource_bucket_values(batch)
    if not any(value is not None for value in values.values()):
        return
    checked_at = max(item.checked_at for item in batch.diagnostics)
    epoch = math.floor(checked_at.timestamp() / bucket_seconds) * bucket_seconds
    bucket_start = datetime.fromtimestamp(epoch, timezone.utc)
    row = {
        "computer_id": computer_id, "bucket_start": bucket_start,
        "latest_observed_at": checked_at, "sample_count": 1,
    }
    for name, value in values.items():
        count = int(value is not None)
        row.update({f"{name}_percent": value, f"{name}_min": value, f"{name}_max": value,
                    f"{name}_average": value, f"{name}_count": count})
    db.execute(_RESOURCE_BUCKET_UPSERT, row)


def store_telemetry(db, computer_id, batch, now, *, cloud=False, split_inventory=False,
                    reuse_inventory=False, telemetry_payload=None):
    # A legacy agent that actually submits a snapshot has reported collection
    # enabled, even if it predates the explicit capability field.
    enabled = batch.extended_monitoring_enabled
    if enabled is None and batch.telemetry is not None:
        enabled = True
    if enabled is not None:
        values = {"extended_enabled": enabled, "reported_at": now}
        if cloud:
            from sqlalchemy.dialects.postgresql import insert
            db.execute(insert(AgentMonitoringCapability).values(computer_id=computer_id, **values)
                       .on_conflict_do_update(index_elements=["computer_id"], set_=values))
        else:
            result = db.execute(update(AgentMonitoringCapability).where(
                AgentMonitoringCapability.computer_id == computer_id).values(**values))
            if result.rowcount == 0:
                try:
                    with db.begin_nested():
                        db.add(AgentMonitoringCapability(computer_id=computer_id, **values))
                        db.flush()
                except IntegrityError:
                    pass
    telemetry = batch.telemetry
    checks = {item.check_name: item for item in batch.diagnostics if item.result in {"passed", "warning"}}
    def valid_resource(name):
        item = checks.get(name)
        return item if item and item.measured_value is not None and 0 <= item.measured_value <= 100 else None
    cpu, ram = valid_resource("cpu_usage"), valid_resource("ram_usage")
    if cloud:
        from app.config import get_settings
        store_resource_bucket(db, computer_id, batch, get_settings().cloud_resource_bucket_seconds)
    elif cpu or ram:
        checked_at = max(item.checked_at for item in (cpu, ram) if item is not None)
        values = {"cpu_percent": cpu.measured_value if cpu else None, "ram_percent": ram.measured_value if ram else None}
        # Preserve the existing Local Mode bounded history.
        try:
            with db.begin_nested():
                db.add(ResourceSample(computer_id=computer_id, checked_at=checked_at, **values))
                db.flush()
        except IntegrityError:
            pass
        db.execute(delete(ResourceSample).where(ResourceSample.checked_at < now - HISTORY_AGE))
        keep = select(ResourceSample.id).where(ResourceSample.computer_id == computer_id).order_by(
            ResourceSample.checked_at.desc(), ResourceSample.id.desc()).limit(HISTORY_LIMIT)
        db.execute(delete(ResourceSample).where(ResourceSample.computer_id == computer_id,
                                                ResourceSample.id.not_in(keep)))
    if telemetry is None:
        return
    checked_at = max(item.checked_at for item in batch.diagnostics)
    payload = telemetry_payload if telemetry_payload is not None else telemetry.model_dump(mode="json")
    if batch.icon_references_unchanged:
        previous = db.get(MonitoringSnapshot, computer_id)
        if previous:
            for group in ("software", "activity"):
                refs = {_icon_identity(group, item): item["icon_sha256"]
                        for item in snapshot_data(previous).get(group, []) if item.get("icon_sha256")}
                for item in payload[group]:
                    digest = refs.get(_icon_identity(group, item))
                    if digest:
                        item["icon_sha256"] = digest
    items = payload["software"] + payload["activity"]
    hashes = {item["icon_sha256"] for item in items if item.get("icon_sha256")}
    owned = owned_hashes(db, computer_id, hashes)
    for item in items:
        if item.get("icon_sha256") not in owned:
            item.pop("icon_sha256", None)
    if cloud:
        # The device row lock serializes cloud reports. Split only new-protocol
        # inventories; old agents retain their complete snapshot representation.
        snapshot = db.get(MonitoringSnapshot, computer_id)
        if snapshot is None:
            snapshot = MonitoringSnapshot(computer_id=computer_id, checked_at=checked_at, payload={})
            db.add(snapshot)
        if checked_at < snapshot.checked_at:
            return
        snapshot.checked_at = checked_at
        if split_inventory:
            software = payload.pop("software")
            if not reuse_inventory:
                # The digest already omits optional nulls; store the same
                # compact representation. Response model defaults restore
                # optional fields for the existing frontend contract.
                software = [{k: v for k, v in item.items() if v is not None} for item in software]
                digest = inventory_digest(software)
                if digest != snapshot.software_digest:
                    snapshot.software_payload = software
                    snapshot.software_digest = digest
            # An authenticated, digest-matched delta updates only activity
            # and other live fields, never reads/rewrites the static entries.
        else:
            snapshot.software_payload = None
            snapshot.software_digest = None
        digest = telemetry_digest(payload)
        if snapshot.telemetry_digest != digest:
            snapshot.payload = payload
            snapshot.telemetry_digest = digest
    else:
        existing = db.get(MonitoringSnapshot, computer_id)
        digest = telemetry_digest(payload)
        values = {"checked_at": checked_at, "software_payload": None, "software_digest": None}
        if existing is None or existing.telemetry_digest != digest:
            values.update(payload=payload, telemetry_digest=digest)
        result = db.execute(update(MonitoringSnapshot).where(
            MonitoringSnapshot.computer_id == computer_id, MonitoringSnapshot.checked_at <= checked_at
        ).values(**values))
        if result.rowcount == 0 and db.get(MonitoringSnapshot, computer_id) is None:
            try:
                with db.begin_nested():
                    db.add(MonitoringSnapshot(computer_id=computer_id, checked_at=checked_at, payload=payload,
                                              telemetry_digest=digest))
                    db.flush()
            except IntegrityError:
                pass


def telemetry_view(db, computer_id, now, stale_seconds, *, cloud=False):
    snapshot = db.get(MonitoringSnapshot, computer_id)
    advanced = None if snapshot is None else {
        "checked_at": snapshot.checked_at,
        "is_stale": now - snapshot.checked_at > timedelta(seconds=stale_seconds),
        "data": snapshot_data(snapshot),
    }
    age, limit = HISTORY_AGE, HISTORY_LIMIT
    if cloud:
        from app.config import get_settings
        settings = get_settings()
        age, limit = timedelta(hours=settings.cloud_resource_history_hours), settings.cloud_resource_history_points
    rows = []
    if cloud:
        buckets = db.scalars(select(ResourceSampleBucket).where(
            ResourceSampleBucket.computer_id == computer_id,
            ResourceSampleBucket.latest_observed_at >= now - age,
        ).order_by(ResourceSampleBucket.latest_observed_at.desc()).limit(limit)).all()
        rows.extend({
            "checked_at": row.latest_observed_at, "cpu_percent": row.cpu_percent,
            "cpu_min": row.cpu_min, "cpu_max": row.cpu_max, "cpu_average": row.cpu_average,
            "ram_percent": row.ram_percent, "ram_min": row.ram_min, "ram_max": row.ram_max,
            "ram_average": row.ram_average, "storage_percent": row.storage_percent,
            "storage_min": row.storage_min, "storage_max": row.storage_max,
            "storage_average": row.storage_average, "battery_percent": row.battery_percent,
            "battery_min": row.battery_min, "battery_max": row.battery_max,
            "battery_average": row.battery_average, "sample_count": row.sample_count,
        } for row in buckets)
    legacy = db.scalars(select(ResourceSample).where(
        ResourceSample.computer_id == computer_id, ResourceSample.checked_at >= now - age
    ).order_by(ResourceSample.checked_at.desc()).limit(limit)).all()
    rows.extend({
        "checked_at": row.checked_at, "cpu_percent": row.cpu_percent, "cpu_min": row.cpu_percent,
        "cpu_max": row.cpu_percent, "cpu_average": row.cpu_percent, "ram_percent": row.ram_percent,
        "ram_min": row.ram_percent, "ram_max": row.ram_percent, "ram_average": row.ram_percent,
        "storage_percent": None, "storage_min": None, "storage_max": None, "storage_average": None,
        "battery_percent": None, "battery_min": None, "battery_max": None, "battery_average": None,
        "sample_count": 1,
    } for row in legacy)
    rows.sort(key=lambda row: row["checked_at"])
    rows = rows[-limit:]
    if len(rows) > DISPLAY_LIMIT:
        # Keep evenly spaced actual observations, including both endpoints; never interpolate.
        rows = [rows[round(i * (len(rows) - 1) / (DISPLAY_LIMIT - 1))] for i in range(DISPLAY_LIMIT)]
    return advanced, rows
