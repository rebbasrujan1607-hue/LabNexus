"""Explicit opt-in disposable PostgreSQL databases; never use the app's .env."""
from contextlib import contextmanager
import os
from uuid import uuid4

import pytest
from sqlalchemy.engine import make_url

from app.db_engine import build_engine


@contextmanager
def disposable_postgres():
    raw = os.environ.get("LABNEXUS_TEST_POSTGRES_URL")
    if not raw:
        pytest.skip("Set LABNEXUS_TEST_POSTGRES_URL to a dedicated loopback PostgreSQL test server")
    url = make_url(raw)
    if (url.get_backend_name() != "postgresql" or url.host not in {"127.0.0.1", "::1", "localhost"}
            or url.database != "postgres" or not url.username):
        pytest.fail("Test URL must identify the postgres database on an explicitly dedicated loopback server.")
    admin = build_engine(raw)
    name = "labnexus_test_" + uuid4().hex
    engine = None
    created = False
    try:
        with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            # Generated identifier, never user input.
            connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
            created = True
        engine = build_engine(url.set(database=name).render_as_string(hide_password=False))
        yield engine
    finally:
        if engine is not None:
            engine.dispose()
        if created:
            with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
                connection.exec_driver_sql(f'DROP DATABASE "{name}" WITH (FORCE)')
        admin.dispose()
