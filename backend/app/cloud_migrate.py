"""Explicit, offline, non-destructive Cloud Mode migration and readiness operations."""
import argparse

from app.config import get_settings
from app.db_engine import build_engine
from app.db_migrations.runner import initialize_engine
from app.services.cloud_deployment import verify_cloud_database


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_mutually_exclusive_group(required=True)
    command.add_argument("--apply", action="store_true", help="Upgrade the reviewed dedicated database to head.")
    command.add_argument("--check", action="store_true", help="Read-only database and administrator readiness check.")
    args = parser.parse_args()
    settings = get_settings()
    if not settings.is_hosted_cloud or settings.cloud_hosted_enabled:
        parser.error("Hosted preparation requires APP_MODE=cloud and CLOUD_HOSTED_ENABLED=false.")
    engine = None
    try:
        engine = build_engine(settings.database_url)
        if args.apply:
            initialize_engine(engine, hosted_cloud=True)
            verify_cloud_database(engine, require_admin=False)
            print("Database migrations current. Provision an initial administrator before activation.")
        else:
            verify_cloud_database(engine)
            print("Database transport, revision and initial administrator verified.")
    except Exception:
        raise SystemExit("Cloud database operation failed; no connection details logged. Review backup and configuration.") from None
    finally:
        if engine:
            engine.dispose()


if __name__ == "__main__":
    main()
