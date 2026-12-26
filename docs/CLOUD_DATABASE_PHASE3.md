# Cloud Mode Phase 3 — database foundation

Local and hosted demo profiles remain SQLite-only. Cloud Mode always fails
before database engine creation; there is no flag to start a PostgreSQL-backed
web application in this phase. No migration of institutional records is
included.

## Schema management

Install the updated backend requirements in the existing backend virtual
environment before starting the application. Back up local SQLite using its
backup mechanism (or stop LabNexus and back up the complete database including
any WAL state), verify the backup independently, and then start normally.
Startup runs Alembic through the shared engine under a transaction-level lock.
The initial frozen revision adopts existing SQLite tables additively: it adds
the five previously supported optional columns when absent, creates missing
tables/indexes, installs the 19 integrity rules, and records the revision.
It does not rebuild tables, delete rows, restamp an unknown revision or copy
credentials. Pre-existing SQLite schema anomalies are not silently repaired;
run `PRAGMA quick_check` and `PRAGMA foreign_key_check` on a backup first.
A failed migration rolls back rather than recording success. Destructive
downgrades are deliberately disabled; restore a verified backup if needed.

PostgreSQL requires a fresh, explicitly approved empty database; an
unversioned non-empty database is rejected. The engine uses Psycopg 3,
bounded connection pooling, pre-ping, UTC, and READ COMMITTED. Remote
connections require `sslmode=verify-full` (with a trusted CA); only an
explicit loopback connection may use `sslmode=disable`. Credentials stay
outside source, command arguments and migration configuration files. Database
administrators must restrict schema modifications and use a least-privilege
runtime role in the future hosted phase.

For an **isolated disposable** database, with the database URL already provided
via a private environment variable, from the repository root:

```sh
PYTHONPATH=backend .venv/bin/python -m app.db_migrations
```

The command requires `LABNEXUS_MIGRATION_DATABASE_URL` explicitly and never
loads the application's .env. Do not run it on existing institutional data.
The PostgreSQL pending-complaint uniqueness index hashes the complete
normalized UTF-8 value with SHA-256 to avoid the B-tree size limit; the
application still compares complete normalized text and symptom signatures.
PostgreSQL locks the selected computer before checking duplicates, and
integrity trigger parent lookups hold row-share locks until commit. SQLite
continues to use BEGIN IMMEDIATE.

## Verification

Run from a private-data-free checkout. Use an isolated SQLite URL for the
global application engine. To exercise PostgreSQL, start a dedicated
disposable local PostgreSQL server and set `LABNEXUS_TEST_POSTGRES_URL`
privately to its loopback `postgres` database with a test-only role allowed to
create/drop databases. The fixture creates unique temporary databases and
drops only those databases. It refuses non-loopback servers.

```sh
DATABASE_URL=sqlite:///:memory: .venv/bin/python -m pytest -q
LABNEXUS_TEST_BACKEND=postgresql DATABASE_URL=sqlite:///:memory: \
  .venv/bin/python -m pytest -q backend/tests/test_database_backends.py backend/tests/test_models.py backend/tests/test_api.py backend/tests/test_phase28.py
```

The second command actually uses PostgreSQL for the shared database fixture;
tests explicitly dedicated to legacy SQLite still use SQLite. No provider
accounts, cloud deployment or schema/data copy is needed. Native macOS startup
and backup checks are performed on the authorized local installation, not
in a Linux test environment.
