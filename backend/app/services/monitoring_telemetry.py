"""Store optional agent snapshots and a bounded history without changing diagnostic audit records."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import math
from types import SimpleNamespace

from sqlalchemy import and_, case, delete, func, select, update
from sqlalchemy.exc import IntegrityError

from app.models import (AgentMonitoringCapability, Diagnostic, DiagnosticState, MonitoringSnapshot,
                        ResourceSample, ResourceSampleBucket)
from app.services.monitoring_icons import owned_hashes

HISTORY_AGE = timedelta(hours=24)
HISTORY_LIMIT = 1440
DISPLAY_LIMIT = 120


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


def _state_signature(item, settings):
    """Ignore ordinary resource fluctuation while retaining severity and fault-band transitions."""
    metric_value = item.metric_data
    metric = metric_value if isinstance(metric_value, dict) else (_metric_dict(item) or {})
    if item.check_name in {"cpu_usage", "ram_usage"}:
        threshold = settings.common_fault_cpu_percent if item.check_name == "cpu_usage" else settings.common_fault_ram_percent
        return (item.check_category, item.result, metric.get("warning_threshold"),
                item.measured_value is not None and item.measured_value >= threshold)
    if item.check_name == "disk_space":
        free = metric.get("free_bytes")
        low = (metric.get("scope") == "root_volume" and isinstance(free, (int, float))
               and free < settings.common_fault_storage_free_gib * 1024**3)
        return (item.check_category, item.result, metric.get("scope"), low)
    return (item.check_category, item.result, item.measured_value, metric, item.details)


def _stored_state_signature(state, settings):
    stored = SimpleNamespace(check_name=state.check_name, check_category=state.check_category,
                             result=state.result, measured_value=state.measured_value,
                             metric_data=state.metric_data, details=state.details)
    return _state_signature(stored, settings)


def store_cloud_diagnostics(db, computer_id, observations, now, settings):
    """Update current state on every report and append only meaningful event rows."""
    checkpoint = timedelta(hours=settings.cloud_diagnostic_checkpoint_hours)
    continuity = timedelta(seconds=settings.common_fault_sample_gap_seconds)
    names = [item.check_name for item in observations]
    states = {state.check_name: state for state in db.scalars(select(DiagnosticState).where(
        DiagnosticState.computer_id == computer_id, DiagnosticState.check_name.in_(names)))} if names else {}
    accepted = 0
    for item in observations:
        checked_at = item.checked_at
        metric = _metric_dict(item)
        state = states.get(item.check_name)
        signature = _state_signature(item, settings)
        previous_signature = _stored_state_signature(state, settings) if state else None
        gap = bool(state and checked_at > state.last_observed_at and checked_at - state.last_observed_at > continuity)
        changed = state is None or signature != previous_signature
        checkpoint_due = bool(state and checked_at > state.last_observed_at
                              and now - state.last_event_at >= checkpoint)
        append_event = state is None or changed or gap or checkpoint_due
        if append_event:
            db.add(Diagnostic(
                computer_id=computer_id, check_name=item.check_name, check_category=item.check_category,
                result=item.result, measured_value=item.measured_value, metric_data=metric,
                details=item.details, data_source="agent", is_demo=False,
                checked_at=checked_at, received_at=now,
            ))
            accepted += 1
        if state is not None and checked_at <= state.last_observed_at:
            # Delayed observations remain in event history when meaningful, but
            # cannot move current state or freshness backwards.
            continue
        observation_count = 1 if state is None or changed or gap else state.observation_count + 1
        state_started_at = checked_at if state is None or changed or gap else state.state_started_at
        if state is None:
            state = DiagnosticState(
                computer_id=computer_id, check_name=item.check_name, check_category=item.check_category,
                result=item.result, measured_value=item.measured_value, metric_data=metric, details=item.details,
                data_source="agent", is_demo=False, checked_at=checked_at, received_at=now,
                first_observed_at=checked_at, state_started_at=state_started_at,
                last_observed_at=checked_at, last_received_at=now, observation_count=observation_count,
                last_event_at=now,
            )
            db.add(state)
            states[item.check_name] = state
        else:
            state.check_category = item.check_category
            state.result = item.result
            state.measured_value = item.measured_value
            state.metric_data = metric
            state.details = item.details
            state.checked_at = checked_at
            state.received_at = now
            state.last_observed_at = checked_at
            state.last_received_at = now
            state.state_started_at = state_started_at
            state.observation_count = observation_count
            if append_event:
                state.last_event_at = now
    return accepted


def _resource_bucket_values(batch):
    checks = {item.check_name: item for item in batch.diagnostics}
    values = {name: None for name in ("cpu", "ram", "storage", "battery")}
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
    from sqlalchemy.dialects.postgresql import insert
    statement = insert(ResourceSampleBucket).values(**row)
    excluded, target = statement.excluded, ResourceSampleBucket
    updates = {
        "sample_count": target.sample_count + excluded.sample_count,
        "latest_observed_at": func.greatest(target.latest_observed_at, excluded.latest_observed_at),
    }
    newer = excluded.latest_observed_at >= target.latest_observed_at
    for name in values:
        incoming = getattr(excluded, f"{name}_percent")
        old_min, old_max = getattr(target, f"{name}_min"), getattr(target, f"{name}_max")
        old_average, old_count = getattr(target, f"{name}_average"), getattr(target, f"{name}_count")
        incoming_average = getattr(excluded, f"{name}_average")
        incoming_count = getattr(excluded, f"{name}_count")
        updates[f"{name}_percent"] = case((and_(newer, incoming.is_not(None)), incoming),
                                                  else_=getattr(target, f"{name}_percent"))
        updates[f"{name}_min"] = case((incoming.is_(None), old_min), (old_min.is_(None), incoming),
                                       else_=func.least(old_min, incoming))
        updates[f"{name}_max"] = case((incoming.is_(None), old_max), (old_max.is_(None), incoming),
                                       else_=func.greatest(old_max, incoming))
        updates[f"{name}_average"] = case(
            (incoming_count == 0, old_average), (old_count == 0, incoming_average),
            else_=(old_average * old_count + incoming_average) / (old_count + incoming_count),
        )
        updates[f"{name}_count"] = old_count + incoming_count
    db.execute(statement.on_conflict_do_update(
        index_elements=["computer_id", "bucket_start"], set_=updates,
    ))


def store_telemetry(db, computer_id, batch, now, *, cloud=False, split_inventory=False, reuse_inventory=False):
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
    payload = telemetry.model_dump(mode="json")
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
