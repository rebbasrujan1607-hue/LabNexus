"""Read-only cloud telemetry retention assessment; never mutates data."""
import json

from sqlalchemy import func, select, text

from app.config import get_settings
from app.database import SessionLocal
from app.models import CloudAgentReport, Diagnostic, DiagnosticState, ResourceSample, ResourceSampleBucket
from app.models.base import utc_now
from datetime import timedelta


def assess_retention(db, settings, now=None):
    now = now or utc_now()
    # Diagnostics are audit records. Age identifies archival review candidates,
    # never records authorized for deletion.
    policies = (
        ("agent_diagnostics_archive_review", Diagnostic, Diagnostic.checked_at, settings.cloud_retention_diagnostic_days),
        ("diagnostic_current_state_review", DiagnosticState, DiagnosticState.last_observed_at, settings.cloud_retention_diagnostic_days),
        ("resource_sample_review", ResourceSample, ResourceSample.checked_at, settings.cloud_retention_resource_days),
        ("resource_bucket_review", ResourceSampleBucket, ResourceSampleBucket.latest_observed_at, settings.cloud_retention_resource_days),
        ("receipt_review", CloudAgentReport, CloudAgentReport.received_at, settings.cloud_retention_receipt_days),
    )
    result = {}
    for name, model, timestamp, days in policies:
        count = None
        if days is not None:
            query = select(func.count()).select_from(model).where(timestamp < now-timedelta(days=days))
            if model is Diagnostic:
                query = query.where(Diagnostic.data_source == "agent", Diagnostic.is_demo.is_(False))
            count = db.scalar(query)
        result[name] = {"threshold_days":days,"eligible_for_review":count,"action":"retain"}
    return result


def main():
    settings = get_settings()
    if not settings.is_cloud_runtime:
        raise SystemExit("Retention assessment is restricted to isolated Cloud Mode.")
    with SessionLocal.begin() as db:
        db.execute(text("SET TRANSACTION READ ONLY"))
        print(json.dumps(assess_retention(db, settings), indent=2))


if __name__ == "__main__":
    main()
