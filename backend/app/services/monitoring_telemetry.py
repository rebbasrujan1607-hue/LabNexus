"""Store optional agent snapshots and a bounded history without changing diagnostic audit records."""

from datetime import timedelta
from hashlib import sha256
import json

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from app.models import AgentMonitoringCapability, MonitoringSnapshot, ResourceSample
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


def snapshot_data(snapshot):
    return ({**snapshot.payload, "software": snapshot.software_payload}
            if snapshot.software_digest is not None else dict(snapshot.payload))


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
    if cpu or ram:
        checked_at = max(item.checked_at for item in (cpu, ram) if item is not None)
        values = {"cpu_percent": cpu.measured_value if cpu else None, "ram_percent": ram.measured_value if ram else None}
        if cloud:
            from sqlalchemy.dialects.postgresql import insert
            db.execute(insert(ResourceSample).values(computer_id=computer_id, checked_at=checked_at, **values)
                       .on_conflict_do_nothing(index_elements=["computer_id", "checked_at"]))
        else:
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
        snapshot.payload = payload
    else:
        result = db.execute(update(MonitoringSnapshot).where(
            MonitoringSnapshot.computer_id == computer_id, MonitoringSnapshot.checked_at <= checked_at
        ).values(checked_at=checked_at, payload=payload, software_payload=None, software_digest=None))
        if result.rowcount == 0 and db.get(MonitoringSnapshot, computer_id) is None:
            try:
                with db.begin_nested():
                    db.add(MonitoringSnapshot(computer_id=computer_id, checked_at=checked_at, payload=payload))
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
    rows = db.scalars(select(ResourceSample).where(
        ResourceSample.computer_id == computer_id, ResourceSample.checked_at >= now - age
    ).order_by(ResourceSample.checked_at.desc()).limit(limit)).all()[::-1]
    if len(rows) > DISPLAY_LIMIT:
        # Keep evenly spaced actual observations, including both endpoints; never interpolate.
        rows = [rows[round(i * (len(rows) - 1) / (DISPLAY_LIMIT - 1))] for i in range(DISPLAY_LIMIT)]
    return advanced, [{"checked_at": row.checked_at, "cpu_percent": row.cpu_percent,
                       "ram_percent": row.ram_percent} for row in rows]
