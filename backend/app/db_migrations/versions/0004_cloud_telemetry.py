"""Add optional cloud snapshot inventory and an index for latest agent observations."""
from alembic import op
import sqlalchemy as sa

revision = "0004_cloud_telemetry"
down_revision = "0003_cloud_agent"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("monitoring_snapshots", sa.Column("software_payload", sa.JSON(), nullable=True))
    op.add_column("monitoring_snapshots", sa.Column("software_digest", sa.String(64), nullable=True))
    predicate = sa.text("data_source = 'agent' AND NOT is_demo")
    op.create_index("ix_diagnostics_agent_latest", "diagnostics",
                    ["computer_id", "check_name", sa.text("checked_at DESC"), sa.text("id DESC")],
                    postgresql_where=predicate, sqlite_where=predicate)


def downgrade():
    raise RuntimeError("Restore a verified backup instead of destructive downgrade.")
