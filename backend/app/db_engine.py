"""Database engine factory independent of application runtime profiles."""
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import ArgumentError


def build_engine(database_url: str) -> Engine:
    """Prefer Psycopg 3, verified remote TLS, bounded pooling and UTC sessions."""
    try:
        url = make_url(database_url)
    except (ArgumentError, ValueError):
        raise ValueError("Invalid database URL.") from None
    dialect = url.get_backend_name()
    if dialect == "sqlite":
        if url.database not in (None, "", ":memory:"):
            parent = Path(url.database).expanduser().resolve().parent
            if not parent.exists():
                parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(url, connect_args={"check_same_thread": False},
                               pool_pre_ping=True, hide_parameters=True)

        @event.listens_for(engine, "connect")
        def enable_sqlite_foreign_keys(connection, _record):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        return engine

    if dialect != "postgresql" or url.drivername not in {"postgresql", "postgresql+psycopg"}:
        raise ValueError("Only SQLite and PostgreSQL using Psycopg 3 are supported.")
    if not url.host or not url.database or not url.username:
        raise ValueError("PostgreSQL requires an explicit host, database and user.")
    # Prevent libpq URI parameters from overriding the validated host, database,
    # user, timeout or session options. Do not permit multihost failovers in Phase 3.
    if "," in url.host or set(url.query) - {"sslmode", "sslrootcert", "sslcert", "sslkey", "channel_binding"}:
        raise ValueError("Unsupported PostgreSQL connection parameters.")
    if any(not isinstance(value, str) for value in url.query.values()):
        raise ValueError("Duplicate PostgreSQL connection parameters are not allowed.")
    if "channel_binding" in url.query and url.query["channel_binding"] != "require":
        raise ValueError("Explicit channel binding must be required.")
    loopback = url.host.lower() in {"localhost", "127.0.0.1", "::1"}
    sslmode = url.query.get("sslmode", "verify-full")
    if sslmode != "verify-full" and not (loopback and sslmode == "disable"):
        raise ValueError("PostgreSQL requires hostname-verified TLS except explicit loopback tests.")
    url = url.set(drivername="postgresql+psycopg").update_query_dict({"sslmode": sslmode})
    return create_engine(
        url, connect_args={"sslmode": sslmode, "connect_timeout": 5,
                           "options": "-c timezone=UTC" + ("" if loopback else " -c statement_timeout=30000 -c lock_timeout=10000 -c idle_in_transaction_session_timeout=30000")},
        isolation_level="READ COMMITTED",
        pool_pre_ping=True, pool_recycle=300, pool_size=5, max_overflow=5,
        pool_timeout=10, hide_parameters=True,
    )
