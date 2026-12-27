"""Offline first-admin provisioning for an Cloud Mode database."""
from getpass import getpass

from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import create_database_engine, initialize_database
from app.services.cloud_access import provision_initial_admin
from app.services.cloud_deployment import verify_cloud_database


def main():
    settings = get_settings()
    if not settings.is_cloud_runtime:
        raise SystemExit("Cloud Mode configuration required.")
    if settings.is_hosted_cloud and settings.cloud_hosted_enabled:
        raise SystemExit("Disable hosted activation before provisioning.")
    username = input("Initial administrator username: ")
    password = getpass("Password (14–256 characters): ")
    if password != getpass("Confirm password: "):
        raise SystemExit("Passwords do not match.")
    engine = create_database_engine(settings.database_url)
    try:
        if settings.is_hosted_cloud:
            verify_cloud_database(engine, require_admin=False)
        else:
            initialize_database(engine)
        with Session(engine) as db, db.begin():
            provision_initial_admin(db, username, password)
    except Exception:
        raise SystemExit("Administrator provisioning failed; no credentials or database details logged.") from None
    finally:
        engine.dispose()
    print("Initial administrator provisioned.")


if __name__ == "__main__":
    main()
