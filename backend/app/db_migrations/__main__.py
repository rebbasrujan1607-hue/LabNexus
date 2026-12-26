"""Explicit offline migration; never reads the application's private .env."""
import os

from app.db_engine import build_engine
from app.db_migrations.runner import initialize_engine


def main():
    url = os.environ.get("LABNEXUS_MIGRATION_DATABASE_URL")
    if not url:
        raise SystemExit("Set LABNEXUS_MIGRATION_DATABASE_URL to the explicitly approved database.")
    engine = None
    try:
        engine = build_engine(url)
        initialize_engine(engine)
    except Exception:
        # No connection URL, credentials, rows or database error contents in CLI logs.
        raise SystemExit("Migration failed; no success was recorded. Check configuration and the database privately.") from None
    finally:
        if engine is not None:
            engine.dispose()
    print("LabNexus database migration completed.")


if __name__ == "__main__":
    main()
