"""Tag agent authentication modes and add small cloud idempotency receipts."""
from alembic import op
import sqlalchemy as sa

revision = "0003_cloud_agent"
down_revision = "0002_cloud_access"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("agent_credentials", "agent_enrollments"):
        op.add_column(table, sa.Column("runtime_mode", sa.String(8), nullable=False, server_default="local"))
    for field in ("extended_consent", "icons_consent"):
        op.add_column("agent_credentials", sa.Column(field, sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "cloud_agent_reports",
        sa.Column("computer_id", sa.Integer(), nullable=False),
        sa.Column("report_id", sa.String(36), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["computer_id"], ["computers.id"], ondelete="RESTRICT", name="fk_cloud_agent_reports_computer_id_computers"),
        sa.PrimaryKeyConstraint("computer_id", "report_id", name="pk_cloud_agent_reports"),
    )


def downgrade():
    raise RuntimeError("Restore a verified backup instead of destructive downgrade.")
