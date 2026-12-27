"""Store optional agent snapshots and a bounded history without changing diagnostic audit records."""

from datetime import timedelta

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


def store_telemetry(db, computer_id, batch, now, *, cloud=False):
    # A legacy agent that actually submits a snapshot has reported collection
    # enabled, even if it predates the explicit capability field.
    enabled = batch.extended_monitoring_enabled
    if enabled is None and batch.telemetry is not None:
        enabled = True
    if enabled is not None:
        values = {"extended_enabled": enabled, "reported_at": now}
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
        # The agent may retry the same batch. A duplicate never becomes a second history point.
        try:
            with db.begin_nested():
                db.add(ResourceSample(computer_id=computer_id, checked_at=checked_at, **values))
                db.flush()
        except IntegrityError:
            pass
        # Also expire samples belonging to devices that have gone offline.
        expiry = delete(ResourceSample).where(ResourceSample.checked_at < now - HISTORY_AGE)
        if cloud:
            expiry = expiry.where(ResourceSample.computer_id == computer_id)
        db.execute(expiry)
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
                        for item in previous.payload.get(group, []) if item.get("icon_sha256")}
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
    result = db.execute(update(MonitoringSnapshot).where(
        MonitoringSnapshot.computer_id == computer_id, MonitoringSnapshot.checked_at <= checked_at
    ).values(checked_at=checked_at, payload=payload))
    if result.rowcount == 0 and db.get(MonitoringSnapshot, computer_id) is None:
        try:
            with db.begin_nested():
                db.add(MonitoringSnapshot(computer_id=computer_id, checked_at=checked_at, payload=payload))
                db.flush()
        except IntegrityError:
            # Another request inserted a snapshot; the newer observation wins on the next report.
            pass


def telemetry_view(db, computer_id, now, stale_seconds):
    snapshot = db.get(MonitoringSnapshot, computer_id)
    advanced = None if snapshot is None else {
        "checked_at": snapshot.checked_at,
        "is_stale": now - snapshot.checked_at > timedelta(seconds=stale_seconds),
        "data": snapshot.payload,
    }
    rows = db.scalars(select(ResourceSample).where(
        ResourceSample.computer_id == computer_id, ResourceSample.checked_at >= now - HISTORY_AGE
    ).order_by(ResourceSample.checked_at.desc()).limit(HISTORY_LIMIT)).all()[::-1]
    if len(rows) > DISPLAY_LIMIT:
        # Keep evenly spaced actual observations, including both endpoints; never interpolate.
        rows = [rows[round(i * (len(rows) - 1) / (DISPLAY_LIMIT - 1))] for i in range(DISPLAY_LIMIT)]
    return advanced, [{"checked_at": row.checked_at, "cpu_percent": row.cpu_percent,
                       "ram_percent": row.ram_percent} for row in rows]
