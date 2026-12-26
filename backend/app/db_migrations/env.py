"""Alembic environment with an explicitly supplied, already locked connection."""
from alembic import context


def run_migrations():
    connection = context.config.attributes.get("connection")
    if connection is None:
        raise RuntimeError("Use LabNexus's explicit migration entry point; no default database is selected.")
    context.configure(connection=connection, transactional_ddl=True)
    with context.begin_transaction():
        context.run_migrations()


run_migrations()
