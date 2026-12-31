"""Separate current diagnostic state and add aggregated resource buckets.

Existing diagnostic and resource rows are retained. Current diagnostic state is
bootstrapped from the latest agent event so a deployment keeps its dashboard.
"""
from alembic import op
import sqlalchemy as sa


revision = "0005_intelligent_storage"
down_revision = "0004_cloud_telemetry"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("monitoring_snapshots", sa.Column("telemetry_digest", sa.String(64), nullable=True))
    op.create_table(
        "diagnostic_states",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("computer_id", sa.Integer(), nullable=False),
        sa.Column("check_name", sa.String(80), nullable=False),
        sa.Column("check_category", sa.String(80), nullable=False),
        sa.Column("result", sa.String(24), nullable=False),
        sa.Column("measured_value", sa.Float(), nullable=True),
        sa.Column("metric_data", sa.JSON(), nullable=True),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("data_source", sa.String(24), nullable=False, server_default="agent"),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("first_observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("observation_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("last_event_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["computer_id"], ["computers.id"], ondelete="RESTRICT",
                                name="fk_diagnostic_states_computer_id_computers"),
        sa.UniqueConstraint("computer_id", "check_name", name="uq_diagnostic_states_computer_check"),
    )
    # SQL window functions are supported by the SQLite and PostgreSQL versions
    # used by this project. This is a read-only backfill over existing history.
    op.execute(sa.text("""
        INSERT INTO diagnostic_states (
            computer_id, check_name, check_category, result, measured_value,
            metric_data, details, data_source, is_demo, checked_at, received_at,
            first_observed_at, state_started_at, last_observed_at,
            last_received_at, observation_count, last_event_at
        )
        SELECT computer_id, check_name, check_category, result, measured_value,
               metric_data, details, data_source, is_demo, checked_at, received_at,
               first_observed_at, checked_at, checked_at, received_at, 1, received_at
        FROM (
            SELECT d.*,
                   MIN(checked_at) OVER (PARTITION BY computer_id, check_name) AS first_observed_at,
                   ROW_NUMBER() OVER (PARTITION BY computer_id, check_name
                                      ORDER BY checked_at DESC, id DESC) AS current_rank
            FROM diagnostics AS d
            WHERE data_source = 'agent' AND is_demo = false
        ) AS ranked
        WHERE current_rank = 1
          -- Legacy SQLite imports may have orphaned history. Keep the event,
          -- but only bind current state to an existing computer.
          AND EXISTS (SELECT 1 FROM computers c WHERE c.id = ranked.computer_id)
    """))

    op.create_table(
        "resource_sample_buckets",
        sa.Column("computer_id", sa.Integer(), nullable=False),
        sa.Column("bucket_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("latest_observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sample_count", sa.Integer(), nullable=False, server_default="1"),
        *[sa.Column(name, sa.Float(), nullable=True) for name in (
            "cpu_percent", "cpu_min", "cpu_max", "cpu_average",
            "ram_percent", "ram_min", "ram_max", "ram_average",
            "storage_percent", "storage_min", "storage_max", "storage_average",
            "battery_percent", "battery_min", "battery_max", "battery_average")],
        *[sa.Column(name, sa.Integer(), nullable=False, server_default="0") for name in (
            "cpu_count", "ram_count", "storage_count", "battery_count")],
        sa.ForeignKeyConstraint(["computer_id"], ["computers.id"], ondelete="RESTRICT",
                                name="fk_resource_sample_buckets_computer_id_computers"),
        sa.PrimaryKeyConstraint("computer_id", "bucket_start", name="pk_resource_sample_buckets"),
    )

    # The current state table now serves the exact latest-per-device/check read.
    # Keep the historical composite index and all event rows; remove only the
    # Phase 6 partial duplicate of that latest-read index.
    indexes = {item["name"] for item in sa.inspect(op.get_bind()).get_indexes("diagnostics")}
    if "ix_diagnostics_agent_latest" in indexes:
        op.drop_index("ix_diagnostics_agent_latest", table_name="diagnostics")


def downgrade():
    raise RuntimeError("Restore a verified backup instead of destructive downgrade.")
