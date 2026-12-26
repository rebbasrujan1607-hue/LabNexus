"""Offline first-admin provisioning for an isolated Cloud Mode database."""
from getpass import getpass

from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import create_database_engine, initialize_database
from app.services.cloud_access import provision_initial_admin


def main():
    settings = get_settings()
    if not settings.is_cloud_runtime:
        raise SystemExit("Cloud Mode isolated test configuration required.")
    username = input("Initial administrator username: ")
    password = getpass("Password (14–256 characters): ")
    if password != getpass("Confirm password: "):
        raise SystemExit("Passwords do not match.")
    engine = create_database_engine(settings.database_url)
    try:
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
